// RES: every quarterly statement posted lately, the whole market, with the EPS card's figures and signal, the price move since,
// and the companies whose results are due soon. Information only: the engines' verdicts never use it.
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, ticker, type ResultDue, type StatementRow } from '../api'
import { SignalChips } from '../components/EarningsCard'
import ExportCsv from '../components/ExportCsv'
import { growthCell } from '../components/FundCells'
import { Ccy, ErrorBox, Spinner } from '../components/ui'
import type { CsvColumn } from '../export/csv'

type Key = 'time' | 'ticker' | 'eps' | 'yoy' | 'qoq' | 'pe' | 'fpe' | 'since' | 'rank'
const GRADES = ['STRONG BEAT', 'TURNAROUND', 'BEAT', 'IN LINE', 'MISS', 'LOSS']
const f4 = (v: number | null | undefined) => v == null ? '–' : v.toLocaleString(undefined, { minimumFractionDigits: 4, maximumFractionDigits: 4 })
const pct = (v: number | null | undefined) => v == null ? '–' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(1)}%`
const tone = (v: number | null | undefined) => v == null ? '' : v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : ''

const CSV: CsvColumn<StatementRow>[] = [
  { header: 'Posted', get: r => r.released_at }, { header: 'Ticker', get: r => ticker(r.symbol) }, { header: 'Name', get: r => r.name }, { header: 'Sector', get: r => r.sector },
  { header: 'Quarter', get: r => r.label }, { header: 'EPS (LKR)', get: r => r.eps }, { header: 'EPS vs year ago %', get: r => (r.yoy_q == null ? null : r.yoy_q * 100) },
  { header: 'EPS vs last quarter %', get: r => (r.qoq == null ? null : r.qoq * 100) }, { header: 'TTM EPS (LKR)', get: r => r.ttm }, { header: 'Forward TTM EPS (LKR)', get: r => r.fwd_ttm },
  { header: 'P/E', get: r => r.pe }, { header: 'Forward P/E', get: r => r.fwd_pe }, { header: 'Grade', get: r => r.grade }, { header: 'Valuation', get: r => r.valuation },
  { header: 'Reaction', get: r => r.reaction }, { header: 'Price since %', get: r => (r.change_since == null ? null : r.change_since * 100) },
  { header: 'Figure', get: r => r.status ?? r.note }, { header: 'Statement', get: r => r.url },
]

export default function Results() {
  const nav = useNavigate()
  const [days, setDays] = useState(14)
  const [data, setData] = useState<{ currency?: string; rows: StatementRow[]; due: ResultDue[] } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [mineOnly, setMineOnly] = useState(false)
  const [grade, setGrade] = useState<string>('any')
  const [notPriced, setNotPriced] = useState(false)
  const [q, setQ] = useState('')
  const [sort, setSort] = useState<{ key: Key; dir: 1 | -1 }>({ key: 'time', dir: -1 })
  useEffect(() => {
    let live = true
    setData(null); setErr(null)
    api.results(days).then(d => { if (live) setData(d) }).catch(e => { if (live) setErr(String(e.message ?? e)) })
    return () => { live = false }
  }, [days])

  const rows = useMemo(() => {
    if (!data) return []
    const s = q.trim().toUpperCase()
    const out = data.rows.filter(r => (!mineOnly || r.mine) && (grade === 'any' || (grade === 'unchecked' ? !r.grade : r.grade === grade))
      && (!notPriced || r.reaction === 'NOT YET PRICED' || r.waiting) && (!s || r.symbol.includes(s) || (r.name ?? '').toUpperCase().includes(s)))
    const v = (r: StatementRow): number | string => {
      const miss = sort.dir === 1 ? 1e12 : -1e12
      switch (sort.key) {
        case 'ticker': return r.symbol
        case 'eps': return r.eps ?? miss
        case 'yoy': return r.yoy_q ?? miss
        case 'qoq': return r.qoq ?? miss
        case 'pe': return r.pe ?? miss
        case 'fpe': return r.fwd_pe ?? miss
        case 'since': return r.change_since ?? miss
        case 'rank': return r.rank ?? miss
        default: return r.released_at ?? ''
      }
    }
    return [...out].sort((a, b) => { const x = v(a), y = v(b); return (x < y ? -1 : x > y ? 1 : 0) * sort.dir })
  }, [data, mineOnly, grade, notPriced, q, sort])

  const th = (k: Key, label: string, cls = '') => (
    <th className={`${cls} cursor-pointer select-none`} aria-sort={sort.key === k ? (sort.dir === 1 ? 'ascending' : 'descending') : 'none'}
        onClick={() => setSort(s => ({ key: k, dir: s.key === k ? (s.dir === 1 ? -1 : 1) : (k === 'ticker' ? 1 : -1) }))}>
      {label}{sort.key === k ? (sort.dir === 1 ? ' ▲' : ' ▼') : ''}</th>
  )
  const counts = useMemo(() => {
    const c: Record<string, number> = {}
    for (const r of data?.rows ?? []) c[r.grade ?? 'unchecked'] = (c[r.grade ?? 'unchecked'] ?? 0) + 1
    return c
  }, [data])

  return (
    <div className="mx-auto max-w-[1700px] space-y-3 px-3 py-2">
      <header className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h1 className="text-[15px] font-semibold tracking-wide text-amber">RESULTS</h1>
        <span className="text-[12px] text-muted">Every quarterly statement posted on cse.lk, read the moment it goes up (checked every 5 minutes, 06:00–23:00).</span>
      </header>

      <div className="flex flex-wrap items-center gap-2 text-[12px]">
        <span className="flex" role="radiogroup" aria-label="Posted within">
          {[3, 7, 14, 30, 60].map(d => <button key={d} role="radio" aria-checked={days === d} className="btn !px-2 !py-0.5" onClick={() => setDays(d)}>{d}d</button>)}
        </span>
        <select className="input !py-0.5 text-[12px]" value={grade} onChange={e => setGrade(e.target.value)} aria-label="Grade">
          <option value="any">Any grade</option>
          {GRADES.map(g => <option key={g} value={g}>{g}{counts[g] ? ` (${counts[g]})` : ''}</option>)}
          <option value="unchecked">Not graded{counts.unchecked ? ` (${counts.unchecked})` : ''}</option>
        </select>
        <label className="flex items-center gap-1"><input type="checkbox" checked={mineOnly} onChange={e => setMineOnly(e.target.checked)} /> my lists and portfolio</label>
        <label className="flex items-center gap-1"><input type="checkbox" checked={notPriced} onChange={e => setNotPriced(e.target.checked)} /> not yet priced</label>
        <input className="input !py-0.5 text-[12px]" placeholder="Find a company" value={q} onChange={e => setQ(e.target.value)} aria-label="Find a company" />
        {data && <ExportCsv name={`results-${days}d`} columns={CSV} rows={rows} className="ml-auto" />}
      </div>

      {err && <ErrorBox msg={err} />}
      {!data && !err && <Spinner label="Reading the statements…" />}
      {data && (
        <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_320px] [&>*]:min-w-0">
          <section className="card" aria-label="Statements">
            <div className="panel-title"><h2 className="flex-1">Statements <span className="font-normal normal-case text-muted">{rows.length} of {data.rows.length}</span><Ccy c={data.currency ?? 'LKR'} what="EPS" /></h2></div>
            <div className="scroll-thin overflow-x-auto">
              <table className="bb-table num w-full text-[12px]">
                <thead><tr>
                  {th('time', 'Posted')}{th('ticker', 'Company')}<th className="hidden md:table-cell">Quarter</th>{th('eps', 'EPS', 'text-right')}
                  {th('yoy', 'YoY', 'text-right')}{th('qoq', 'QoQ', 'hidden text-right sm:table-cell')}{th('pe', 'P/E', 'hidden text-right md:table-cell')}
                  {th('fpe', 'Fwd P/E', 'hidden text-right lg:table-cell')}{th('rank', 'Signal')}{th('since', 'Since', 'text-right')}<th className="hidden sm:table-cell" />
                </tr></thead>
                <tbody>
                  {rows.map(r => (
                    <tr key={r.symbol + r.period} className="row-link" onClick={() => nav(`/stock/${r.symbol}?tab=des`)}>
                      <td className="whitespace-nowrap text-muted">{r.released_at?.slice(5)}</td>
                      <td><b className="text-amber">{ticker(r.symbol)}</b>{r.mine && <span className="ml-1 text-[10px] text-yellow" title="On your lists or in your portfolio">●</span>}
                        <span className="block max-w-[200px] truncate text-[10px] text-muted" title={r.name ?? undefined}>{r.name}</span></td>
                      <td className="hidden md:table-cell">{r.label}</td>
                      <td className="text-right">{r.eps == null ? <span className="text-[11px] text-warn">{r.note ?? 'check'}</span> : <b className="text-fg">{f4(r.eps)}</b>}
                        {r.status === 'unverified' && <span className="block text-[10px] text-warn">unconfirmed</span>}</td>
                      <td className={`text-right ${tone(r.yoy_q)}`}>{growthCell(r.yoy_q)}</td>
                      <td className={`hidden text-right sm:table-cell ${tone(r.qoq)}`}>{growthCell(r.qoq)}</td>
                      <td className="hidden text-right md:table-cell">{r.pe == null ? '–' : r.pe.toFixed(4)}</td>
                      <td className="hidden text-right lg:table-cell">{r.fwd_pe == null ? '–' : r.fwd_pe.toFixed(4)}</td>
                      <td><SignalChips grade={r.grade} valuation={r.valuation} reaction={r.reaction} small /></td>
                      <td className={`text-right ${tone(r.change_since)}`} title={r.volume_ratio ? `volume ${r.volume_ratio.toFixed(1)}× its 20-day average` : undefined}>
                        {r.waiting ? <span className="text-[10px] text-muted">next session</span> : pct(r.change_since)}</td>
                      <td className="hidden sm:table-cell" onClick={e => e.stopPropagation()}><a className="text-[11px] text-amber" href={r.url} target="_blank" rel="noreferrer">pdf</a></td>
                    </tr>
                  ))}
                  {rows.length === 0 && <tr><td colSpan={11} className="p-4 text-muted">No statements match.</td></tr>}
                </tbody>
              </table>
            </div>
            <p className="px-2 py-1.5 text-[11px] text-muted">EPS read from the statement and checked against the company's history (TradingView confirms it within 1–3 days);
              "unconfirmed" figures are never graded. Signal = results grade · valuation vs the sector · price reaction since the statement. Not advice.</p>
          </section>

          <section className="card" aria-label="Results due soon">
            <div className="panel-title"><h2 className="flex-1">Due soon <span className="font-normal normal-case text-muted">{data.due.length}</span></h2></div>
            <div className="max-h-[70vh] overflow-y-auto scroll-thin">
              <table className="bb-table num w-full text-[12px]">
                <thead><tr><th>Company</th><th>Quarter</th><th className="text-right">Expected</th></tr></thead>
                <tbody>
                  {[...data.due].sort((a, b) => Number(b.mine) - Number(a.mine) || a.expected.localeCompare(b.expected)).map(d => (
                    <tr key={d.symbol + d.period}>
                      <td><Link className="text-amber" to={`/stock/${d.symbol}?tab=des`}>{ticker(d.symbol)}</Link>{d.mine && <span className="ml-1 text-[10px] text-yellow">●</span>}</td>
                      <td>{d.label}</td>
                      <td className="text-right" title={`${d.basis}; CSE deadline ${d.deadline}`}>{d.expected.slice(5)}{d.overdue ? <span className="ml-1 text-bear">late</span> : d.days < 0 ? <span className="ml-1 text-muted">any day</span> : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="px-2 py-1.5 text-[11px] text-muted">Expected = the same quarter's posting date last year plus a year, capped at the CSE deadline (45 days after the quarter, 60 for the year's last). ● = on your lists.</p>
          </section>
        </div>
      )}
      {data && <p className="text-[11px] text-muted">Click a row for the full earnings card on the stock's Fundamentals tab.</p>}
    </div>
  )
}
