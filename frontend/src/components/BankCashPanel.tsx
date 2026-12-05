// For a bank or finance company the three cash flows mostly move with lending and deposits, so the card adds what does
// matter (2 Dec 2026): loan growth against deposit growth, loans per rupee of deposits, new borrowing raised, dividends and
// the cash it holds. Loans and deposits come from each statement's balance sheet. Display only.
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { fmtBig, type BankReading } from '../api'
import { rs } from './intrinsicView'

const COLORS = { loans: '#2f8fd6', deposits: '#b8890a' } as const   // the card's validated palette, slots 1 and 2
const pct = (v: number | null | undefined) => v == null ? '–' : `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`
const SPAN = { '12m': 'Last 12 months', ytd: 'Since the year-end', quarter: 'Last quarter' } as const

export default function BankCashPanel({ b }: { b: BankReading }) {
  const hist = b.history.map(h => ({ d: h.period_end.slice(0, 7), Loans: h.loans, Deposits: h.deposits }))
  return (
    <div className="mt-3 border border-line bg-panel px-3 py-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="label">What matters for a lender</h4>
        {b.as_at && <span className="text-[11px] text-muted">balance sheet as at {b.as_at}{b.entity ? ` · ${b.entity}` : ''}</span>}
      </div>
      {b.words.length > 0 && <ul className="mt-1 space-y-0.5 text-sm">{b.words.map(w => <li key={w}>{w}</li>)}</ul>}
      {b.available && (
        <>
          <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-3">
            <div>Customer loans <b className="num">{rs(b.loans)}</b></div>
            <div>Customer deposits <b className="num">{rs(b.deposits)}</b></div>
            {b.loans_to_deposits != null && <div>Loans ÷ deposits <b className="num">{(b.loans_to_deposits * 100).toFixed(1)}%</b></div>}
            {b.borrowing_12m != null && <div>New borrowing, 12 months <b className="num">{rs(b.borrowing_12m)}</b></div>}
            {b.dividends_12m != null && <div>Dividends paid, 12 months <b className="num">{rs(Math.abs(b.dividends_12m))}</b></div>}
            {b.cash_end != null && <div>Cash at the period end <b className="num">{rs(b.cash_end)}</b></div>}
          </div>
          {Object.keys(b.growth).length > 0 && (
            <div className="mt-2 overflow-x-auto">
              <table className="w-full min-w-[360px] text-xs">
                <thead><tr className="text-left text-muted"><th className="py-1 font-normal">Growth</th><th className="pl-3 text-right font-normal">Loans</th>
                  <th className="pl-3 text-right font-normal">Deposits</th><th className="pl-3 font-normal">Since</th></tr></thead>
                <tbody>{(['12m', 'ytd', 'quarter'] as const).filter(k => b.growth[k]).map(k => {
                  const g = b.growth[k]!
                  return (
                    <tr key={k} className="border-t border-line">
                      <td className="py-1">{SPAN[k]}</td>
                      <td className="pl-3 text-right num">{pct(g.loans_pct)}</td>
                      <td className="pl-3 text-right num">{pct(g.deposits_pct)}</td>
                      <td className="pl-3 text-muted">{g.since}</td>
                    </tr>)
                })}</tbody>
              </table>
            </div>
          )}
          {hist.length >= 3 && (
            <div className="mt-2 h-40" role="img" aria-label="Customer loans and deposits over time">
              <ResponsiveContainer>
                <LineChart data={hist} margin={{ left: 0, right: 8, top: 6, bottom: 0 }}>
                  <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
                  <XAxis dataKey="d" tick={{ fontSize: 10, fill: 'var(--muted)' }} tickLine={false} axisLine={{ stroke: 'var(--line)' }} />
                  <YAxis tickFormatter={(x: number) => fmtBig(x)} tick={{ fontSize: 10, fill: 'var(--muted)' }} width={52} tickLine={false} axisLine={false} />
                  <Tooltip formatter={x => rs(Number(x))} contentStyle={{ background: 'var(--panel)', border: '1px solid var(--line)', fontSize: 12 }} />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Line dataKey="Loans" stroke={COLORS.loans} strokeWidth={2} dot={{ r: 3 }} isAnimationActive={false} />
                  <Line dataKey="Deposits" stroke={COLORS.deposits} strokeWidth={2} dot={{ r: 3 }} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </>
      )}
    </div>
  )
}
