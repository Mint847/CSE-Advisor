// EARN on a world stock (GLB): the quarters with the reported figure against analysts' estimate (beat / miss), TTM and
// forward TTM EPS, values at several P/Es, the next report date in Colombo time, TradingView's ratios and analysts' view.
// Display only: no engine uses it, and none of it was tested for an edge.
import { useEffect, useState } from 'react'
import { api, type WorldEarnings as WE, type WorldQuarter } from '../api'
import { Explain } from './QuantFigures'
import { pctf } from './QuantCharts'
import { EpsBars, SignalChips, f2, f4, growthText } from './EarningsCard'
import { Ccy, ErrorBox, Section, Spinner } from './ui'
import { big } from '../pages/Global'

const tone = (g: number | null | undefined) => g == null ? 'text-fg' : g > 0 ? 'text-bull' : g < 0 ? 'text-bear' : 'text-fg'
/** A surprise in words and colour: "+7.6% beat" / "−2.1% miss". */
export function Surprise({ v, small = false }: { v: number | null | undefined; small?: boolean }) {
  if (v == null) return <span className="text-muted">–</span>
  const word = v > 1 ? 'beat' : v < -1 ? 'miss' : 'in line'
  return <span className={`num ${v > 1 ? 'text-bull' : v < -1 ? 'text-bear' : 'text-fg'} ${small ? 'text-[11px]' : ''}`}>{v >= 0 ? '+' : ''}{v.toFixed(1)}% {word}</span>
}

function NextReport({ n }: { n: WE['next'] }) {
  if (!n) return <span className="text-muted">no date yet</span>
  return (
    <span>
      <b className="text-fg">{n.date}</b> <span className="text-muted">({n.days === 0 ? 'today' : n.days === 1 ? 'tomorrow' : n.days > 0 ? `in ${n.days} days` : `${-n.days} days ago`}) · {n.when}</span>
      {n.colombo && <> · about <b className="text-fg">{n.colombo}</b> Colombo</>}
      {n.eps_est != null && <> · EPS estimate <b className="text-fg num">{f4(n.eps_est)}</b></>}
      {n.rev_est != null && <> · revenue estimate <b className="text-fg num">{big(n.rev_est)}</b></>}
      {(n.eps_est != null || n.rev_est != null) && <span className="text-muted"> {n.est_currency}</span>}
    </span>
  )
}

function QuarterTable({ qs, ccy }: { qs: WorldQuarter[]; ccy: string | null | undefined }) {
  const rows = [...qs].reverse().slice(0, 8)
  return (
    <div className="scroll-thin overflow-x-auto">
      <table className="bb-table num w-full text-[12px]" aria-label="Quarters against the estimates">
        <thead><tr>
          <th className="text-left">Quarter<Ccy c={ccy} what="EPS and revenue" /></th><th className="text-right"><Explain k="eps_q">EPS</Explain></th><th className="text-right">vs year ago</th>
          <th className="text-right">Reported vs estimate<Ccy c={qs.find(q => q.est_currency)?.est_currency ?? 'USD'} what="The reported figure and the estimate" /></th><th className="text-right">EPS surprise</th><th className="text-right">Revenue</th><th className="text-right">Revenue surprise</th><th className="text-left">Reported</th>
        </tr></thead>
        <tbody>{rows.map(q => (
          <tr key={q.period}>
            <td className="text-left">{q.label}</td>
            <td className="text-right"><b className="text-fg">{f4(q.eps)}</b>
              {q.sec_eps != null && <span className={`ml-1 text-[9px] ${q.sec_form?.includes('differs') ? 'text-warn' : 'text-muted'}`} title={`As filed with the SEC: ${f4(q.sec_eps)} (${q.sec_form})`}>{q.sec_form?.includes('differs') ? 'SEC differs' : 'SEC ✓'}</span>}</td>
            <td className={`text-right ${tone(q.yoy)}`}>{growthText(q.yoy)}</td>
            <td className="text-right">{q.eps_actual != null && q.eps_estimate != null ? <>{f4(q.eps_actual)} <span className="text-muted">vs {f4(q.eps_estimate)}{q.est_currency && q.est_currency !== ccy ? ` ${q.est_currency}` : ''}</span></> : <span className="text-muted">–</span>}</td>
            <td className="text-right"><Surprise v={q.eps_surprise} /></td>
            <td className="text-right">{big(q.revenue)}{q.rev_yoy != null && <span className={`ml-1 text-[10px] ${tone(q.rev_yoy)}`}>{growthText(q.rev_yoy)}</span>}</td>
            <td className="text-right"><Surprise v={q.rev_surprise} /></td>
            <td className="text-left text-[11px] text-muted">{q.reported_colombo ? `${q.reported_colombo}${q.report_time === 'amc' ? ' · after close' : q.report_time === 'bmo' ? ' · before open' : ''}` : '–'}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  )
}

export default function WorldEarnings({ symbol }: { symbol: string }) {
  const [d, setD] = useState<WE | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [pes, setPes] = useState<number[]>([])
  const [extra, setExtra] = useState('')
  const load = (p = pes) => api.worldEarnings(symbol, p).then(x => { setD(x); setErr(null) }).catch(e => setErr(String(e.message ?? e)))
  useEffect(() => { setD(null); setPes([]); api.worldEarnings(symbol).then(setD).catch(e => setErr(String(e.message ?? e))) }, [symbol])
  if (err) return <ErrorBox msg={err} />
  if (!d) return <Section title="Earnings"><Spinner label="Reading the quarters…" /></Section>
  if (!d.available) return (
    <Section title="Earnings"><p className="text-[12px] text-muted">{d.reason}</p>
      {d.next && <p className="mt-1 text-[12px]">Next report: <NextReport n={d.next} /></p>}</Section>
  )
  const c = d.card!, sig = d.signal!, lat = d.latest!, r = d.ratios!, an = d.analysts!
  const ccy = d.currency
  const addPe = () => { const n = Number(extra); if (n > 0 && n < 1000) { const p = [...pes, n].slice(-3); setPes(p); setExtra(''); load(p) } }
  return (
    <div className="space-y-2">
      <Section title={<>Earnings <span className="ml-2 font-normal normal-case text-muted">latest {lat.label}{lat.reported_colombo ? ` · reported ${lat.reported_colombo} Colombo` : ''}</span></>}
        right={<span className="pr-2"><SignalChips grade={sig.grade} valuation={sig.valuation} reaction={sig.reaction} /></span>}>
        <div className="space-y-3">
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
            <span><span className="label mr-1">Next report</span><NextReport n={d.next} /></span>
          </div>
          {lat.eps_estimate != null && (
            <div className="grid gap-2 sm:grid-cols-2">
              <div className="border border-line px-2.5 py-2">
                <div className="label">EPS vs the analysts' estimate<Ccy c={lat.est_currency ?? 'USD'} what="EPS and its estimate" /></div>
                <div className="mt-0.5 text-[15px] num"><b className="text-fg">{f4(lat.eps_actual)}</b> <span className="text-muted">vs {f4(lat.eps_estimate)}</span> <Surprise v={lat.eps_surprise} /></div>
              </div>
              <div className="border border-line px-2.5 py-2">
                <div className="label">Revenue vs the estimate<Ccy c={lat.est_currency ?? 'USD'} what="Revenue and its estimate" /></div>
                <div className="mt-0.5 text-[15px] num">{lat.revenue_actual != null ? <><b className="text-fg">{big(lat.revenue_actual)}</b> <span className="text-muted">vs {big(lat.revenue_estimate)}</span> <Surprise v={lat.rev_surprise} /></> : <span className="text-muted">–</span>}</div>
              </div>
            </div>
          )}
          <table className="bb-table w-full table-fixed text-[12px] [&_td]:!whitespace-normal [&_td]:break-words" aria-label="The earnings signal">
            <tbody>
              <tr><td className="w-24"><Explain k="e_grade">Results</Explain></td><td>{sig.gradable ? <><b className="text-fg">{sig.grade}</b> <span className="text-muted">{sig.grade_why}{sig.basis === 'year_ago' ? ' (no estimate: graded against the same quarter a year ago)' : ''}</span></> : <span className="text-warn">{sig.why}</span>}</td></tr>
              {sig.valuation && <tr><td><Explain k="e_valuation">Valuation</Explain></td><td><b className="text-fg">{sig.valuation}</b> <span className="text-muted">{sig.valuation_why}</span></td></tr>}
              {sig.reaction && <tr><td><Explain k="e_reaction">Reaction</Explain></td><td><b className="text-fg">{sig.reaction}</b> <span className="text-muted">{sig.reaction_why}</span></td></tr>}
              {(an.rating || an.target) && <tr><td>Analysts</td><td>{an.rating && <b className="text-fg">{an.rating}</b>} {an.target != null && <span className="text-muted">· average target <b className="text-fg num">{f2(an.target)}</b> {an.target_currency}{an.upside != null && <> ({pctf(an.upside, 0)} from here)</>}</span>}</td></tr>}
              {sig.notes.map(n => <tr key={n}><td className="text-warn">Check</td><td className="text-warn">{n}</td></tr>)}
            </tbody>
          </table>
          <QuarterTable qs={d.quarters!} ccy={ccy} />
        </div>
      </Section>

      <div className="grid gap-2 lg:grid-cols-2 [&>*]:min-w-0">
        <Section title={<>TTM, forward TTM and P/E<Ccy c={ccy} what="EPS and the price" /></>}>
          {c.complete ? (
            <div className="space-y-2">
              <div className="scroll-thin overflow-x-auto"><table className="bb-table num w-full text-[12px]">
                <tbody>
                  {d.card_quarters!.map(q => <tr key={q.period}><td>{q.label}</td><td className="text-right"><b className="text-fg">{f4(q.eps)}</b></td><td className={`text-right ${tone(q.yoy)}`}>{growthText(q.yoy)}</td></tr>)}
                  <tr className="border-t border-line"><td><Explain k="ttm_eps">TTM EPS</Explain></td><td className="text-right"><b className="text-fg">{f4(c.ttm)}</b></td><td className={`text-right ${tone(c.yoy_ttm)}`}>{growthText(c.yoy_ttm)}</td></tr>
                  <tr><td><Explain k="fwd_ttm">Forward TTM EPS</Explain><span className="block text-[10px] text-muted">assumes next quarter = this one</span></td><td className="text-right"><b className="text-fg">{f4(c.fwd_ttm)}</b></td><td /></tr>
                </tbody>
              </table></div>
              <div className="flex flex-wrap gap-1.5 text-[12px]">
                <span className="chip bg-panel-3 !normal-case !font-normal">Price&nbsp;<b className="text-fg num">{f2(d.price?.price)}</b><span className="ml-1 text-[10px] text-muted">{d.trade_currency}</span></span>
                <span className="chip bg-panel-3 !normal-case !font-normal"><Explain k="pe">P/E</Explain>&nbsp;<b className="text-fg num">{f4(c.pe)}</b></span>
                <span className="chip bg-panel-3 !normal-case !font-normal"><Explain k="fwd_pe">Fwd P/E</Explain>&nbsp;<b className="text-fg num">{f4(c.fwd_pe)}</b></span>
              </div>
            </div>
          ) : <p className="text-[12px] text-muted">The card needs four quarters in a row: {c.reason}.</p>}
        </Section>
        <Section title={<>Values at several P/Es<Ccy c={d.trade_currency ?? ccy} what="Values (share prices)" /></>}>
          {d.grid!.length > 0 ? (
            <div className="scroll-thin overflow-x-auto"><table className="bb-table num w-full text-[12px]" aria-label="Values at several P/E ratios">
              <thead><tr><th><Explain k="value_at_pe">Value at a P/E</Explain></th><th className="text-right">P/E</th><th className="text-right">Value</th><th className="text-right">Increase</th></tr></thead>
              <tbody>{d.grid!.map(g => (
                <tr key={g.label + g.per}><td>{g.label}</td><td className="text-right">{f4(g.per)}</td><td className="text-right"><b className="text-fg">{f2(g.value)}</b></td>
                  <td className={`text-right ${tone(g.increase)}`}>{pctf(g.increase, 0)}</td></tr>
              ))}</tbody>
            </table></div>
          ) : <p className="text-[12px] text-muted">No values: {!d.price?.price ? 'no price yet' : c.complete ? 'the forward TTM is not a profit' : 'the card is incomplete'}.</p>}
          <div className="mt-1.5 flex flex-wrap items-center gap-1 text-[11px]">
            <label className="flex items-center gap-1">Add a P/E <input className="input w-16 !py-0.5 text-[11px] num" inputMode="decimal" value={extra} onChange={e => setExtra(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && addPe()} aria-label="Another P/E to value it at" /></label>
            <button className="btn !px-2 !py-0.5 text-[11px]" onClick={addPe}>Add</button>
            {d.peers && <span className="text-muted">US large-cap {d.peers.sector} median P/E {f4(d.peers.pe)} (forward {f4(d.peers.fwd_pe)}) from {d.peers.n} companies</span>}
          </div>
        </Section>
      </div>

      <Section title={<>Ratios (TradingView)<Ccy c={d.figures_currency ?? ccy} what="Market cap, revenue and net income" /></>}>
        <div className="flex flex-wrap gap-1.5 text-[12px]">
          {([['P/E (TTM)', f4(r.pe)], ['Forward P/E (next year, analysts)', f4(r.fwd_pe)], ['Price / sales', f4(r.ps)], ['Net margin', r.net_margin != null ? `${r.net_margin.toFixed(1)}%` : '–'],
             ['Return on equity', r.roe != null ? `${r.roe.toFixed(1)}%` : '–'], ['Debt / equity', f4(r.debt_to_equity)], ['Market cap', big(r.market_cap)],
             ['Revenue (TTM)', big(r.revenue_ttm)], ['Net income (TTM)', big(r.net_income_ttm)], ['Dividend yield', r.dividend_yield != null ? `${r.dividend_yield.toFixed(2)}%` : '–']] as [string, string][])
            .map(([k, v]) => <span key={k} className="chip bg-panel-3 !h-auto !normal-case !font-normal">{k}&nbsp;<b className="text-fg num">{v}</b></span>)}
        </div>
      </Section>

      <div className="card max-w-[760px] p-2"><EpsBars quarters={d.quarters!} currency={ccy} /></div>
      {(d.notes?.length ?? 0) > 0 && <ul className="space-y-0.5 text-[11px] text-warn">{d.notes!.map(n => <li key={n}>• {n}</li>)}</ul>}
      <p className="text-[11px] text-muted">Quarterly EPS, revenue and profit from TradingView ({ccy}); the reported-vs-estimate pair is the data provider's (often adjusted EPS, which can differ from the diluted figure in the first column){d.sec ? '; "SEC ✓" = the same EPS is in the company’s 10-Q / 10-K' : ''}. Grade: the EPS surprise first (more than +1% = BEAT, +5% with revenue at or above its estimate and EPS up on a year ago = STRONG BEAT, below −1% = MISS). A what-if and a record, not advice; nothing here was tested for an edge.</p>
    </div>
  )
}
