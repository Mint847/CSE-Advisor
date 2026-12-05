// "Earnings & fair value" on the Fundamentals (DES) tab: the last four quarters, TTM and forward TTM EPS, growth, P/E, values at
// several P/Es and the earnings signal. Display only: the engines' verdicts never use it.
import { useEffect, useState } from 'react'
import { api, fmt, type Earnings, type EarnQuarter } from '../api'
import { Explain } from './QuantFigures'
import { pctf } from './QuantCharts'
import { Ccy, ErrorBox, Section, Spinner } from './ui'

export const f2 = (v: number | null | undefined) => v == null || !Number.isFinite(v) ? '–' : v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
/** EPS and the ratios worked out from it: four decimals, so every figure on the card can be checked by hand. */
export const f4 = (v: number | null | undefined) => v == null || !Number.isFinite(v) ? '–' : v.toLocaleString(undefined, { minimumFractionDigits: 4, maximumFractionDigits: 4 })
/** Growth as % ("from a very small base" past ±1000%). */
export const growthText = (g: number | null | undefined) => g == null ? '–' : Math.abs(g) >= 10 ? (g > 0 ? 'up, small base' : 'down, small base') : pctf(g, 0)
const tone = (g: number | null | undefined) => g == null ? 'text-fg' : g > 0 ? 'text-bull' : g < 0 ? 'text-bear' : 'text-fg'

const GRADE_TONE: Record<string, string> = { 'STRONG BEAT': 'text-bull border-bull/60', TURNAROUND: 'text-bull border-bull/60', BEAT: 'text-bull border-bull/40',
  'IN LINE': 'text-fg border-line', MISS: 'text-bear border-bear/50', LOSS: 'text-bear border-bear/60' }
const VAL_TONE: Record<string, string> = { CHEAP: 'text-bull', FAIR: 'text-fg', RICH: 'text-bear', 'N/A': 'text-muted' }
const REACT_TONE: Record<string, string> = { 'NOT YET PRICED': 'text-amber', MOVING: 'text-fg', 'ALREADY MOVED': 'text-muted' }

/** The signal as chips: grade · valuation · reaction (each with its words, never colour alone). */
export function SignalChips({ grade, valuation, reaction, small = false }: { grade: string | null; valuation?: string | null; reaction?: string | null; small?: boolean }) {
  if (!grade) return <span className="text-[11px] text-muted">not graded</span>
  const cls = `chip !normal-case border ${small ? '!h-auto !px-1 !py-0 text-[10px]' : ''}`
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <span className={`${cls} ${GRADE_TONE[grade] ?? 'text-fg border-line'}`}>{grade}</span>
      {valuation && valuation !== 'N/A' && <span className={`${cls} border-line ${VAL_TONE[valuation] ?? ''}`}>{valuation}</span>}
      {reaction && <span className={`${cls} border-line ${REACT_TONE[reaction] ?? ''}`}>{reaction}</span>}
    </span>
  )
}

function SourceMark({ q }: { q: EarnQuarter }) {
  const label = q.source === 'pdf' ? 'statement' : q.source === 'manual' ? 'typed in' : 'TradingView'
  return (
    <span className={`ml-1 text-[9px] ${q.status === 'verified' ? 'text-muted' : 'text-warn'}`} title={q.check ?? label}>
      {q.status === 'verified' ? label : 'unconfirmed'}
    </span>
  )
}

/** Quarterly EPS bars, the same quarter a year earlier as an outlined bar beside each one; hover for the figures. */
export function EpsBars({ quarters, currency }: { quarters: Pick<EarnQuarter, 'period' | 'label' | 'eps' | 'yoy'>[]; currency?: string | null }) {
  const [hi, setHi] = useState<number | null>(null)
  const qs = quarters.slice(-12)
  const byP = new Map(quarters.map(q => [q.period, q.eps]))
  const yearAgo = (p: string) => { const d = new Date(p + 'T00:00:00'); d.setFullYear(d.getFullYear() - 1); const iso = new Date(d.getFullYear(), d.getMonth() + 1, 0); return byP.get(`${iso.getFullYear()}-${String(iso.getMonth() + 1).padStart(2, '0')}-${String(iso.getDate()).padStart(2, '0')}`) ?? null }
  const vals = qs.flatMap(q => [q.eps, yearAgo(q.period) ?? 0])
  const max = Math.max(0.0001, ...vals), min = Math.min(0, ...vals)
  const W = 600, H = 150, top = 8, bw = W / qs.length
  const y = (v: number) => top + (max - v) / (max - min) * (H - top)
  const cur = hi != null ? qs[hi] : qs[qs.length - 1]
  const ya = cur ? yearAgo(cur.period) : null
  return (
    <figure className="min-w-0" aria-label="Quarterly EPS">
      <figcaption className="flex flex-wrap items-center gap-x-3 px-1 text-[11px]">
        <span className="label">EPS by quarter<Ccy c={currency} what="EPS" /></span>
        <span className="flex items-center gap-1"><svg width="10" height="8" aria-hidden="true"><rect width="10" height="8" rx="1" fill="#2f8fd6" /></svg><span className="text-muted">quarter</span></span>
        <span className="flex items-center gap-1"><svg width="10" height="8" aria-hidden="true"><rect x="0.5" y="0.5" width="9" height="7" rx="1" fill="none" stroke="var(--muted)" /></svg><span className="text-muted">same quarter a year earlier</span></span>
        {cur && <span className="num text-fg">{cur.label}: <b>{f4(cur.eps)}</b>{ya != null && <> vs {f4(ya)} <span className={tone(cur.yoy)}>({growthText(cur.yoy)})</span></>}</span>}
      </figcaption>
      <svg viewBox={`0 0 ${W} ${H + 16}`} className="h-auto w-full" role="img" onMouseLeave={() => setHi(null)}>
        <line x1={0} x2={W} y1={y(0)} y2={y(0)} stroke="var(--text)" strokeOpacity="0.35" />
        {qs.map((q, i) => {
          const prev = yearAgo(q.period)
          const x = i * bw
          const h0 = Math.abs(y(q.eps) - y(0)), hp = prev == null ? 0 : Math.abs(y(prev) - y(0))
          return (
            <g key={q.period} onMouseEnter={() => setHi(i)}>
              <rect x={x} y={0} width={bw} height={H} fill="transparent" />
              {prev != null && <rect x={x + bw * 0.14} y={prev >= 0 ? y(prev) : y(0)} width={bw * 0.34} height={Math.max(1, hp)} rx={2} fill="none" stroke="var(--muted)" />}
              <rect x={x + bw * 0.5} y={q.eps >= 0 ? y(q.eps) : y(0)} width={bw * 0.34} height={Math.max(1, h0)} rx={2} fill="#2f8fd6"
                    opacity={hi == null || hi === i ? 1 : 0.55}><title>{`${q.label}: ${f4(q.eps)}${prev != null ? ` (a year earlier ${f4(prev)})` : ''}`}</title></rect>
              <text x={x + bw / 2} y={H + 12} fontSize="9" textAnchor="middle" fill="var(--muted)">{q.label.slice(4)}</text>
            </g>
          )
        })}
      </svg>
    </figure>
  )
}

/** The P/E at each quarter-end (price that day ÷ the 12 months of EPS to that quarter), the median of those, and now.
 *  A 12 months that made a loss has no P/E: a gap with "loss" under it. Hover a point for its figures. */
export function PeHistory({ h }: { h: NonNullable<Earnings['pe_history']> }) {
  const [hi, setHi] = useState<number | null>(null)
  const pts = h.points
  if (pts.length < 2) return (
    <figure className="min-w-0" aria-label="P/E by quarter">
      <figcaption className="px-1 text-[11px]"><span className="label">P/E by quarter</span></figcaption>
      <p className="px-1 py-6 text-[12px] text-muted">Needs at least two quarter-ends with 12 months of EPS behind them.</p>
    </figure>
  )
  const vals = [...pts.map(p => p.pe).filter((v): v is number => v != null), ...(h.median != null ? [h.median] : []), ...(h.now != null ? [h.now] : [])]
  const cap = vals.length ? Math.min(Math.max(...vals), (h.median ?? Math.max(...vals)) * 4) : 10   // one wild quarter doesn't flatten the rest
  const max = Math.max(1, cap * 1.1)
  const W = 600, H = 150, top = 8, n = pts.length + (h.now != null ? 1 : 0), bw = W / n
  const y = (v: number) => top + (max - Math.min(v, max)) / max * (H - top)
  const cx = (i: number) => i * bw + bw / 2
  const segs: string[] = []
  let cur = ''
  pts.forEach((p, i) => { if (p.pe == null) { if (cur) segs.push(cur); cur = '' } else cur += `${cur ? 'L' : 'M'}${cx(i)},${y(p.pe)}` })
  if (cur) segs.push(cur)
  const sel = hi != null ? pts[hi] : null
  const COLOR = '#b8890a'                       // the second slot of the app's validated chart palette (EPS bars use the first)
  return (
    <figure className="min-w-0" aria-label="P/E by quarter">
      <figcaption className="flex flex-wrap items-center gap-x-3 px-1 text-[11px]">
        <span className="label">P/E by quarter</span>
        {h.median != null && <span className="flex items-center gap-1"><svg width="14" height="8" aria-hidden="true"><line x1="0" x2="14" y1="4" y2="4" stroke="var(--muted)" strokeDasharray="3 2" /></svg><span className="text-muted">median {f2(h.median)}</span></span>}
        {sel ? <span className="num text-fg">{sel.label}: {sel.pe != null ? <b>P/E {f2(sel.pe)}</b> : <b className="text-bear">loss (no P/E)</b>} <span className="text-muted">· price {f2(sel.price)} · 12m EPS {f4(sel.ttm)}</span></span>
          : h.now != null && <span className="num text-fg">Now: <b>P/E {f2(h.now)}</b></span>}
      </figcaption>
      <svg viewBox={`0 0 ${W} ${H + 16}`} className="h-auto w-full" role="img" onMouseLeave={() => setHi(null)}
           aria-label={`P/E at each quarter-end${h.median != null ? `, median ${f2(h.median)}` : ''}${h.now != null ? `, now ${f2(h.now)}` : ''}`}>
        {h.median != null && <line x1={0} x2={W} y1={y(h.median)} y2={y(h.median)} stroke="var(--muted)" strokeDasharray="5 4" strokeOpacity="0.8" />}
        {segs.map((d, i) => <path key={i} d={d} fill="none" stroke={COLOR} strokeWidth={2} />)}
        {pts.map((p, i) => (
          <g key={p.period} onMouseEnter={() => setHi(i)}>
            <rect x={i * bw} y={0} width={bw} height={H} fill="transparent" />
            {p.pe != null
              ? <circle cx={cx(i)} cy={y(p.pe)} r={hi === i ? 5 : 3.5} fill={COLOR} stroke="var(--panel)" strokeWidth={1.5}><title>{`${p.label}: P/E ${f2(p.pe)}`}</title></circle>
              : <text x={cx(i)} y={H - 4} fontSize="9" textAnchor="middle" fill="var(--bear)">loss</text>}
            <text x={cx(i)} y={H + 12} fontSize="9" textAnchor="middle" fill="var(--muted)">{p.label.slice(4)}</text>
          </g>
        ))}
        {h.now != null && (
          <g>
            <circle cx={cx(pts.length)} cy={y(h.now)} r={4.5} fill="none" stroke={COLOR} strokeWidth={2}><title>{`Now: P/E ${f2(h.now)}`}</title></circle>
            <text x={cx(pts.length)} y={H + 12} fontSize="9" textAnchor="middle" fill="var(--text)">now</text>
          </g>
        )}
      </svg>
    </figure>
  )
}

function TypeIn({ symbol, period, label, onSaved }: { symbol: string; period: string; label: string; onSaved: () => void }) {
  const [v, setV] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const save = async () => {
    const n = Number(v.replace(/,/g, ''))
    if (v.trim() === '' || !Number.isFinite(n)) { setErr('Enter the EPS as a number'); return }
    setBusy(true); setErr(null)
    try { await api.setEarningsQuarter(symbol, period, n, 'typed from the statement'); setV(''); onSaved() } catch (e) { setErr(String((e as Error).message)) } finally { setBusy(false) }
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <label className="flex items-center gap-1 text-[11px]">{label} EPS
        <input className="input w-24 !py-0.5 text-[11px] num" inputMode="decimal" value={v} onChange={e => setV(e.target.value)} aria-label={`${label} EPS`} /></label>
      <button className="btn !px-2 !py-0.5 text-[11px]" disabled={busy} onClick={save}>Save</button>
      {err && <span className="text-[11px] text-bear" role="alert">{err}</span>}
    </span>
  )
}

export default function EarningsCard({ symbol }: { symbol: string }) {
  const [d, setD] = useState<Earnings | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [extra, setExtra] = useState('')
  const [pes, setPes] = useState<number[]>([])
  const load = (p = pes) => api.earnings(symbol, p).then(x => { setD(x); setErr(null) }).catch(e => setErr(String(e.message ?? e)))
  useEffect(() => { setD(null); setPes([]); api.earnings(symbol).then(setD).catch(e => setErr(String(e.message ?? e))) }, [symbol])

  if (err) return <ErrorBox msg={err} />
  if (!d) return <Section title="Earnings & fair value" className="lg:col-span-2"><Spinner label="Reading the quarters…" /></Section>
  if (!d.available) return <Section title="Earnings & fair value" className="lg:col-span-2"><p className="text-[12px] text-muted">{d.reason}</p></Section>
  const c = d.card!, sig = d.signal!, x = d.extras!, px = d.price
  const ccy = d.currency ?? 'LKR'
  const addPe = () => { const n = Number(extra); if (n > 0 && n < 1000) { const p = [...pes, n].slice(-3); setPes(p); setExtra(''); load(p) } }

  return (
    <Section className="lg:col-span-2" title={<>Earnings &amp; fair value <span className="ml-2 font-normal normal-case text-muted">{d.latest!.label} · {d.latest!.fiscal}{d.fy_assumed ? ' (year end assumed March)' : ''}</span></>}
      right={<span className="pr-2"><SignalChips grade={sig.grade} valuation={sig.valuation} reaction={sig.reaction} /></span>}>
      <div className="space-y-3">
        {d.pending_statement && (
          <div className="border border-warn/60 px-2 py-1.5 text-[12px]" role="status">
            <b className="text-warn">The {d.pending_statement.label} statement is out</b> ({d.pending_statement.released_at}) but {d.pending_statement.why}.{' '}
            <a className="text-amber underline" href={d.pending_statement.url} target="_blank" rel="noreferrer">Open it</a> and type its EPS in:{' '}
            <TypeIn symbol={symbol} period={d.pending_statement.period} label={d.pending_statement.label} onSaved={() => load()} />
          </div>
        )}
        <ul className="list-disc space-y-0.5 pl-5 text-[12px]">{d.summary!.map(s => <li key={s}>{s}</li>)}</ul>

        <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] [&>*]:min-w-0">
          {/* the analyst-style card */}
          <div className="space-y-2">
            {c.complete ? (
              <div className="scroll-thin overflow-x-auto"><table className="bb-table num w-full text-[12px]">
                <thead><tr><th>Quarter<Ccy c={ccy} what="EPS, TTM and the price" /></th><th className="text-right"><Explain k="eps_q">EPS</Explain></th><th className="text-right">vs year ago</th></tr></thead>
                <tbody>
                  {d.card_quarters!.map(q => (
                    <tr key={q.period}>
                      <td>{q.label} <span className="block text-[10px] text-muted sm:inline">{q.fiscal}</span></td>
                      <td className="text-right"><b className="text-fg">{f4(q.eps)}</b><SourceMark q={q} />
                        {q.url && <a className="ml-1 text-[10px] text-amber" href={q.url} target="_blank" rel="noreferrer" aria-label={`${q.label} statement`}>pdf</a>}</td>
                      <td className={`text-right ${tone(q.yoy)}`}>{growthText(q.yoy)}</td>
                    </tr>
                  ))}
                  <tr className="border-t border-line"><td><Explain k="ttm_eps">TTM EPS</Explain></td><td className="text-right"><b className="text-fg">{f4(c.ttm)}</b></td><td className={`text-right ${tone(c.yoy_ttm)}`}>{growthText(c.yoy_ttm)}</td></tr>
                  <tr><td><Explain k="fwd_ttm">Forward TTM EPS</Explain><span className="block text-[10px] text-muted">assumes next quarter = this one</span></td>
                    <td className="text-right"><b className="text-fg">{f4(c.fwd_ttm)}</b></td><td /></tr>
                </tbody>
              </table></div>
            ) : <p className="text-[12px] text-muted">The card needs four quarters in a row: {c.reason}.</p>}
            <div className="flex flex-wrap gap-1.5 text-[12px]">
              <span className="chip bg-panel-3 !normal-case !font-normal"><Explain k="yoy_q">YoY</Explain>&nbsp;<b className={tone(c.yoy_q)}>{growthText(c.yoy_q)}</b></span>
              <span className="chip bg-panel-3 !normal-case !font-normal"><Explain k="qoq">QoQ</Explain>&nbsp;<b className={tone(c.qoq)}>{growthText(c.qoq)}</b></span>
              <span className="chip bg-panel-3 !normal-case !font-normal">CMP&nbsp;<b className="text-fg num">{fmt(px?.price)}</b><span className="ml-1 text-[10px] text-muted">{px?.as_of}</span></span>
              <span className="chip bg-panel-3 !normal-case !font-normal"><Explain k="pe">P/E</Explain>&nbsp;<b className="text-fg num">{f4(c.pe)}</b></span>
              <span className="chip bg-panel-3 !normal-case !font-normal"><Explain k="fwd_pe">Fwd P/E</Explain>&nbsp;<b className="text-fg num">{f4(c.fwd_pe)}</b></span>
            </div>
          </div>

          {/* values at P/Es */}
          <div className="space-y-2">
            {d.grid_note && (
              <div className={`border px-2 py-1.5 text-[12px] ${d.grid_basis === 'ttm' ? 'border-line' : 'border-warn/60'}`} role="note">
                <b className={d.grid_basis === 'ttm' ? 'text-fg' : 'text-warn'}>{d.grid_basis === 'ttm' ? 'Valued on the last 12 months' : d.grid_basis === 'book' ? 'No P/E values: valued on book instead' : 'No values for this stock yet'}</b>
                <p className="mt-0.5 text-muted">{d.grid_note}</p>
              </div>
            )}
            {d.grid!.length > 0 && (
              <div className="scroll-thin overflow-x-auto"><table className="bb-table num w-full text-[12px]" aria-label="Values at several P/E ratios">
                <thead><tr><th><Explain k="value_at_pe">Value at a P/E</Explain>{d.grid_basis === 'ttm' && <span className="ml-1 font-normal normal-case text-muted">(last 12 months' EPS)</span>}</th><th className="text-right">P/E</th><th className="text-right">Value<Ccy c={ccy} what="Values (share prices)" /></th><th className="text-right">Increase</th></tr></thead>
                <tbody>{d.grid!.map(g => (
                  <tr key={g.label + g.per}><td>{g.label}</td><td className="text-right">{f4(g.per)}</td><td className="text-right"><b className="text-fg">{f2(g.value)}</b></td>
                    <td className={`text-right ${tone(g.increase)}`}>{pctf(g.increase, 0)}</td></tr>
                ))}</tbody>
              </table></div>
            )}
            {(d.book_grid?.length ?? 0) > 0 && (
              <div className="scroll-thin overflow-x-auto"><table className="bb-table num w-full text-[12px]" aria-label="Values at multiples of book value">
                <thead><tr><th>Value at a price-to-book</th><th className="text-right">P/BV</th><th className="text-right">Value<Ccy c={ccy} what="Values (share prices)" /></th><th className="text-right">Increase</th></tr></thead>
                <tbody>{d.book_grid!.map(g => (
                  <tr key={g.label + g.per}><td>{g.label}</td><td className="text-right">{f4(g.per)}</td><td className="text-right"><b className="text-fg">{f2(g.value)}</b></td>
                    <td className={`text-right ${tone(g.increase)}`}>{pctf(g.increase, 0)}</td></tr>
                ))}</tbody>
              </table></div>
            )}
            <div className="flex flex-wrap items-center gap-1 text-[11px]">
              {d.grid!.length > 0 && <>                {/* only where there are values at a P/E to add to */}
                <label className="flex items-center gap-1">Add a P/E <input className="input w-16 !py-0.5 text-[11px] num" inputMode="decimal" value={extra} onChange={e => setExtra(e.target.value)}
                  onKeyDown={e => e.key === 'Enter' && addPe()} aria-label="Another P/E to value it at" /></label>
                <button className="btn !px-2 !py-0.5 text-[11px]" onClick={addPe}>Add</button>
              </>}
              {d.peers && <span className="text-muted">Sector ({d.peers.sector ?? '?'}) median {f4(d.peers.sector_median)} from {d.peers.sector_n} companies · market median {f4(d.peers.market_median)}{d.peers.market_pe ? ` · CSE market P/E ${f4(d.peers.market_pe)}` : ''}</span>}
            </div>
            <table className="bb-table w-full table-fixed text-[12px] [&_td]:!whitespace-normal [&_td]:break-words" aria-label="The earnings signal">
              <tbody>
                <tr><td className="w-24"><Explain k="e_grade">Results</Explain></td><td>{sig.gradable ? <><b className="text-fg">{sig.grade}</b> <span className="text-muted">{sig.grade_why}</span></> : <span className="text-warn">{sig.why}</span>}</td></tr>
                {sig.gradable && <tr><td><Explain k="e_valuation">Valuation</Explain></td><td><b className="text-fg">{sig.valuation}</b> <span className="text-muted">{sig.valuation_why}</span></td></tr>}
                {sig.reaction && <tr><td><Explain k="e_reaction">Reaction</Explain></td><td><b className="text-fg">{sig.reaction}</b> <span className="text-muted">{sig.reaction_why}</span></td></tr>}
                {sig.notes.map(n => <tr key={n}><td className="text-warn">Check</td><td className="text-warn">{n}</td></tr>)}
              </tbody>
            </table>
          </div>
        </div>

        <div className="flex flex-wrap gap-1.5 text-[12px]">
          <span className="chip bg-panel-3 !h-auto !normal-case !font-normal"><Explain k="earnings_yield">Earnings yield</Explain>&nbsp;<b className="text-fg">{pctf(x.earnings_yield, 1, false)}</b>{x.tbill_pct != null && <span className="ml-1 text-muted">vs T-bill {x.tbill_pct.toFixed(2)}%</span>}</span>
          {x.pbv != null && x.nav && <span className="chip bg-panel-3 !h-auto !normal-case !font-normal" title={`Net assets per share ${f4(x.nav.value)}, as at ${x.nav.as_of} (${x.nav.source === 'pdf' ? 'statement' : 'TradingView'})`}>P/BV&nbsp;<b className="text-fg">{f4(x.pbv)}</b><span className="ml-1 text-muted">NAV {f4(x.nav.value)} {ccy} · {x.nav.as_of}</span></span>}
          <span className="chip bg-panel-3 !h-auto !normal-case !font-normal"><Explain k="peg">PEG</Explain>&nbsp;<b className="text-fg">{f4(x.peg)}</b></span>
          <span className="chip bg-panel-3 !h-auto !normal-case !font-normal"><Explain k="consistency">Quarters growing</Explain>&nbsp;<b className="text-fg">{x.consistency.up} of {x.consistency.of}</b></span>
          {x.revenue_yoy != null && <span className="chip bg-panel-3 !h-auto !normal-case !font-normal">Revenue vs year ago&nbsp;<b className={tone(x.revenue_yoy)}>{growthText(x.revenue_yoy)}</b></span>}
          {x.margin != null && <span className="chip bg-panel-3 !h-auto !normal-case !font-normal">Net margin&nbsp;<b className="text-fg">{pctf(x.margin, 1, false)}</b>{x.margin_year_ago != null && <span className="ml-1 text-muted">a year ago {pctf(x.margin_year_ago, 1, false)}</span>}</span>}
          {x.dividend_yield != null && <span className="chip bg-panel-3 !h-auto !normal-case !font-normal">Dividend yield (12m)&nbsp;<b className="text-fg">{pctf(x.dividend_yield, 1, false)}</b></span>}
          {x.seasonality?.warning && <span className="chip border border-warn/60 !h-auto !whitespace-normal !normal-case text-warn">Seasonal: {x.seasonality.warning}</span>}
          {x.seasonality?.note && <span className="chip bg-panel-3 !h-auto !whitespace-normal !normal-case !font-normal text-muted">{x.seasonality.note}</span>}
        </div>

        <div className="grid gap-2 lg:grid-cols-2 [&>*]:min-w-0">
          <div className="card p-2"><EpsBars quarters={d.quarters!} currency={ccy} /></div>
          {d.pe_history && <div className="card p-2"><PeHistory h={d.pe_history} /></div>}
        </div>

        {d.quality!.length > 0 && <ul className="space-y-0.5 text-[11px] text-muted" aria-label="Data quality">{d.quality!.map(q => <li key={q}>• {q}</li>)}</ul>}
        {d.latest!.status !== 'verified' && !d.pending_statement && (
          <div className="text-[12px]"><span className="text-warn">The latest figure is unconfirmed.</span> If the statement shows a different EPS, type it in:{' '}
            <TypeIn symbol={symbol} period={d.latest!.period} label={d.latest!.label} onSaved={() => load()} /></div>
        )}
        <p className="text-[11px] text-muted">EPS history from TradingView; a new quarter is read from the CSE statement the moment it is posted. Method as in the analysts' posts:
          TTM = last four quarters, forward TTM = TTM − oldest + latest. A what-if, not a forecast or advice; the engines' verdicts do not use this card.</p>
      </div>
    </Section>
  )
}
