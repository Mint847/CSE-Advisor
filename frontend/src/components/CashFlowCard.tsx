// The three cash flows on the Fundamentals tab: operating, investing, financing and free cash flow, each with its sign,
// what it means for this kind of business, the life-cycle stage, the industry comparison and the history. Display only.
// 2 Dec 2026: a period selector (last 12 months by default, as printed, latest quarter, last full year) with exact dates and
// how each was worked out, restated figures flagged, the trend, statement vs TradingView, and a lender's own figures.
import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, fmt, fmtBig, type CashFlowReading, type CashPeriodKey } from '../api'
import BankCashPanel from './BankCashPanel'
import CashFlowTrend from './CashFlowTrend'
import { rs, sourceText, verdictLabel, verdictTone } from './intrinsicView'
import { Ccy, ErrorBox, Section, Spinner } from './ui'

const TONE_CLS = { bull: 'text-bull', bear: 'text-bear', warn: 'text-amber' } as const
const KEYS: CashPeriodKey[] = ['ttm', 'ytd', 'quarter', 'fy']
const SHORT: Record<CashPeriodKey, string> = { ttm: 'Last 12 months', ytd: 'As printed', quarter: 'Latest quarter', fy: 'Last full year' }
const mon = (iso: string) => new Date(iso + 'T00:00:00Z').toLocaleDateString('en-GB', { timeZone: 'UTC', month: 'short', year: 'numeric' })
const day = (iso: string | null | undefined) => iso ? new Date(iso + 'T00:00:00Z').toLocaleDateString('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' }) : ''

/** `c` is loaded by the Fundamentals tab (the score card shows its verdict too); `reload` fetches it again. */
export default function CashFlowCard({ symbol, c, err, reload }: { symbol: string; c: CashFlowReading | null; err: string | null; reload: () => Promise<unknown> }) {
  const [reading, setReading] = useState<string | null>(null)
  const [tableOpen, setTableOpen] = useState(false)
  const [pick, setPick] = useState<CashPeriodKey | null>(null)
  const load = reload

  if (err) return <Section title="Cash flows" className="lg:col-span-2"><ErrorBox msg={err} /></Section>
  if (!c) return <Section title="Cash flows" className="lg:col-span-2"><Spinner /></Section>
  const per = c.periods ?? {}
  const key: CashPeriodKey | null = (pick && per[pick] ? pick : null) ?? c.default_period ?? null
  const P = key ? per[key] ?? null : null
  const twelve = key === 'ttm'
  const flows = P?.flows ?? c.flows ?? []
  const readNow = async () => {
    setReading('Reading the statements…')
    try { const r = await api.readCashflows(symbol); setReading(`${r.read} read, ${r.verified} checked${r.more ? ' (more tonight)' : ''}`); await load() }
    catch (e) { setReading(String((e as Error).message)) }
  }
  const years = c.years.filter(y => y.fcf != null || y.net_income != null).map(y => ({ fy: y.fy_end.slice(0, 7), 'Free cash flow': y.fcf, 'Net profit': y.net_income }))
  const rows = [...c.quarters.map(q => ({ ...q, label: `Q to ${q.period_end}` })), ...c.years_cf.map(q => ({ ...q, label: `Year to ${q.period_end}` }))]
    .sort((a, b) => b.period_end.localeCompare(a.period_end) || a.type.localeCompare(b.type))
  const tvDiff = (c.vs_tradingview ?? []).filter(x => x.band !== 'matches')
  const fr = c.freshness

  return (
    <Section className="lg:col-span-2"
      title={<>Cash flows<Ccy c="LKR" />{P && <span className="ml-2 font-normal normal-case text-fg">· {P.label}</span>}</>}
      right={<span className="text-xs text-muted">{c.profile.label}</span>}>
      {!c.available || !P ? (
        <div className="text-sm text-muted">
          <p>No cash flow figures yet. TradingView fills most companies overnight, and each new statement's cash flow page is read when it is posted.</p>
          <button className="btn mt-2" onClick={readNow}>Read the statements now</button>{reading && <span className="ml-2 text-xs">{reading}</span>}
        </div>
      ) : (
        <>
          {/* the period: which one, its exact dates, and how it was worked out */}
          <div className="flex flex-wrap gap-1" role="group" aria-label="Which period">
            {KEYS.filter(k => per[k]).map(k => (
              <button key={k} className="btn !py-0.5 text-xs" aria-pressed={key === k} onClick={() => setPick(k)}
                title={per[k]!.label}>{SHORT[k]}{k === 'ytd' ? ` (${per[k]!.months} months)` : ''}</button>
            ))}
          </div>
          <div className="mt-2 border-l-2 border-accent pl-2 text-sm">
            <div><b>{mon(P.from)} – {mon(P.to)}</b> <span className="text-muted">({P.months} months)</span></div>
            <div className="text-xs text-muted">How: {P.how}.{P.report && <> From {P.report}{P.posted ? `, posted ${day(P.posted)}` : ''}.</>}
              {key === 'ytd' && P.path && <> <a className="text-accent underline" href={`https://cdn.cse.lk/${P.path}`} target="_blank" rel="noreferrer">Open the PDF</a> to compare.</>}</div>
            {P.parts.length > 0 && (
              <div className="mt-1 overflow-x-auto">
                <table className="min-w-[480px] text-xs">
                  <thead><tr className="text-left text-muted"><th className="pr-2 font-normal" /><th className="py-0.5 font-normal">Period</th>
                    <th className="pl-3 text-right font-normal">Operating</th><th className="pl-3 text-right font-normal">Investing</th><th className="pl-3 text-right font-normal">Financing</th></tr></thead>
                  <tbody>
                    {P.parts.map(p => (
                      <tr key={p.what} className="border-t border-line">
                        <td className="pr-2 text-center font-semibold">{p.sign}</td>
                        <td className="py-0.5 pr-2">{p.what} <span className="text-muted">({p.report}{p.restated ? ', as restated' : ''})</span></td>
                        {(['cfo', 'cfi', 'cff'] as const).map(k => <td key={k} className="whitespace-nowrap pl-3 text-right num">{rs(p[k])}</td>)}
                      </tr>))}
                    <tr className="border-t border-fg/40 font-semibold"><td className="pr-2 text-center">=</td><td className="py-0.5">last 12 months</td>
                      {(['cfo', 'cfi', 'cff'] as const).map(k => <td key={k} className="whitespace-nowrap pl-3 text-right num">{rs(P[k])}</td>)}</tr>
                  </tbody>
                </table>
              </div>
            )}
            {P.restated.map(r => <div key={r} className="mt-1 text-xs"><span className="chip mr-1 bg-amber/15 text-[10px] text-amber">restated</span>{r}</div>)}
            {P.mixed_basis && <div className="mt-1 text-xs text-amber">One of the two years to date behind this quarter was restated and the other was not: treat it as approximate.</div>}
          </div>

          {twelve && c.overall && (
            <p className="mt-2 text-sm"><b className={c.overall.tone ? TONE_CLS[c.overall.tone] : ''}>{c.overall.label}</b>: {c.overall.text}.
              {c.stage && <> Stage: <b>{c.stage.label}</b> ({c.stage.text}){c.stage.note ? `; ${c.stage.note}` : ''}.</>}</p>
          )}
          {!twelve && P.stage && <p className="mt-2 text-sm">Sign pattern for this period: <b>{P.stage.label}</b> ({P.stage.text}).</p>}
          <p className="mt-1 text-[11px] text-muted">{c.profile.label}: {c.profile.why}.</p>
          <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
            {flows.map(f => {
              const tone = verdictTone(f.verdict)
              return (
                <div key={f.key} className="border border-line bg-panel px-2.5 py-2">
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="label">{f.label}</span>
                    <span className={`chip text-[10px] ${tone === 'bull' ? 'bg-bull/15 text-bull' : tone === 'bear' ? 'bg-bear/15 text-bear' : tone === 'warn' ? 'bg-amber/15 text-amber' : 'bg-panel-3 text-muted'}`}>{verdictLabel(f.verdict)}</span>
                  </div>
                  <div className={`text-[15px] font-semibold num ${f.value >= 0 ? 'text-fg' : 'text-bear'}`}>{rs(f.value)}</div>
                  <div className="text-xs">{f.text}</div>
                  {f.industry && <div className="mt-0.5 text-[11px] text-muted">{f.industry}</div>}
                  {key === 'quarter' && P.vs_last_year && P.vs_last_year[f.key as 'cfo' | 'cfi' | 'cff' | 'fcf'] != null &&
                    <div className="mt-0.5 text-[11px] text-muted">same quarter a year earlier: {rs(P.vs_last_year[f.key as 'cfo' | 'cfi' | 'cff' | 'fcf'])}</div>}
                </div>
              )
            })}
          </div>
          {key === 'quarter' && <p className="mt-1 text-[11px] text-muted">One quarter swings with when payments land: compare it with the same quarter a year earlier, not with the last one.</p>}

          {c.bank && <BankCashPanel b={c.bank} />}

          {twelve && c.ratios && (
            <div className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-3">
              {c.ratios.cfo_to_profit != null && <div>Operating cash ÷ profit <b className="num">{fmt(c.ratios.cfo_to_profit, 4)}×</b></div>}
              {c.ratios.fcf_yield_pct != null && <div>Free cash flow yield <b className="num">{fmt(c.ratios.fcf_yield_pct, 2)}%</b></div>}
              {c.ratios.capex_to_cfo != null && <div>Capex ÷ operating cash <b className="num">{fmt(c.ratios.capex_to_cfo, 4)}×</b></div>}
              {c.ratios.dividend_cover_fcf != null && <div>Dividends covered by FCF <b className="num">{c.ratios.dividend_cover_fcf > 0 ? `${fmt(c.ratios.dividend_cover_fcf, 2)}×` : 'not covered'}</b>{c.ratios.dividend_cover_fcf <= 0 && <span className="text-[11px] text-muted"> (free cash flow negative)</span>}</div>}
              {c.ratios.fcf_5y != null && <div>Free cash flow, 5 years <b className="num">{rs(c.ratios.fcf_5y)}</b></div>}
              {c.ratios.fcf_to_profit_5y != null && <div>5-year FCF ÷ profit <b className="num">{fmt(c.ratios.fcf_to_profit_5y, 4)}×</b></div>}
            </div>
          )}
          {twelve && c.vs_industry && c.vs_industry.words.length > 0 && (
            <p className="mt-2 text-sm"><b>Against its {c.vs_industry.by}</b> ({c.vs_industry.group}, {c.vs_industry.peers} companies): {c.vs_industry.words.join('; ')}.</p>
          )}
          {twelve && c.flags.length > 0 && <ul className="mt-2 space-y-1 text-sm text-bear">{c.flags.map(x => <li key={x}>! {x}</li>)}</ul>}
          {!twelve && <p className="mt-2 text-[11px] text-muted">The ratios, industry comparison and warnings use the last 12 months: switch back to see them.</p>}

          <CashFlowTrend c={c} />

          {tvDiff.length > 0 && (
            <div className="mt-3 overflow-x-auto">
              <p className="text-xs text-muted">Where TradingView's figure differs from the printed statement (the statement's is used; differences usually mean a restatement or a line moved between operating and investing)</p>
              <table className="mt-1 w-full min-w-[520px] text-xs">
                <thead><tr className="text-left text-muted"><th className="py-1 font-normal">Period</th><th className="font-normal">Flow</th><th className="pl-3 text-right font-normal">Statement</th>
                  <th className="pl-3 text-right font-normal">TradingView</th><th className="pl-3 text-right font-normal">Apart</th></tr></thead>
                <tbody>{tvDiff.map(x => (
                  <tr key={x.period + x.key} className="border-t border-line">
                    <td className="py-1 pr-2">{x.period}</td><td>{x.label}</td>
                    <td className="whitespace-nowrap pl-3 text-right num">{rs(x.statement)}</td><td className="whitespace-nowrap pl-3 text-right num">{rs(x.tradingview)}</td>
                    <td className={`pl-3 text-right num ${x.band === 'differs a lot' ? 'text-amber' : ''}`}>{x.diff_pct != null ? `${x.diff_pct.toFixed(1)}%` : '–'}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          )}

          {years.length >= 2 && (
            <div className="mt-3">
              <p className="text-xs text-muted">Free cash flow and net profit by financial year (TradingView's longer history)</p>
              <div className="mt-1 h-52" role="img" aria-label="Free cash flow and net profit by financial year">
                <ResponsiveContainer>
                  <BarChart data={years} margin={{ left: 0, right: 8, top: 4, bottom: 0 }}>
                    <CartesianGrid stroke="var(--line)" vertical={false} />
                    <XAxis dataKey="fy" tick={{ fontSize: 10, fill: 'var(--muted)' }} />
                    <YAxis tickFormatter={(x: number) => fmtBig(x)} tick={{ fontSize: 10, fill: 'var(--muted)' }} width={52} />
                    <Tooltip formatter={(x) => rs(Number(x))} contentStyle={{ background: 'var(--panel)', border: '1px solid var(--line)', fontSize: 12 }} />
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                    <Bar dataKey="Free cash flow" fill="var(--accent)" />
                    <Bar dataKey="Net profit" fill="var(--muted)" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}
          <button className="mt-2 text-xs text-accent underline" onClick={() => setTableOpen(x => !x)} aria-expanded={tableOpen}>
            {tableOpen ? 'Hide' : 'Show'} the periods ({rows.length}) and where each figure came from
          </button>
          {tableOpen && (
            <div className="mt-2 overflow-x-auto">
              <table className="w-full min-w-[760px] text-xs">
                <thead><tr className="text-left text-muted"><th className="py-1 font-normal">Period</th><th className="pl-3 text-right font-normal">Operating</th><th className="pl-3 text-right font-normal">Investing</th><th className="pl-3 text-right font-normal">Financing</th><th className="pl-3 text-right font-normal">Capex</th><th className="whitespace-nowrap pl-3 text-right font-normal">Free cash flow</th><th className="pl-3 font-normal">Source</th></tr></thead>
                <tbody>
                  {rows.map(r => (
                    <tr key={r.label + r.type} className="border-t border-line align-top">
                      <td className="whitespace-nowrap py-1 pr-2">{r.label}</td>
                      {(['cfo', 'cfi', 'cff', 'capex', 'fcf'] as const).map(k => <td key={k} className={`whitespace-nowrap pl-3 text-right num ${r[k] != null && r[k]! < 0 ? 'text-bear' : ''}`}>{rs(r[k])}</td>)}
                      <td className="pl-3"><span className={r.status === 'mismatch' ? 'text-amber' : r.status === 'verified' ? 'text-bull' : 'text-muted'}>{sourceText(r.source, r.status)}</span>
                        {r.check && <div className="text-[10px] text-muted">{r.check}</div>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-muted">
            {fr?.report && <span>Latest figures: {fr.report}{fr.posted ? `, posted ${day(fr.posted)}` : ''}.</span>}
            {fr?.next && <span>Next results {fr.next.overdue ? 'overdue (deadline was ' + day(fr.next.deadline) + ')' : `expected around ${day(fr.next.expected)}`}; read within minutes of being posted.</span>}
            <span>{c.sources_note}</span>
            {(c.statements_unread ?? 0) > 0 && <button className="btn" onClick={readNow} title={`${c.statements_unread} of its statements have not had their cash flow page read; the nightly run works through them`}>Read its latest statements now</button>}
            {reading && <span>{reading}</span>}
          </div>
          <details className="mt-1 text-[11px] text-muted">
            <summary className="cursor-pointer text-accent">Which period should I look at?</summary>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              <li><b>Last 12 months</b>: for judging the business now. It smooths out seasons and one-off quarters.</li>
              <li><b>Same quarter, a year apart</b> (in the trend): for spotting a change without the seasonal swing.</li>
              <li><b>Full years</b>: for the long view, and the audited figures.</li>
              <li><b>As printed</b>: the statement's own year-to-date figures, for checking against the PDF. Its length changes each quarter (3, 6, 9, 12 months), so don't compare it across quarters.</li>
              <li><b>Banks and finance companies</b>: the three flows mostly move with lending and deposits; read loans against deposits instead.</li>
            </ul>
          </details>
          <p className="mt-1 text-[11px] text-muted">{c.note}</p>
        </>
      )}
    </Section>
  )
}
