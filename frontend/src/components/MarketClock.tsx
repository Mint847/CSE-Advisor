// GLB: is each world market open right now? One chip per market behind the list (US, Korea...), with the next open or
// close in Colombo time and a countdown. Worked out from trading hours on the server; the countdown ticks here.
import { useEffect, useState } from 'react'
import { api, type WorldMarket } from '../api'

const WORD: Record<WorldMarket['status'], string> = { open: 'OPEN', lunch: 'LUNCH BREAK', pre: 'PRE-MARKET', post: 'AFTER-HOURS', closed: 'CLOSED', holiday: 'HOLIDAY' }
const DOT: Record<WorldMarket['status'], string> = { open: 'bg-bull', lunch: 'bg-amber', pre: 'bg-amber', post: 'bg-amber', closed: 'bg-muted', holiday: 'bg-bear' }
const TONE: Record<WorldMarket['status'], string> = { open: 'text-bull', lunch: 'text-amber', pre: 'text-amber', post: 'text-amber', closed: 'text-muted', holiday: 'text-bear' }

export function countdown(iso: string | null, now: number): string {
  if (!iso) return ''
  const s = Math.max(0, Math.floor((new Date(iso).getTime() - now) / 1000))
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60), x = s % 60
  const p = (n: number) => String(n).padStart(2, '0')
  return d > 0 ? `${d}d ${h}h` : `${p(h)}:${p(m)}:${p(x)}`
}

/** The markets, re-read every minute (and whenever a status change is due), the countdown every second. */
export function useWorldMarkets() {
  const [rows, setRows] = useState<WorldMarket[] | null>(null)
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    let alive = true
    const load = () => api.worldMarkets().then(r => { if (alive) setRows(r.markets) }).catch(() => {})
    load()
    const a = window.setInterval(load, 60_000), b = window.setInterval(() => setNow(Date.now()), 1000)
    return () => { alive = false; window.clearInterval(a); window.clearInterval(b) }
  }, [])
  // a change passed since the last read: re-read straight away
  useEffect(() => {
    if (rows?.some(r => r.next_change && new Date(r.next_change).getTime() <= now)) api.worldMarkets().then(r => setRows(r.markets)).catch(() => {})
  }, [now]) // eslint-disable-line react-hooks/exhaustive-deps
  return { rows, now }
}

function Chip({ m, now }: { m: WorldMarket; now: number }) {
  return (
    <span className="inline-flex max-w-full flex-wrap items-center gap-x-1.5 border border-line bg-panel-2 px-2 py-0.5 text-[11px]"
          title={`${m.label}: ${m.local_time} local time${m.early_close ? `; closes early today at ${m.early_close} local` : ''}${m.holidays_known ? '' : '. Public holidays on this exchange are not known to the app.'}`}>
      <span className={`inline-block h-2 w-2 rounded-full ${DOT[m.status]}`} aria-hidden="true" />
      <span className="text-fg">{m.label}</span>
      <b className={TONE[m.status]}>{WORD[m.status]}</b>
      {m.next_what && m.next_colombo && <span className="text-muted">· {m.next_what} {m.next_colombo} Colombo <span className="num">({countdown(m.next_change, now)})</span></span>}
    </span>
  )
}

export default function MarketClock() {
  const { rows, now } = useWorldMarkets()
  if (!rows?.length) return null
  return (
    <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-2 py-1.5" aria-label="World markets open or closed" role="status">
      <span className="label mr-0.5">Markets</span>
      {rows.map(m => <Chip key={m.market} m={m} now={now} />)}
    </div>
  )
}

/** One stock's market (its exchange), for the stock page header. */
export function MarketChip({ exchange }: { exchange: string }) {
  const { rows, now } = useWorldMarkets()
  const US = ['NASDAQ', 'NYSE', 'AMEX', 'NYSEARCA']
  const want = US.includes(exchange) ? 'US' : exchange === 'BSE' ? 'NSE' : exchange === 'SZSE' ? 'SSE' : exchange
  const m = rows?.find(r => r.market === want)
  if (!m) return null
  return <Chip m={m} now={now} />
}
