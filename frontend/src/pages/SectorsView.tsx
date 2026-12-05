// SECTORS (home tab): every listed stock of one S&P/CSE-style sector in a single list (Banks, Insurance, Capital Goods ...),
// without making a watchlist per sector. The sector is in the address (/?view=sectors&sector=BNK) and remembered.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api, fmt, fmtBig, type ListsInfo, type SectorStock, type SectorSummary, type SectorViewData } from '../api'
import { useSession } from '../auth/session'
import ExportCsv from '../components/ExportCsv'
import FundCells from '../components/FundCells'
import { AgreeBadge, ErrorBox, Spinner, VerdictBadge } from '../components/ui'
import type { CsvColumn } from '../export/csv'
import { SECTOR_KEY, chipText, pickSector, summaryLine } from '../sectors/sectorView'
import { useHScroll } from '../useHScroll'

type Key = 'ticker' | 'name' | 'industry' | 'last' | 'chg' | 'turnover' | 'mcap' | 'pe' | 'fpe' | 'eyoy' | 'grade' | 'mos' | 'cls' | 'lvl' | 'smc'
const label = (symbol: string) => { const [t, c] = symbol.split('.'); return c && c !== 'N0000' ? t + '.' + c[0] : t }
const remembered = () => { try { return localStorage.getItem(SECTOR_KEY) } catch { return null } }
const CSV: CsvColumn<SectorStock>[] = [
  { header: 'Ticker', get: r => r.symbol.split('.')[0] }, { header: 'Name', get: r => r.name }, { header: 'Sector', get: r => r.cse_sector },
  { header: 'Industry (TradingView)', get: r => r.industry }, { header: 'Price', get: r => r.price }, { header: 'Change today %', get: r => r.change_pct },
  { header: 'Turnover (LKR)', get: r => r.turnover }, { header: 'Market cap (LKR)', get: r => r.market_cap }, { header: 'P/E (TTM)', get: r => r.earn?.pe },
  { header: 'Forward P/E', get: r => r.earn?.fwd_pe }, { header: 'Results grade', get: r => r.earn?.grade }, { header: 'IV margin of safety %', get: r => r.iv_mos },
  { header: 'Classic', get: r => r.watch?.verdict }, { header: 'Levels', get: r => r.watch?.verdict_analyst }, { header: 'SMC', get: r => r.watch?.verdict_smc },
  { header: 'Held', get: r => r.held }, { header: 'On a list', get: r => r.lists.length > 0 },
]
const VRANK: Record<string, number> = { BUY: 5, HOLD: 4, WATCH: 3, TRIM: 2, AVOID: 1, SELL: 0 }

export default function SectorsView({ onChanged }: { onChanged: () => void }) {
  const nav = useNavigate()
  const admin = useSession().profile?.admin ?? true
  const chipStrip = useHScroll<HTMLDivElement>()
  const [sp, setSp] = useSearchParams()
  const [all, setAll] = useState<SectorSummary[] | null>(null)
  const [data, setData] = useState<SectorViewData | null>(null)
  const [info, setInfo] = useState<ListsInfo | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const [sort, setSort] = useState<{ key: Key; dir: 1 | -1 }>({ key: 'mcap', dir: -1 })

  const loadAll = useCallback(() => api.sectors().then(d => { setAll(d.sectors); setErr(null) }).catch(e => setErr(String(e.message ?? e))), [])
  useEffect(() => { loadAll(); api.lists().then(setInfo).catch(() => {}) }, [loadAll])
  const code = all ? pickSector(sp.get('sector'), remembered(), all) : null
  const load = useCallback(() => { if (code) api.sector(code).then(d => { setData(d); setErr(null) }).catch(e => setErr(String(e.message ?? e))) }, [code])
  useEffect(() => { setData(null); load() }, [load])
  useEffect(() => {                                        // prices move: both refresh each minute (the server caches the CSE summary)
    const t = window.setInterval(() => { loadAll(); load() }, 60000)
    return () => window.clearInterval(t)
  }, [loadAll, load])

  const choose = (c: string) => {
    try { localStorage.setItem(SECTOR_KEY, c) } catch { /* storage blocked */ }
    setSp({ view: 'sectors', sector: c }, { replace: true })
    setQ('')
  }

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const last = sort.dir === 1 ? 1e12 : -1e12                    // missing figures always sort last
    const v = (r: SectorStock): number | string => {
      switch (sort.key) {
        case 'ticker': return label(r.symbol)
        case 'name': return r.name.toLowerCase()
        case 'industry': return (r.industry ?? '~').toLowerCase()
        case 'last': return r.price ?? last
        case 'chg': return r.change_pct ?? last
        case 'turnover': return r.turnover ?? last
        case 'pe': return r.earn?.pe ?? last
        case 'fpe': return r.earn?.fwd_pe ?? last
        case 'eyoy': return r.earn?.yoy_q ?? last
        case 'grade': return r.earn?.rank ?? last
        case 'mos': return r.iv_mos ?? last
        case 'cls': return r.watch?.verdict ? VRANK[r.watch.verdict] ?? -1 : last
        case 'lvl': return r.watch?.verdict_analyst ? VRANK[r.watch.verdict_analyst] ?? -1 : last
        case 'smc': return r.watch?.verdict_smc ? VRANK[r.watch.verdict_smc] ?? -1 : last
        default: return r.market_cap ?? last
      }
    }
    return (data?.rows ?? [])
      .filter(r => !needle || label(r.symbol).toLowerCase().includes(needle) || r.name.toLowerCase().includes(needle))
      .sort((a, b) => { const x = v(a), y = v(b); return (x < y ? -1 : x > y ? 1 : 0) * sort.dir })
  }, [data, q, sort])

  const lists = info?.lists ?? []
  const listName = useMemo(() => new Map(lists.map(l => [l.id, l.name])), [lists])
  const add = async (r: SectorStock, listId: number) => {
    setBusy(r.symbol); setErr(null); setNote(`Adding ${label(r.symbol)}: fetching its history and analysing it (this takes a few seconds)…`)
    try {
      await api.addStock(r.symbol, listId)
      setNote(`Added ${label(r.symbol)} to "${listName.get(listId)}".`)
      load(); onChanged(); api.lists().then(setInfo).catch(() => {})
    } catch (e) { setErr(String((e as Error).message)); setNote(null) } finally { setBusy(null) }
  }
  const move = async (r: SectorStock, to: string) => {
    try { await api.assignSector(r.symbol, to === 'auto' ? null : to); setNote(`${label(r.symbol)} moved.`); loadAll(); load() }
    catch (e) { setErr(String((e as Error).message)) }
  }

  const th = (key: Key, text: string, cls = '', title?: string) => (
    <th className={cls} title={title} aria-sort={sort.key === key ? (sort.dir === 1 ? 'ascending' : 'descending') : 'none'}>
      <button className="uppercase hover:text-yellow" onClick={() => setSort(s => ({ key, dir: s.key === key ? (s.dir === 1 ? -1 : 1) : (key === 'ticker' || key === 'name' || key === 'industry' ? 1 : -1) }))}>
        {text}{sort.key === key ? (sort.dir === 1 ? ' ▲' : ' ▼') : ''}
      </button>
    </th>
  )
  const s = data?.sector
  const idx = s?.index

  return (
    <section className="card">
      <div className="panel-title flex-wrap">
        <h1 className="flex-1">SECTORS · every listed stock by S&amp;P/CSE sector</h1>
        <input className="input !py-0.5 w-48" placeholder="Search in this sector" value={q} onChange={e => setQ(e.target.value)} aria-label="Search in this sector" />
      </div>
      {!all ? (err ? <div className="p-2"><ErrorBox msg={err} /></div> : <Spinner />) : (
        <div ref={chipStrip} className="scroll-thin flex gap-1 overflow-x-auto border-b border-line px-2 py-1.5" role="tablist" aria-label="Sectors">
          {all.map(x => {
            const c = chipText(x)
            return (
              <button key={x.code} role="tab" aria-selected={code === x.code} onClick={() => choose(x.code)} title={`${x.name}: ${x.count} stocks`}
                className={`shrink-0 border px-2 py-0.5 text-left text-[11px] leading-tight ${code === x.code ? 'border-amber bg-amber/10 text-fg' : 'border-line text-muted hover:text-fg'}`}>
                <span className="font-semibold">{c.code}</span> <span className="hidden sm:inline">{c.name}</span> <span className="text-muted">· {c.count}</span>
                <span className={`ml-1 num ${c.tone === 'bull' ? 'text-bull' : c.tone === 'bear' ? 'text-bear' : 'text-muted'}`}>{c.move}</span>
              </button>
            )
          })}
        </div>
      )}
      {s && (
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 border-b border-line px-2 py-1.5 text-[12px]">
          <span><b className="text-amber">{s.code}</b> {s.name} · <span className="num">{s.count}</span> stocks{s.tracked ? <span className="text-muted"> ({s.tracked} you track)</span> : ''}</span>
          {idx?.value != null && <span>Index <b className="num">{fmt(idx.value)}</b> <b className={`num ${(idx.change_pct ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>{idx.change_pct == null ? '' : `${idx.change_pct >= 0 ? '+' : ''}${idx.change_pct.toFixed(2)}%`}</b>
            <span className="text-muted"> {idx.live ? 'live' : idx.date ?? ''}</span></span>}
          <span className="text-muted">{summaryLine(s).replace(`${s.name}: `, '')}</span>
          <span>Turnover <b className="num">{fmtBig(s.turnover)}</b></span>
          {s.median_pe != null && <span>Median P/E <b className="num">{fmt(s.median_pe, 2)}</b></span>}
          {s.median_iv_mos != null && <span title="Median margin of safety against the intrinsic value (Fundamentals tab); display only, untested as a signal">Median IV margin <b className={`num ${s.median_iv_mos >= 0 ? 'text-bull' : 'text-bear'}`}>{s.median_iv_mos >= 0 ? '+' : ''}{fmt(s.median_iv_mos, 1)}%</b></span>}
          <span className="ml-auto flex items-center gap-2 text-[11px] text-muted">{rows.length} shown<ExportCsv name={`sector-${s.code}`} columns={CSV} rows={rows} /></span>
        </div>
      )}
      {err && all && <div className="p-2"><ErrorBox msg={err} /></div>}
      {note && !err && <p className="px-2 pt-2 text-[12px] text-amber" role="status">{note}</p>}
      {all && !data ? (err ? null : <Spinner />) : data && (
        <div className="scroll-thin overflow-x-auto">
          <table className="bb-table">
            <thead>
              <tr>
                {th('ticker', 'Ticker')}
                {th('name', 'Name', 'hidden md:table-cell')}
                {th('industry', 'Industry', 'hidden xl:table-cell', 'TradingView industry')}
                {th('last', 'Last', 'text-right')}
                {th('chg', 'Chg%', 'text-right')}
                {th('turnover', 'Turnover', 'hidden text-right md:table-cell')}
                {th('mcap', 'Mkt cap', 'hidden text-right lg:table-cell')}
                {th('pe', 'P/E', 'hidden text-right lg:table-cell')}{th('fpe', 'Fwd P/E', 'hidden text-right xl:table-cell')}{th('eyoy', 'EPS YoY', 'hidden text-right xl:table-cell')}{th('grade', 'Results', 'hidden text-right lg:table-cell')}
                {th('mos', 'IV margin', 'hidden text-right lg:table-cell', 'Margin of safety against the intrinsic value (display only, untested)')}
                {th('cls', 'Cls', '', 'Classic engine (stocks you track)')}{th('lvl', 'Lvl', 'hidden sm:table-cell', 'Levels engine')}{th('smc', 'SMC', 'hidden sm:table-cell', 'SMC engine')}
                <th className="hidden sm:table-cell" title="Do the engines agree?">Agr</th>
                <th>Lists</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(r => {
                const free = lists.filter(l => !r.lists.includes(l.id))
                const open = r.tracked || r.held || r.lists.length > 0
                const w = r.watch
                return (
                  <tr key={r.symbol} className="row-link" onClick={() => nav(open ? `/stock/${r.symbol}` : `/quote/${r.symbol}`)}
                      title={open ? undefined : 'Open the quote card (add it to a list to analyse it)'}>
                    <td className="font-semibold text-amber">{label(r.symbol)}</td>
                    <td className="hidden max-w-[240px] truncate text-muted md:table-cell" title={r.name}>{r.name}</td>
                    <td className="hidden max-w-[160px] truncate text-muted xl:table-cell" title={r.sector ? `TradingView: ${r.sector} · ${r.industry ?? ''}` : undefined}>{r.industry ?? '–'}</td>
                    <td className="text-right font-semibold num">{fmt(r.price)}</td>
                    <td className={`text-right num ${r.change_pct == null ? 'text-muted' : r.change_pct > 0 ? 'text-bull' : r.change_pct < 0 ? 'text-bear' : 'text-muted'}`}>
                      {r.change_pct == null ? '–' : `${r.change_pct >= 0 ? '+' : ''}${r.change_pct.toFixed(2)}`}</td>
                    <td className="hidden text-right num md:table-cell">{fmtBig(r.turnover)}</td>
                    <td className="hidden text-right text-muted num lg:table-cell">{fmtBig(r.market_cap)}</td>
                    <FundCells e={r.earn} cls="hidden text-right num lg:table-cell" />
                    <td className={`hidden text-right num lg:table-cell ${r.iv_mos == null ? 'text-muted' : r.iv_mos >= 0 ? 'text-bull' : 'text-bear'}`}
                        title={r.iv?.base != null ? `Intrinsic value ${r.iv.base.toFixed(4)} (grade ${r.iv.grade ?? '–'})` : 'No intrinsic value yet'}>
                      {r.iv_mos == null ? '–' : `${r.iv_mos >= 0 ? '+' : ''}${r.iv_mos.toFixed(1)}%`}</td>
                    {w ? (<>
                      <td><VerdictBadge v={w.verdict} /></td>
                      <td className="hidden sm:table-cell"><VerdictBadge v={w.verdict_analyst} /></td>
                      <td className="hidden sm:table-cell"><VerdictBadge v={w.verdict_smc} /></td>
                      <td className="hidden sm:table-cell"><AgreeBadge a={w.agreement} compact /></td>
                    </>) : (<>
                      <td className="text-muted" title="Engines run on the stocks you track: add it to a list">–</td>
                      <td className="hidden text-muted sm:table-cell">–</td><td className="hidden text-muted sm:table-cell">–</td><td className="hidden text-muted sm:table-cell">–</td>
                    </>)}
                    <td onClick={e => e.stopPropagation()}>
                      <span className="inline-flex flex-wrap items-center gap-1">
                        {r.held && <span className="chip bg-blue text-black">HELD</span>}
                        {r.lists.map(id => <span key={id} className="chip border border-amber/60 text-amber">{listName.get(id) ?? id}</span>)}
                        {busy === r.symbol ? <span className="text-[11px] text-muted">adding…</span> : free.length > 0 && (
                          <select className="input !py-0 text-[11px]" value="" disabled={busy !== null} aria-label={`Add ${label(r.symbol)} to a list`}
                                  onChange={e => { if (e.target.value) add(r, Number(e.target.value)) }}>
                            <option value="">+ Add to…</option>
                            {free.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}
                          </select>
                        )}
                        {admin && data.sectors.length > 0 && (
                          <select className="input hidden !py-0 text-[11px] text-muted lg:inline-block" value="" aria-label={`Move ${label(r.symbol)} to another sector`}
                                  title="Wrong sector? Move it (administrator)" onChange={e => { if (e.target.value) move(r, e.target.value) }}>
                            <option value="">Move…</option>
                            {data.sectors.filter(x => x.code !== r.cse_sector).map(x => <option key={x.code} value={x.code}>{x.code} {x.name}</option>)}
                            <option value="auto">Back to automatic</option>
                          </select>
                        )}
                      </span>
                    </td>
                  </tr>
                )
              })}
              {rows.length === 0 && <tr><td colSpan={17} className="p-6 text-center text-muted">No stocks match.</td></tr>}
            </tbody>
          </table>
        </div>
      )}
      <div className="border-t border-line px-2 py-1 text-[11px] text-muted">
        Groups follow the S&amp;P/CSE sector indices. The CSE does not publish each company's sector, so it is taken from TradingView's industry,
        with a fix list for conglomerates TradingView files under one business (JKH, Hayleys, Aitken Spence … are Capital Goods). The engine columns
        fill in for the stocks you track; "+ Add to…" puts a stock on one of your lists. Display only.
      </div>
    </section>
  )
}
