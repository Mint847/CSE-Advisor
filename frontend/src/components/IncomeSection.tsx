// PORT income: dividends you were entitled to (from every company's announced dividends and the shares you held before
// each XD date), profit by month and year (realised sales + dividends), and an optional cash balance.
import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ticker, type Income, type IncomeRow } from '../api'
import { ErrorBox, Section, Spinner, Stat } from './ui'

const lkr = (v: number | null | undefined) => v == null ? '–' : `LKR ${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
const tone = (v: number) => v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : 'text-fg'
const STATUS: Record<IncomeRow['status'], [string, string]> = {
  paid: ['paid', 'text-fg'], received: ['received ✓', 'text-bull'], expected: ['expected', 'text-amber'], not_received: ['not received', 'text-bear'] }

function Ledger({ rows, tax, onChange }: { rows: IncomeRow[]; tax: number; onChange: () => void }) {
  const [all, setAll] = useState(false)
  const shown = all ? rows : rows.slice(0, 12)
  const mark = async (r: IncomeRow, status: 'received' | 'not_received' | 'clear') => { await api.incomeReceipt({ symbol: r.symbol, xd: r.xd, status }); onChange() }
  if (!rows.length) return <p className="text-[12px] text-muted">No dividends on the shares you held yet (or the dividend history is still loading).</p>
  return (
    <div>
      <div className="scroll-thin overflow-x-auto">
        <table className="bb-table num w-full text-[12px]" aria-label="Dividends received">
          <thead><tr><th className="text-left">Paid</th><th className="text-left">Stock</th><th className="text-right">Shares</th><th className="text-right">LKR / share</th>
            <th className="text-right">Gross</th><th className="text-right">After {tax}% tax</th><th className="text-left">Status</th><th className="text-left"></th></tr></thead>
          <tbody>{shown.map(r => (
            <tr key={`${r.symbol}:${r.xd}`}>
              <td className="text-left">{r.payment ?? `XD ${r.xd}`}</td>
              <td className="text-left"><Link to={`/stock/${r.symbol}`} className="text-amber hover:underline">{ticker(r.symbol)}</Link> <span className="text-[10px] text-muted">{r.label ?? ''}</span></td>
              <td className="text-right">{r.shares.toLocaleString()}</td><td className="text-right">{r.dps.toFixed(2)}</td>
              <td className="text-right">{r.gross.toLocaleString(undefined, { maximumFractionDigits: 2 })}</td>
              <td className="text-right"><b className="text-fg">{r.net.toLocaleString(undefined, { maximumFractionDigits: 2 })}</b></td>
              <td className={`text-left ${STATUS[r.status][1]}`}>{STATUS[r.status][0]}</td>
              <td className="whitespace-nowrap text-left">
                {r.status !== 'expected' && r.status !== 'received' && <button className="btn !py-0 text-[10px]" onClick={() => mark(r, 'received')} title="Mark as received">✓</button>}
                {r.status !== 'not_received' && r.status !== 'expected' && <button className="btn ml-1 !py-0 text-[10px]" onClick={() => mark(r, 'not_received')} title="I didn't get this one">✗</button>}
                {r.edited && <button className="btn ml-1 !py-0 text-[10px]" onClick={() => mark(r, 'clear')} title="Undo my change">undo</button>}
              </td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      {rows.length > 12 && <button className="btn mt-1 !py-0 text-[11px]" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${rows.length}`}</button>}
    </div>
  )
}

function Cash({ c, onChange }: { c: Income['cash']; onChange: () => void }) {
  const [f, setF] = useState({ date: new Date().toISOString().slice(0, 10), kind: 'deposit' as 'deposit' | 'withdrawal', amount: '', note: '' })
  const [err, setErr] = useState<string | null>(null)
  const add = async () => {
    try { await api.cashAdd({ date: f.date, kind: f.kind, amount: Number(f.amount.replace(/,/g, '')), note: f.note || undefined }); setF({ ...f, amount: '', note: '' }); setErr(null); onChange() }
    catch (e) { setErr(String((e as Error).message)) }
  }
  return (
    <div className="space-y-2">
      {c ? (
        <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3">
          <Stat label="Cash balance" value={lkr(c.balance)} tone={c.balance < 0 ? 'bear' : undefined} sub={`since ${c.since}`} />
          <Stat label="Put in / taken out" value={lkr(c.deposits - c.withdrawals)} sub={`${lkr(c.deposits)} in · ${lkr(c.withdrawals)} out`} />
          <Stat label="Trades and dividends" value={lkr(c.sales + c.dividends - c.buys)} sub={`bought ${lkr(c.buys)} · sold ${lkr(c.sales)} · dividends ${lkr(c.dividends)}`} />
        </div>
      ) : <p className="text-[12px] text-muted">Optional: record what you put into your CDS / broker account to see a cash balance (buys and sales after fees, and dividends, are counted from the first deposit on).</p>}
      <form className="flex flex-wrap items-end gap-1.5 text-[12px]" onSubmit={e => { e.preventDefault(); add() }}>
        <label><span className="label">Date</span><input type="date" className="input mt-0.5 block" value={f.date} onChange={e => setF({ ...f, date: e.target.value })} required /></label>
        <label><span className="label">Kind</span><select className="input mt-0.5 block" value={f.kind} onChange={e => setF({ ...f, kind: e.target.value as 'deposit' | 'withdrawal' })}>
          <option value="deposit">Deposit</option><option value="withdrawal">Withdrawal</option></select></label>
        <label><span className="label">Amount (LKR)</span><input className="input mt-0.5 block w-32" inputMode="decimal" value={f.amount} onChange={e => setF({ ...f, amount: e.target.value })} required /></label>
        <label className="min-w-0 flex-1"><span className="label">Note</span><input className="input mt-0.5 block w-full" maxLength={200} value={f.note} onChange={e => setF({ ...f, note: e.target.value })} /></label>
        <button className="btn">Add</button>
      </form>
      {err && <ErrorBox msg={err} />}
      {c && c.moves.length > 0 && (
        <ul className="space-y-0.5 text-[12px]">{c.moves.slice(0, 8).map(m => (
          <li key={m.id} className="flex gap-2"><span className="num text-muted">{m.date}</span><span className={m.kind === 'deposit' ? 'text-bull' : 'text-bear'}>{m.kind}</span>
            <b className="num">{lkr(m.amount)}</b><span className="truncate text-muted">{m.note ?? ''}</span>
            <button className="ml-auto text-[11px] text-muted hover:text-bear" onClick={async () => { await api.cashDelete(m.id); onChange() }} aria-label="Delete">✕</button></li>
        ))}</ul>
      )}
    </div>
  )
}

export default function IncomeSection({ version = 0 }: { version?: number }) {
  const [d, setD] = useState<Income | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [by, setBy] = useState<'months' | 'years'>('months')
  const load = useCallback(() => api.income().then(x => { setD(x); setErr(null) }).catch(e => setErr(String(e.message ?? e))), [])
  useEffect(() => { const t = window.setTimeout(load, version > 0 ? 2000 : 0); return () => window.clearTimeout(t) }, [load, version])
  if (err) return <ErrorBox msg={err} />
  if (!d) return <Section title="Income"><Spinner label="Reading your dividends…" /></Section>
  const t = d.totals, p = d.profit
  return (
    <>
      <Section title={<>Income <span className="font-normal normal-case text-muted">dividends on the shares you held, after {d.tax_pct}% tax</span></>}>
        <div className="mb-2 grid grid-cols-2 gap-1.5 sm:grid-cols-4">
          <Stat label={`Dividends ${new Date().getFullYear()}`} value={lkr(t.this_year)} />
          <Stat label="Last 12 months" value={lkr(t.last_12m)} />
          <Stat label="All time" value={lkr(t.all_time)} />
          <Stat label="Expected" value={lkr(t.expected)} sub="announced, not yet paid" tone={t.expected ? 'warn' : undefined} />
        </div>
        <Ledger rows={d.ledger} tax={d.tax_pct} onChange={load} />
        <p className="mt-2 text-[11px] text-muted">Worked out from each company's announced dividends and the shares you held before its XD date. A payment date that has passed counts as paid unless you mark it ✗; ✓ just confirms it.</p>
      </Section>
      <div className="grid gap-2 lg:grid-cols-2 [&>*]:min-w-0">
        <Section title={<>Profit by {by === 'months' ? 'month' : 'year'} <span className="font-normal normal-case text-muted">after fees ({d.fee_pct_per_side}% each way)</span></>}
          right={<span className="flex gap-1 pr-2" role="radiogroup" aria-label="Period">{(['months', 'years'] as const).map(k => <button key={k} role="radio" aria-checked={by === k} className="btn !py-0 text-[11px]" onClick={() => setBy(k)}>{k === 'months' ? 'Months' : 'Years'}</button>)}</span>}>
          <p className="mb-1 text-[12px]">Unrealised now: <b className={`num ${tone(p.unrealised)}`}>{lkr(p.unrealised)}</b> <span className="text-muted">on {lkr(p.open_cost)} invested</span></p>
          {p[by].length === 0 ? <p className="text-[12px] text-muted">No sales or dividends yet.</p> : (
            <div className="scroll-thin max-h-[300px] overflow-auto">
              <table className="bb-table num w-full text-[12px]" aria-label="Profit by period">
                <thead><tr><th className="text-left">{by === 'months' ? 'Month' : 'Year'}</th><th className="text-right">Sales (realised)</th><th className="text-right">Dividends</th><th className="text-right">Total</th></tr></thead>
                <tbody>{p[by].map(r => <tr key={r.period}><td className="text-left">{r.period}</td><td className={`text-right ${tone(r.realised)}`}>{lkr(r.realised)}</td>
                  <td className="text-right">{lkr(r.dividends)}</td><td className={`text-right ${tone(r.total)}`}><b>{lkr(r.total)}</b></td></tr>)}</tbody>
              </table>
            </div>
          )}
        </Section>
        <Section title="Cash"><Cash c={d.cash} onChange={load} /></Section>
      </div>
    </>
  )
}
