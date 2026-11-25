// GLB: a live timer for each major market and the CSE. While a market is open it counts down to the close, second by
// second, with how long it has been open and a bar through the session; at the close it reads 00:00:00 and stops, and
// shows the next open in Colombo time with a countdown to it. Below: the day's trading hours on a 24-hour Colombo timeline.
// The server sends the session times (UTC); all the ticking happens here.
import { useEffect, useMemo, useState } from 'react'
import { api, type WorldSession } from '../api'
import { hms, ms as t, nextOpen as nextOpenOf, phaseOf, type Phase } from '../world/marketPhase.ts'

const DAY = 86_400_000
const IST = 5.5 * 3_600_000                     // Colombo is UTC+5:30 all year
const colombo = (ms: number, withDay = false) => new Date(ms).toLocaleString('en-GB', { timeZone: 'Asia/Colombo', hour: '2-digit', minute: '2-digit', ...(withDay ? { weekday: 'short' } : {}) })

const WORD: Record<Phase, string> = { open: 'OPEN', lunch: 'LUNCH BREAK', pre: 'PRE-MARKET', post: 'AFTER HOURS', closed: 'CLOSED', holiday: 'HOLIDAY' }
const TONE: Record<Phase, string> = { open: 'text-bull', lunch: 'text-amber', pre: 'text-amber', post: 'text-amber', closed: 'text-muted', holiday: 'text-bear' }
const DOT: Record<Phase, string> = { open: 'bg-bull', lunch: 'bg-amber', pre: 'bg-amber', post: 'bg-amber', closed: 'bg-muted', holiday: 'bg-bear' }

/** The sessions, re-read every minute and whenever a close or open passes; `now` ticks every second. */
export function useMarketSessions() {
  const [rows, setRows] = useState<WorldSession[] | null>(null)
  const [skew, setSkew] = useState(0)                      // server clock minus this device's clock
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    let alive = true
    const load = () => api.worldMarketsMajor().then(r => { if (!alive) return; setRows(r.markets); setSkew(new Date(r.now).getTime() - Date.now()) }).catch(() => {})
    load()
    const a = window.setInterval(load, 60_000), b = window.setInterval(() => setNow(Date.now()), 1000)
    return () => { alive = false; window.clearInterval(a); window.clearInterval(b) }
  }, [])
  const n = now + skew
  useEffect(() => {                                        // the day just ended somewhere: fetch its next session
    if (rows?.some(r => (r.close_at && t(r.close_at) <= n && t(r.close_at) > n - 1500) || (r.next_open_at && t(r.next_open_at) <= n && t(r.next_open_at) > n - 1500)))
      api.worldMarketsMajor().then(r => setRows(r.markets)).catch(() => {})
  }, [n]) // eslint-disable-line react-hooks/exhaustive-deps
  return { rows, now: n }
}

function Tile({ m, now }: { m: WorldSession; now: number }) {
  const p = phaseOf(m, now)
  const live = p.phase === 'open'
  const nextOpen = nextOpenOf(m, now)
  const sub = p.phase === 'open' ? `open since ${colombo(t(m.open_at))} · ${hms(p.elapsed)}`
    : p.phase === 'lunch' ? `lunch · resumes ${colombo(p.resumes!)}`
    : p.phase === 'pre' ? `opens ${colombo(t(m.open_at))} · in ${hms(t(m.open_at) - now)}`
    : p.phase === 'post' ? `closed ${colombo(p.lastClose!)} · after hours until ${colombo(t(m.post_until))}`
    : p.phase === 'holiday' ? `holiday · opens ${Number.isFinite(nextOpen) ? colombo(nextOpen, true) : '?'}`
    : Number.isFinite(p.lastClose ?? NaN) ? `closed at ${colombo(p.lastClose!, true)}` : 'closed'
  return (
    <div className={`min-w-0 border px-2.5 py-2 ${live ? 'border-bull/50 bg-panel-2' : 'border-line bg-panel'}`}>
      <div className="flex items-center gap-1.5 text-[11px]">
        <span className={`inline-block h-2 w-2 shrink-0 rounded-full ${DOT[p.phase]}`} aria-hidden="true" />
        <span className="min-w-0 flex-1 truncate text-fg" title={m.label}>{m.label}</span>
        <b className={`shrink-0 ${TONE[p.phase]}`}>{WORD[p.phase]}</b>
      </div>
      <div className={`mt-1 num text-[22px] font-semibold leading-none tracking-wider ${live ? 'text-fg' : p.phase === 'lunch' ? 'text-amber' : 'text-muted'}`}
           aria-label={live ? `closes in ${hms(p.left)}` : 'closed'}>{hms(p.left)}</div>
      <div className="mt-0.5 text-[10px] text-muted">{live || p.phase === 'lunch' ? `to the close · ${colombo(t(m.close_at))} Colombo` : 'market closed'}</div>
      <div className="mt-1 h-1.5 w-full bg-panel-3" aria-hidden="true">
        <div className={`h-1.5 ${live ? 'bg-bull' : 'bg-muted/40'}`} style={{ width: `${Math.round(p.progress * 100)}%` }} />
      </div>
      <div className="mt-1 text-[11px] text-muted">{sub}</div>
      {p.phase !== 'open' && p.phase !== 'lunch' && p.phase !== 'pre' && Number.isFinite(nextOpen) && (
        <div className="text-[11px]"><span className="text-muted">opens </span><b className="text-fg">{colombo(nextOpen, true)}</b>
          <span className="num text-muted"> · in {hms(nextOpen - now)}</span></div>
      )}
      <div className="mt-0.5 text-[10px] text-muted">{m.local_time} local{m.early_close ? ` · early close ${m.early_close}` : ''}{m.holidays_known ? '' : ' · holidays not known'}</div>
    </div>
  )
}

/** Today's trading hours of every market across 00:00-24:00 Colombo, with a "now" line. */
function Timeline({ rows, now }: { rows: WorldSession[]; now: number }) {
  const midnight = Math.floor((now + IST) / DAY) * DAY - IST
  const pos = (ms: number) => `${Math.min(100, Math.max(0, ((ms - midnight) / DAY) * 100))}%`
  const order = useMemo(() => [...rows].sort((a, b) => (t(a.segments[0]?.start) || 9e15) - (t(b.segments[0]?.start) || 9e15)), [rows])
  return (
    <div className="scroll-thin overflow-x-auto">
      <div className="min-w-[640px] px-2 py-2 text-[11px]">
        <div className="relative ml-[150px] h-4 text-[10px] text-muted">
          {[0, 3, 6, 9, 12, 15, 18, 21, 24].map(h => <span key={h} className="absolute -translate-x-1/2" style={{ left: `${(h / 24) * 100}%` }}>{String(h % 24).padStart(2, '0')}:00</span>)}
        </div>
        {order.map(m => (
          <div key={m.market} className="flex items-center">
            <span className="w-[150px] shrink-0 truncate pr-2 text-fg" title={m.label}>{m.label}</span>
            <div className="relative h-4 flex-1 border-l border-line bg-panel-2">
              {m.segments.map((s, i) => (
                <div key={i} className={`absolute top-0.5 h-3 ${s.kind === 'regular' ? 'bg-bull/80' : 'bg-bull/25'}`}
                     style={{ left: pos(t(s.start)), width: `calc(${pos(t(s.end))} - ${pos(t(s.start))})` }}
                     title={`${m.label}: ${s.kind === 'regular' ? 'trading' : s.kind === 'pre' ? 'pre-market' : 'after hours'} ${colombo(t(s.start))}–${colombo(t(s.end))} Colombo`} />
              ))}
              <div className="absolute top-0 h-4 w-px bg-amber" style={{ left: pos(now) }} aria-hidden="true" />
            </div>
          </div>
        ))}
        <div className="ml-[150px] mt-1 flex flex-wrap gap-x-3 text-[10px] text-muted">
          <span className="flex items-center gap-1"><span className="inline-block h-2 w-4 bg-bull/80" />trading</span>
          <span className="flex items-center gap-1"><span className="inline-block h-2 w-4 bg-bull/25" />US pre-market / after hours</span>
          <span className="flex items-center gap-1"><span className="inline-block h-3 w-px bg-amber" />now ({colombo(now)} Colombo)</span>
          <span>No bar: closed today (weekend or holiday).</span>
        </div>
      </div>
    </div>
  )
}

export default function MarketTimers() {
  const { rows, now } = useMarketSessions()
  const [showLine, setShowLine] = useState(true)
  if (!rows?.length) return null
  return (
    <section className="border-b border-line" aria-label="World market timers">
      <div className="flex items-center gap-2 px-2 pt-1.5">
        <span className="label">Markets · Colombo time {colombo(now, true)}</span>
        <button className="ml-auto text-[11px] text-muted hover:text-fg" aria-expanded={showLine} onClick={() => setShowLine(v => !v)}>
          {showLine ? '▾' : '▸'} today's hours timeline</button>
      </div>
      <div className="grid grid-cols-2 gap-1.5 p-2 sm:grid-cols-3 lg:grid-cols-5">
        {rows.map(m => <Tile key={m.market} m={m} now={now} />)}
      </div>
      {showLine && <Timeline rows={rows} now={now} />}
    </section>
  )
}
