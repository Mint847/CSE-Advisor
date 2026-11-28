// The event layer's cards: the hover peek (one or several events on the same bar) and the full card under the chart for
// the selected event: what happened, why this stock, what it did against the ASPI, what usually follows, the source.
import { useState } from 'react'
import { api, type EventMark } from '../api'

const BASIS: Record<EventMark['link']['basis'], string> = {
  direct: 'Own event', measured: 'Measured link', industry: 'Industry', driver: 'Driver', llm: 'Claude reading', you: 'You',
  rules: 'Named in it', market: 'Market-wide',
}
const EXPECT_BASIS: Record<string, string> = { this_stock: 'this stock’s history', pooled: 'all CSE stocks', rule: 'rule of thumb', llm: 'Claude’s reading', none: 'no evidence' }

export const pct = (v: number | null | undefined, d = 1) => v == null ? '–' : `${v >= 0 ? '+' : ''}${v.toFixed(d)}%`
const tone = (v: number | null | undefined) => v == null ? 'text-muted' : v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : 'text-fg'

export function when(m: EventMark): string {
  const d = new Date(m.at.length > 10 ? m.at : m.at + 'T00:00')
  const date = d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })
  return m.timed && !m.future ? `${date} ${m.at.slice(11, 16)}` : date
}

export function Pin({ m, size = 16 }: { m: EventMark; size?: number }) {
  const t = m.tone ?? (m.expected?.dir === 'up' ? 0.5 : m.expected?.dir === 'down' ? -0.5 : null)
  const col = t == null || Math.abs(t) < 0.15 ? 'bg-muted' : t > 0 ? 'bg-bull' : 'bg-bear'
  const hollow = m.future || m.stage === 'proposed'
  return (
    <span className={`inline-flex shrink-0 items-center justify-center rounded-full text-[9px] font-bold ${hollow ? 'border border-muted text-muted' : `${col} text-black`} ${m.scope !== 'company' ? 'outline-dashed outline-1 outline-offset-1 outline-fg/50' : ''}`}
          style={{ width: size, height: size }} aria-hidden>{m.future ? '?' : m.letter}</span>
  )
}

export function Moved({ m, window = 5 }: { m: EventMark; window?: number }) {
  const r = m.realized
  if (m.future) return <span className="text-muted">ahead</span>
  if (!r) return <span className="text-muted">no price data around it</span>
  const xw = window === 20 ? r.x20 : r.x5
  return (
    <span>
      day <b className={tone(r.x0 ?? r.r0)}>{pct(r.x0 ?? r.r0)}</b>
      {xw != null ? <> · {window} sessions <b className={tone(xw)}>{pct(xw)}</b></> : r.so_far ? <> · so far <b className={tone(r.so_far.x ?? r.so_far.r)}>{pct(r.so_far.x ?? r.so_far.r)}</b> ({r.so_far.sessions} s.)</> : null}
      <span className="text-muted"> vs ASPI</span>
    </span>
  )
}

/** Hover: up to four events on that bar. */
export function EventPeek({ marks, window = 5 }: { marks: EventMark[]; window?: number }) {
  return (
    <div className="space-y-1.5">
      {marks.slice(0, 4).map(m => (
        <div key={m.id} className="flex gap-1.5">
          <Pin m={m} />
          <div className="min-w-0 leading-snug">
            <div className="text-fg"><b>{m.title}</b></div>
            <div className="text-[11px] text-muted">{when(m)}{m.source ? ` · ${m.source}` : ''}</div>
            <div className="text-[11px]"><span className="text-amber">{BASIS[m.link.basis]}:</span> {m.link.text}</div>
            <div className="text-[11px] num"><Moved m={m} window={window} /></div>
            {m.expected && m.expected.dir !== 'unknown' && <div className="text-[11px] text-muted">Usually: {m.expected.text}</div>}
          </div>
        </div>
      ))}
      {marks.length > 4 && <div className="text-[11px] text-muted">and {marks.length - 4} more on this bar</div>}
    </div>
  )
}

/** Corrections for a law / policy event (admin): the owner's word wins over the rules and Claude's reading. */
export function PolicyFixes({ m, symbol, onDone }: { m: EventMark; symbol: string; onDone: () => void }) {
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  if (!m.policy_id) return null
  const go = async (body: Parameters<typeof api.policyFix>[1], done: string) => {
    setBusy(true); setMsg(null)
    try { await api.policyFix(m.policy_id!, body); setMsg(done); onDone() } catch (e) { setMsg(String((e as Error).message ?? e)) } finally { setBusy(false) }
  }
  return (
    <div className="sm:col-span-2 flex flex-wrap items-center gap-1.5 border-t border-line pt-1.5">
      <span className="label">Correct it</span>
      <span className="text-[11px] text-muted">For {symbol.split('.')[0]}:</span>
      {(['up', 'down', 'unknown'] as const).map(d => (
        <button key={d} className="btn !py-0 text-[11px]" disabled={busy} onClick={() => go({ target: { symbol, dir: d } }, 'Saved: your direction is used from now on.')}>
          {d === 'up' ? '▲ helps it' : d === 'down' ? '▼ hurts it' : '? unclear'}</button>
      ))}
      <button className="btn !py-0 text-[11px]" disabled={busy} onClick={() => go({ target: { symbol, removed: true } }, 'Saved: not shown on this stock any more.')}>Not about this stock</button>
      <button className="btn !py-0 text-[11px]" disabled={busy} onClick={() => { if (window.confirm('Hide this event on every chart?')) go({ status: 'hidden' }, 'Hidden everywhere.') }}>Hide everywhere</button>
      {msg && <span className="text-[11px] text-amber">{msg}</span>}
    </div>
  )
}

/** Under the chart: the selected event in full. */
export function EventDetail({ m, window, setWindow, onClose, onOpen, extra }: {
  m: EventMark; window: number; setWindow: (w: number) => void; onClose: () => void; onOpen?: (symbol: string) => void; extra?: React.ReactNode
}) {
  const r = m.realized
  return (
    <section className="card" aria-label="Selected event">
      <div className="panel-title flex-wrap gap-2">
        <Pin m={m} size={18} />
        <h2 className="min-w-0 flex-1 normal-case">{m.title}</h2>
        <span className="flex gap-1" role="radiogroup" aria-label="Impact window">
          {[5, 20].map(w => <button key={w} role="radio" aria-checked={window === w} className="btn !py-0 text-[11px]" onClick={() => setWindow(w)}>{w} sessions</button>)}
        </span>
        <button className="btn !py-0" onClick={onClose} aria-label="Close the event">✕</button>
      </div>
      <div className="grid gap-x-4 gap-y-1.5 p-2 text-[12px] sm:grid-cols-2">
        <div><span className="label">When</span> {when(m)}{m.session && !m.future && m.session !== m.at.slice(0, 10) ? <span className="text-muted"> · first session that could react {m.session}</span> : null}</div>
        <div><span className="label">Source</span> {m.url ? <a className="text-amber underline" href={m.url} target="_blank" rel="noreferrer">{m.source || 'link'}</a> : m.source || '–'}</div>
        {m.detail && <div className="sm:col-span-2 text-muted">{m.detail}</div>}
        <div className="sm:col-span-2"><span className="label">Why this stock</span> <b className="text-amber">{BASIS[m.link.basis]}</b>: {m.link.text}</div>
        {!m.future && (
          <div className="sm:col-span-2 num">
            <span className="label">What it did</span>{' '}
            {r ? <>first session {r.session}: <b className={tone(r.r0)}>{pct(r.r0)}</b> (<span className={tone(r.x0)}>{pct(r.x0)}</span> vs ASPI)
              {r.x5 != null && <> · 5 sessions <b className={tone(r.x5)}>{pct(r.x5)}</b> vs ASPI</>}
              {r.x20 != null && <> · 20 sessions <b className={tone(r.x20)}>{pct(r.x20)}</b> vs ASPI</>}
              {r.so_far && <> · so far <b className={tone(r.so_far.x ?? r.so_far.r)}>{pct(r.so_far.x ?? r.so_far.r)}</b> in {r.so_far.sessions} session(s)</>}</> : 'no price data around it'}
          </div>
        )}
        {m.basket && <div className="sm:col-span-2 num"><span className="label">The named group</span> {m.basket.label}: {m.basket.x5 != null ? <b className={tone(m.basket.x5)}>{pct(m.basket.x5)}</b> : '–'} vs ASPI in 5 sessions ({m.basket.n} stocks)</div>}
        {m.expected && (
          <div className="sm:col-span-2">
            <span className="label">What usually follows</span>{' '}
            <span className={m.expected.dir === 'up' ? 'text-bull' : m.expected.dir === 'down' ? 'text-bear' : 'text-muted'}>
              {m.expected.dir === 'up' ? '▲ ' : m.expected.dir === 'down' ? '▼ ' : ''}{m.expected.text}</span>
            <span className="text-muted"> ({EXPECT_BASIS[m.expected.basis] ?? m.expected.basis}{m.expected.n ? `, n ${m.expected.n}` : ''})</span>
          </div>
        )}
        {!!m.others?.length && (
          <div className="sm:col-span-2"><span className="label">Also linked</span>{' '}
            {m.others.map(o => onOpen ? <button key={o} className="mr-1.5 text-amber underline" onClick={() => onOpen(o)}>{o.split('.')[0]}</button> : <span key={o} className="mr-1.5">{o.split('.')[0]}</span>)}
          </div>
        )}
        {extra}
        <p className="sm:col-span-2 text-[11px] text-muted">Shown beside the engines, never scored into them. A record of what followed, not a forecast.</p>
      </div>
    </section>
  )
}
