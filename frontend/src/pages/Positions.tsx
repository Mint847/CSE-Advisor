import { Fragment, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmt, ticker, type Portfolio, type PositionRow } from '../api'
import type { CsvColumn } from '../export/csv'
import ExportCsv from '../components/ExportCsv'
import NotesPanel from '../components/NotesPanel'
import { CloseDialog, EditDialog, useCosts } from '../components/PositionDialogs'
import PortfolioQuant from '../components/PortfolioQuant'
import IncomeSection from '../components/IncomeSection'
import StockPicker from '../components/StockPicker'
import { ErrorBox, Section, Spinner, Stat, VerdictBadge } from '../components/ui'
import { entryPrice, parseHoldings, unknownDateNote } from '../portfolio/holdings'

const lkr = (v: number | null | undefined) => v == null ? '–' : `${v < 0 ? '−' : ''}${Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: 0 })}`

const today = () => new Date().toISOString().slice(0, 10)

/** "Delete all…": the open positions, the closed ones, or everything (to enter the portfolio again). Typing DELETE confirms. */
function ClearDialog({ open, closed, onClose, onDone }: { open: number; closed: number; onClose: () => void; onDone: (n: number) => void }) {
  const [scope, setScope] = useState<'open' | 'closed' | 'all'>('all')
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const n = scope === 'open' ? open : scope === 'closed' ? closed : open + closed
  useEffect(() => { const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }; document.addEventListener('keydown', esc); return () => document.removeEventListener('keydown', esc) }, [onClose])
  const go = async () => {
    setBusy(true); setErr(null)
    try { onDone((await api.deleteAllPositions(scope)).deleted) } catch (e) { setErr(String((e as Error).message)); setBusy(false) }
  }
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 p-3 sm:pt-16" role="dialog" aria-modal="true" aria-label="Delete positions"
         onPointerDown={e => { if (e.target === e.currentTarget) onClose() }}>
      <div className="w-full max-w-[440px] border border-bear/60 bg-panel">
        <div className="flex items-center gap-2 bg-panel-2 px-3 py-1.5"><b className="text-[12px] uppercase tracking-wide text-bear">Delete positions</b>
          <button type="button" className="ml-auto text-muted hover:text-fg" onClick={onClose} aria-label="Cancel">✕</button></div>
        <div className="space-y-2 p-3 text-[12px]">
          {([['open', `Open positions (${open})`], ['closed', `Closed positions (${closed})`], ['all', `Everything (${open + closed})`]] as const).map(([k, l]) => (
            <label key={k} className="flex items-center gap-2"><input type="radio" name="scope" checked={scope === k} onChange={() => setScope(k)} />{l}</label>))}
          <p className="text-muted">They are removed as if never recorded: profit, income and the performance line are worked out again without them.
            Your notes stay, on the stock. To record a sale, use SELL instead.</p>
          <label className="block">Type <b className="text-fg">DELETE</b> to confirm
            <input className="input mt-1 w-full uppercase" value={typed} onChange={e => setTyped(e.target.value)} aria-label="Type DELETE to confirm" autoFocus /></label>
          {err && <p className="text-bear">{err}</p>}
          <div className="flex gap-2">
            <button className="btn !border-bear !text-bear" disabled={busy || n === 0 || typed.trim().toUpperCase() !== 'DELETE'} onClick={go}>{busy ? 'Deleting…' : `Delete ${n} position${n === 1 ? '' : 's'}`}</button>
            <button className="btn" onClick={onClose}>Cancel</button>
          </div>
        </div>
      </div>
    </div>
  )
}

export default function Positions() {
  const [rows, setRows] = useState<PositionRow[] | null>(null)
  const [wl, setWl] = useState<{ symbol: string; name: string }[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [pf, setPf] = useState<Portfolio | null>(null)
  const [f, setF] = useState({ symbol: '', entry_date: today(), entry_price: '', quantity: '', stop: '', target: '' })
  const [incl, setIncl] = useState(false)           // the average cost already includes the buying fee
  const [noDate, setNoDate] = useState(false)       // the buy date isn't known: count from today
  const [bulk, setBulk] = useState('')
  const [bulkLog, setBulkLog] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [adding, setAdding] = useState(false)
  const [addNote, setAddNote] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<number | null>(null)
  const [clearing, setClearing] = useState(false)
  const [ver, setVer] = useState(0)            // bumps after every change: the income and risk sections refresh a moment later
  const costs = useCosts()
  const load = () => { api.positions().then(setRows).catch(e => setErr(String(e.message))); api.portfolio().then(setPf).catch(() => {}) }
  useEffect(() => { load(); api.stockNames().then(setWl).catch(() => {}) }, [])
  const changed = () => { load(); setVer(v => v + 1) }
  // HOLD / TRIM / SELL for a new or changed position is worked out in the background: look again every 5 s until it is in
  const follow = useRef(0)
  useEffect(() => {
    if (!rows?.some(r => r.review_updating)) { follow.current = 0; return }
    if (follow.current >= 12) return
    const t = window.setTimeout(() => { follow.current += 1; load() }, 5000)
    return () => window.clearTimeout(t)
  }, [rows])
  const del = async (p: PositionRow) => {
    if (deleting != null) return
    const what = `${ticker(p.symbol)} ${p.quantity.toLocaleString()} @ ${p.entry_price}${p.closed ? ` (sold ${p.exit_date})` : ''}`
    if (!window.confirm(`Delete ${what}?\n\nThis removes it as if it was never recorded.${p.closed ? '' : ' If you sold it, use SELL instead.'}`)) return
    setDeleting(p.id); setErr(null)
    try { await api.deletePosition(p.id); changed() } catch (e) { setErr(String((e as Error).message)) } finally { setDeleting(null) }
  }

  const add = async () => {
    if (adding) return                       // one press, one position (the old page waited seconds and took every press)
    if (!f.symbol) { setErr('Pick a stock first: type its ticker or name in the search box.'); return }
    setErr(null); setAdding(true)
    try {
      if (!wl.some(w => w.symbol === f.symbol)) {          // a CSE stock you don't follow yet: put it on your list first
        setAddNote(`Adding ${ticker(f.symbol)} to your stocks first (its price history takes up to a minute)…`)
        await api.addStock(f.symbol)
        api.stockNames().then(setWl).catch(() => {})
      }
      await api.addPosition({ symbol: f.symbol, entry_date: noDate ? today() : f.entry_date, entry_price: entryPrice(Number(f.entry_price), costs?.per_side_pct ?? 0, incl),
        quantity: Number(f.quantity), stop: f.stop ? Number(f.stop) : null, target: f.target ? Number(f.target) : null, notes: noDate ? unknownDateNote(today()) : null })
      setF({ ...f, symbol: '', entry_price: '', quantity: '', stop: '', target: '' }); changed()      // an empty form for the next one
    } catch (e) { setErr(String((e as Error).message)) } finally { setAdding(false); setAddNote(null) }
  }
  const [closing, setClosing] = useState<PositionRow | null>(null)
  const [editing, setEditing] = useState<PositionRow | null>(null)
  const [notesFor, setNotesFor] = useState<number | null>(null)
  const open = rows?.filter(r => !r.closed) ?? []
  const parsed = parseHoldings(bulk)
  const importAll = async () => {
    if (busy || parsed.rows.length === 0) return
    setBusy(true); setErr(null)
    const log: string[] = parsed.errors.map(e => `✗ line ${e.line} (${e.text}): ${e.why}`)
    setBulkLog([...log])
    const held = new Set((await api.positions().catch(() => rows ?? [])).filter(p => !p.closed).map(p => p.symbol))     // fresh, so a repeat never doubles up
    const mine = await api.stockNames().catch(() => wl)          // fresh: the list may still have been loading when the page opened
    for (const h of parsed.rows) {
      try {
        let sym = mine.find(w => w.symbol.toUpperCase() === h.symbol || w.symbol.toUpperCase().startsWith(h.symbol + '.'))?.symbol
        if (sym && held.has(sym)) { log.push(`– ${ticker(sym)}: you already have an open position, so edit that one instead (skipped)`); setBulkLog([...log]); continue }
        if (!sym) { log.push(`… ${h.symbol}: adding it to your stocks (a minute for the price history)`); setBulkLog([...log]); sym = (await api.addStock(h.symbol)).symbol; log.pop() }
        const unknown = noDate && !h.date
        await api.addPosition({ symbol: sym, entry_date: h.date ?? today(), entry_price: entryPrice(h.avgCost, costs?.per_side_pct ?? 0, incl), quantity: h.quantity,
          notes: unknown ? unknownDateNote(today()) : null })
        held.add(sym)
        log.push(`✓ ${ticker(sym)}: ${h.quantity.toLocaleString()} shares at an average cost of ${h.avgCost}`)
      } catch (e) { log.push(`✗ ${h.symbol}: ${String((e as Error).message)}`) }
      setBulkLog([...log])
    }
    api.stockNames().then(setWl).catch(() => {})
    setBusy(false); changed()
  }
  const closed = rows?.filter(r => r.closed) ?? []
  const realised = pf?.realised_net ?? closed.reduce((s, r) => s + ((r.exit_price ?? 0) - r.entry_price) * r.quantity, 0)
  const feeRate = (pf?.fee_pct_per_side ?? costs?.per_side_pct ?? 0) / 100
  const csvCols: CsvColumn<PositionRow>[] = [
    { header: 'Stock', get: r => ticker(r.symbol) }, { header: 'Status', get: r => (r.closed ? 'closed' : 'open') }, { header: 'Bought on', get: r => r.entry_date },
    { header: 'Buy price', get: r => r.entry_price }, { header: 'Shares', get: r => r.quantity }, { header: 'Sold on', get: r => r.exit_date }, { header: 'Sell price', get: r => r.exit_price },
    { header: 'Last price', get: r => (r.closed ? null : r.price) }, { header: 'Stop', get: r => r.stop }, { header: 'Target', get: r => r.target },
    { header: 'Cost incl. buying fee', get: r => pf?.rows[String(r.id)]?.cost ?? Math.round(r.quantity * r.entry_price * (1 + feeRate) * 100) / 100 },
    { header: 'Fees paid (buy + sale)', get: r => Math.round((r.quantity * r.entry_price + (r.closed ? r.quantity * (r.exit_price ?? 0) : 0)) * feeRate * 100) / 100 },
    { header: 'Profit or loss after fees', get: r => (r.closed ? pf?.rows[String(r.id)]?.realised_net : pf?.rows[String(r.id)]?.unrealised_net) },
    { header: 'Profit or loss %', get: r => (r.closed ? pf?.rows[String(r.id)]?.realised_net_pct : pf?.rows[String(r.id)]?.unrealised_net_pct) },
    { header: 'Notes', get: r => r.notes },
  ]

  return (
    <div className="mx-auto max-w-[1700px] space-y-2 px-3 py-3">
      <h1 className="text-[14px] font-semibold uppercase tracking-wider text-amber">PORT · Positions</h1>
      <p className="text-sm text-muted">Record what you actually bought. Each evening the analysis switches that stock to HOLD / TRIM / SELL, trails the stop and alerts you.</p>
      {err && <ErrorBox msg={err} />}
      {pf && pf.open_positions > 0 && (
        <Section title={`Portfolio · after ${pf.fee_pct_per_side}% fees each way`}>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-7 [&>*]:min-w-0">
            <Stat label="Invested (incl. fees)" value={`LKR ${lkr(pf.invested)}`} sub={pf.invested_pct_of_capital != null ? `${pf.invested_pct_of_capital}% of capital` : undefined} />
            <Stat label="Market value" value={`LKR ${lkr(pf.market_value)}`} sub={pf.cash_estimate != null ? `cash ≈ LKR ${lkr(pf.cash_estimate)}` : undefined} />
            <Stat label="Unrealised, if sold now" value={`LKR ${lkr(pf.unrealised_net)}`} sub={pf.unrealised_net_pct != null ? `${pf.unrealised_net_pct >= 0 ? '+' : ''}${pf.unrealised_net_pct.toFixed(1)}% after selling fees` : undefined}
                  tone={pf.unrealised_net >= 0 ? 'bull' : 'bear'} />
            <Stat label="Realised (closed)" value={`LKR ${lkr(pf.realised_net)}`} sub="after fees both ways" tone={pf.realised_net >= 0 ? 'bull' : 'bear'} />
            <Stat label="Fees paid so far" value={`LKR ${lkr(pf.fees_paid)}`} sub={pf.fees_to_sell_open ? `+ LKR ${lkr(pf.fees_to_sell_open)} to sell what you hold` : 'on every buy and sale'} />
            <Stat label="At risk to the stops" value={`LKR ${lkr(pf.risk_to_stops)}`} tone={(pf.risk_to_stops_pct_of_capital ?? 0) > 6 ? 'bear' : 'warn'}
                  sub={pf.risk_to_stops_pct_of_capital != null ? `${pf.risk_to_stops_pct_of_capital}% of capital if every stop is hit` : 'from today’s value'} />
            <Stat label="Largest position" value={pf.largest ? ticker(pf.largest.symbol) : '–'} sub={pf.largest?.pct != null ? `${pf.largest.pct}% of the book` : undefined}
                  tone={(pf.largest?.pct ?? 0) > 40 ? 'warn' : undefined} />
          </div>
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
            <span className="label">By sector</span>
            {pf.by_sector.map(x => <span key={x.sector}><span className="text-amber">{x.sector}</span> <span className="num">{x.pct}%</span></span>)}
            {pf.by_sector.some(x => x.sector === 'unassigned') && <span className="text-muted">(set sectors in SET &lt;GO&gt;)</span>}
          </div>
          {pf.positions_without_stop.length > 0 && <p className="mt-1 text-[12px] text-warn">No stop for {pf.positions_without_stop.map(ticker).join(', ')}: their risk isn't counted above.</p>}
        </Section>
      )}
      <Section title="Add a position">
        <form className="grid grid-cols-2 gap-2 sm:grid-cols-7" onSubmit={e => { e.preventDefault(); add() }}>
          <StockPicker className="col-span-2" value={f.symbol} mine={wl} onPick={x => setF(v => ({ ...v, symbol: x?.symbol ?? '' }))} />
          <input className="input" type="date" value={noDate ? today() : f.entry_date} disabled={noDate} onChange={e => setF({ ...f, entry_date: e.target.value })} aria-label="Entry date" />
          <input className="input num" placeholder="Average cost / share" title="What you paid per share. If you bought in several lots, enter your broker's average cost." inputMode="decimal" value={f.entry_price} onChange={e => setF({ ...f, entry_price: e.target.value })} required aria-label="Average cost per share" />
          <input className="input num" placeholder="Quantity" inputMode="numeric" value={f.quantity} onChange={e => setF({ ...f, quantity: e.target.value })} required />
          <input className="input num" placeholder="Stop (opt.)" inputMode="decimal" value={f.stop} onChange={e => setF({ ...f, stop: e.target.value })} />
          <button className="btn btn-primary" disabled={adding}>{adding ? 'Adding…' : 'Add'}</button>
          {addNote && <p className="col-span-full text-[11px] text-warn" role="status">{addNote}</p>}
          <div className="col-span-full flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={noDate} onChange={e => setNoDate(e.target.checked)} /> I don't know when I bought it (count from today)</label>
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={incl} onChange={e => setIncl(e.target.checked)} /> My average cost already includes the buying fees</label>
          </div>
          {costs && Number(f.entry_price) > 0 && Number(f.quantity) > 0 && (() => {
            const px = entryPrice(Number(f.entry_price), costs.per_side_pct, incl)
            const gross = px * Number(f.quantity), fee = gross * costs.per_side_pct / 100
            return <p className="col-span-full text-[11px] text-muted" aria-label="What the purchase costs">Shares {lkr(gross)} + buying fee {lkr(fee)} ({costs.per_side_pct}%: {costs.parts.map(x => `${x.label.toLowerCase()} ${x.pct}%`).join(', ')}) = <b className="text-fg">LKR {lkr(gross + fee)}</b></p>
          })()}
        </form>
      </Section>
      <Section title="Bring in my whole portfolio at once">
        <p className="mb-2 text-[12px] text-muted">
          Your broker shows one <b>average cost</b> per stock, not each purchase, so that is what to use: the app records one position per stock, with that average cost as its buying price.
          Type or paste one stock per line: <span className="num text-fg">STOCK  QUANTITY  AVERAGE-COST</span> (add the buy date as <span className="num text-fg">2025-03-14</span> at the end if you know it).
          Stocks that aren't on your lists yet are added for you.
        </p>
        <textarea className="input num h-32 w-full" aria-label="Holdings to import" placeholder={'JKH 500 185.50\nCOMB 1200 98.25\nSAMP 3000 60.10 2024-05-02'} value={bulk} onChange={e => setBulk(e.target.value)} />
        <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px]">
          <label className="flex items-center gap-1.5"><input type="checkbox" checked={noDate} onChange={e => setNoDate(e.target.checked)} /> I don't know when I bought them (count from today)</label>
          <label className="flex items-center gap-1.5"><input type="checkbox" checked={incl} onChange={e => setIncl(e.target.checked)} /> My average costs already include the buying fees</label>
          <button className="btn btn-primary" disabled={busy || parsed.rows.length === 0} onClick={importAll}>{busy ? 'Adding…' : `Add ${parsed.rows.length || ''} position${parsed.rows.length === 1 ? '' : 's'}`}</button>
          {parsed.errors.length > 0 && !busy && <span className="text-warn">{parsed.errors.length} line{parsed.errors.length === 1 ? '' : 's'} can't be read</span>}
        </div>
        <p className="mt-1 text-[11px] text-muted">
          {costs ? `Fees are ${costs.per_side_pct}% each way (${costs.parts.map(x => `${x.label.toLowerCase()} ${x.pct}%`).join(', ')}). ` : ''}
          Not sure whether your average cost includes fees? If it is about {costs ? costs.per_side_pct.toFixed(1) : '1'}% above the price you remember paying, it does.
          With an unknown buy date, dividends and your performance line count from today, and older dividends aren't credited.
        </p>
        {bulkLog.length > 0 && <ul className="mt-2 space-y-0.5 text-[12px]" aria-label="Import result">{bulkLog.map((l, i) => <li key={i} className={l.startsWith('✓') ? 'text-bull' : l.startsWith('✗') ? 'text-bear' : 'text-muted'}>{l}</li>)}</ul>}
      </Section>
      {open.some(p => (p.warnings?.length ?? 0) > 0) && (
        <Section title="Consider trimming: worth a look (information, not a sell signal)">
          <ul className="space-y-2 text-[12px]">
            {open.filter(p => (p.warnings?.length ?? 0) > 0).flatMap(p => p.warnings!.map(w => (
              <li key={`${p.id}-${w.id}`} className="flex gap-2">
                <Link className="w-14 shrink-0 font-semibold text-amber" to={`/stock/${p.symbol}`}>{ticker(p.symbol)}</Link>
                <span><b className="text-fg">{w.title}.</b> <span className="text-muted">{w.text}</span></span>
              </li>
            )))}
          </ul>
          <p className="mt-2 text-[11px] text-muted">Only bearish patterns that the 14-year study found to fall more often than comparable days are listed, plus a close below the 50-day average. The HOLD / TRIM / SELL columns below are unchanged.</p>
        </Section>
      )}
      {open.some(p => (p.corp_since_entry?.length ?? 0) > 0) && (
        <Section title="Check these positions: a split, bonus or rights issue happened after you bought">
          <ul className="space-y-2 text-[12px]">
            {open.filter(p => (p.corp_since_entry?.length ?? 0) > 0).map(p => (
              <li key={p.id} className="flex flex-wrap items-baseline gap-2">
                <Link className="w-14 shrink-0 font-semibold text-amber" to={`/stock/${p.symbol}`}>{ticker(p.symbol)}</Link>
                <span className="min-w-0 flex-1">{p.corp_since_entry!.map(h => h.text).join(' ')}</span>
                <button className="btn !py-0.5 text-xs" onClick={() => setEditing(p)}>Edit position</button>
                <button className="btn !py-0.5 text-xs" title="I have checked this: stop showing it" onClick={async () => { await api.dismissCorp(p.id); load() }}>Dismiss</button>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-muted">The app only knows the corporate actions it has recorded. Your P/L below uses the quantity and price you entered, so correct them if your broker adjusted your holding.</p>
        </Section>
      )}
      <Section title={`Open (${open.length})`} right={rows && rows.length > 0 ? <span className="flex gap-1.5">
          <button className="btn !py-0.5 text-xs hover:!text-bear" onClick={() => setClearing(true)}>Delete all…</button>
          <ExportCsv name="positions" columns={csvCols} rows={rows} /></span> : undefined}>
        {!rows ? <Spinner /> : open.length === 0 ? <p className="text-sm text-muted">No open positions.</p> : (
          <div className="overflow-x-auto">
            <table className="bb-table num">
              <thead><tr><th>Stock</th><th>Qty</th><th>Entry</th><th>Price</th><th>P/L after fees</th><th>Stop</th><th>CLS action</th><th>LVL action</th><th>SMC action</th><th /></tr></thead>
              <tbody>
                {open.map(p => {
                  const fig = pf?.rows[String(p.id)]
                  const pl = fig?.unrealised_net ?? (p.price != null ? (p.price - p.entry_price) * p.quantity : null)
                  const plp = fig?.unrealised_net_pct ?? (p.price != null ? (p.price / p.entry_price - 1) * 100 : null)
                  return (
                    <Fragment key={p.id}>
                    <tr className="border-t border-line/60 align-top">
                      <td className="py-2"><Link className="font-semibold text-amber" to={`/stock/${p.symbol}`}>{ticker(p.symbol)}</Link><div className="text-xs text-muted">{p.entry_date}</div></td>
                      <td>{p.quantity.toLocaleString()}</td><td>{fmt(p.entry_price)}</td><td>{fmt(p.price)}</td>
                      <td className={pl != null && pl >= 0 ? 'text-bull' : 'text-bear'}>{pl != null ? `${pl.toLocaleString(undefined, { maximumFractionDigits: 0 })} (${plp!.toFixed(1)}%)` : '–'}</td>
                      <td>{fmt(p.review?.suggested_stop ?? p.stop)}</td>
                      <td className="max-w-xs whitespace-normal"><VerdictBadge v={p.review?.action ?? p.verdict} />{p.review_updating && <span className="ml-1.5 text-[11px] text-warn">updating…</span>}<div className="text-[11px] text-muted">{p.review?.reasons.join('; ')}</div></td>
                      <td className="max-w-xs whitespace-normal"><VerdictBadge v={p.review_analyst?.action ?? p.verdict_analyst} /><div className="text-[11px] text-muted">{p.review_analyst?.reasons.join('; ')}{p.review_analyst?.suggested_stop ? ` · stop ${fmt(p.review_analyst.suggested_stop)}` : ''}</div></td>
                      <td className="max-w-xs whitespace-normal"><VerdictBadge v={p.review_smc?.action ?? p.verdict_smc} /><div className="text-[11px] text-muted">{p.review_smc?.reasons.join('; ')}{p.review_smc?.suggested_stop ? ` · stop ${fmt(p.review_smc.suggested_stop)}` : ''}</div></td>
                      <td className="whitespace-nowrap"><button className="btn !py-0.5 text-xs" onClick={() => setClosing(p)}>Sell</button>{' '}
                        <button className="btn !py-0.5 text-xs" onClick={() => setEditing(p)}>Edit</button>{' '}
                        <button className="btn !py-0.5 text-xs" aria-pressed={notesFor === p.id} onClick={() => setNotesFor(notesFor === p.id ? null : p.id)}>Notes</button>{' '}
                        <button className="btn !py-0.5 text-xs hover:!text-bear" disabled={deleting === p.id} onClick={() => del(p)}>{deleting === p.id ? 'Deleting…' : 'Delete'}</button></td>
                    </tr>
                    {notesFor === p.id && <tr><td colSpan={10} className="!whitespace-normal bg-panel-2 !p-0"><NotesPanel symbol={p.symbol} positionId={p.id} /></td></tr>}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </Section>
      {closed.length > 0 && (
        <Section title={`Closed (${closed.length})`} right={<span className={`text-sm font-semibold num ${realised >= 0 ? 'text-bull' : 'text-bear'}`}>realised LKR {realised.toLocaleString(undefined, { maximumFractionDigits: 0 })} {pf ? '(after fees)' : '(before fees)'}</span>}>
          <div className="overflow-x-auto"><table className="bb-table num">
            <tbody>
              {closed.map(p => (
                <Fragment key={p.id}>
                <tr className="border-t border-line/60">
                  <td className="py-1">{ticker(p.symbol)}</td><td>{p.entry_date} → {p.exit_date}</td><td>{fmt(p.entry_price)} → {fmt(p.exit_price)}</td>
                  <td className={(p.exit_price ?? 0) >= p.entry_price ? 'text-bull' : 'text-bear'}>{(((p.exit_price ?? 0) / p.entry_price - 1) * 100).toFixed(1)}%</td>
                  <td className="whitespace-nowrap"><button className="btn !py-0.5 text-xs" onClick={() => setEditing(p)}>Edit</button>{' '}
                    <button className="btn !py-0.5 text-xs" aria-pressed={notesFor === p.id} onClick={() => setNotesFor(notesFor === p.id ? null : p.id)}>Notes</button>{' '}
                    <button className="btn !py-0.5 text-xs hover:!text-bear" disabled={deleting === p.id} onClick={() => del(p)}>{deleting === p.id ? 'Deleting…' : 'Delete'}</button></td>
                </tr>
                {notesFor === p.id && <tr><td colSpan={5} className="!whitespace-normal bg-panel-2 !p-0"><NotesPanel symbol={p.symbol} positionId={p.id} /></td></tr>}
                </Fragment>
              ))}
            </tbody>
          </table></div>
        </Section>
      )}
      {rows && <IncomeSection version={ver} />}
      {rows && <PortfolioQuant version={ver} />}
      {clearing && rows && <ClearDialog open={open.length} closed={closed.length} onClose={() => setClearing(false)} onDone={n => { setClearing(false); setErr(null); changed(); if (!n) setErr('Nothing was deleted.') }} />}
      {closing && <CloseDialog p={closing} onClose={() => setClosing(null)} onDone={() => { setClosing(null); changed() }} />}
      {editing && <EditDialog p={editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); changed() }} />}
    </div>
  )
}
