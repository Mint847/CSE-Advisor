// The cash flow card's trend (2 Dec 2026): each quarter's three flows, operating cash flow over a rolling 12 months (its own
// chart: it is about four quarters' size, so one axis with the bars would flatten them), each quarter against the same
// quarter a year earlier (no seasonal swing), and the last five financial years side by side. Display only.
import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { fmtBig, type CashFlowReading } from '../api'
import { rs } from './intrinsicView'

// validated with the dataviz palette checker on the dark panel (#0a0a0a): all checks pass; fixed order, never cycled
export const FLOW_COLORS = { cfo: '#2f8fd6', cfi: '#b8890a', cff: '#d1497a' } as const
const NAMES = { cfo: 'Operating', cfi: 'Investing', cff: 'Financing' } as const
const TIP = { background: 'var(--panel)', border: '1px solid var(--line)', fontSize: 12 }
const AXIS = { fontSize: 10, fill: 'var(--muted)' }
const qLabel = (end: string) => {
  const d = new Date(end + 'T00:00:00Z')
  return d.toLocaleDateString('en-GB', { timeZone: 'UTC', month: 'short', year: '2-digit' })
}
const tone = (v: number | null | undefined) => v == null ? '' : v < 0 ? 'text-bear' : ''

export default function CashFlowTrend({ c }: { c: CashFlowReading }) {
  const [view, setView] = useState<'chart' | 'table'>('chart')
  const q = c.quarterly ?? []
  const a = c.annual ?? []
  if (q.length < 2 && a.length < 2) return null
  const bars = q.map(x => ({ q: qLabel(x.period_end), end: x.period_end, Operating: x.cfo, Investing: x.cfi, Financing: x.cff }))
  const roll = q.map(x => ({ q: qLabel(x.period_end), 'Operating, last 12 months': x.cfo_12m }))
  const hasRoll = roll.filter(x => x['Operating, last 12 months'] != null).length >= 2
  const yoy = q.filter(x => x.cfo_last_year != null).slice(-4)
  return (
    <div className="mt-4 space-y-3 border-t border-line pt-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="label">Trend</h4>
        <span className="flex gap-1 text-[11px]">{(['chart', 'table'] as const).map(v => (
          <button key={v} className="btn !py-0" aria-pressed={view === v} onClick={() => setView(v)}>{v === 'chart' ? 'Charts' : 'Table'}</button>))}</span>
      </div>
      {q.length >= 2 && (view === 'chart' ? (
        <>
          <figure>
            <figcaption className="text-xs text-muted">Each quarter's cash flows (statements print years to date: a quarter is this year to date less the last)</figcaption>
            <div className="mt-1 h-56" role="img" aria-label="Operating, investing and financing cash flow by quarter">
              <ResponsiveContainer>
                <BarChart data={bars} margin={{ left: 0, right: 8, top: 6, bottom: 0 }} barGap={2} barCategoryGap="22%">
                  <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
                  <XAxis dataKey="q" tick={AXIS} tickLine={false} axisLine={{ stroke: 'var(--line)' }} />
                  <YAxis tickFormatter={(x: number) => fmtBig(x)} tick={AXIS} width={52} tickLine={false} axisLine={false} />
                  <ReferenceLine y={0} stroke="var(--muted)" strokeWidth={1} />
                  <Tooltip formatter={x => rs(Number(x))} contentStyle={TIP} cursor={{ fill: 'rgba(255,255,255,0.04)' }} />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  {(['cfo', 'cfi', 'cff'] as const).map(k => <Bar key={k} dataKey={NAMES[k]} fill={FLOW_COLORS[k]} radius={[2, 2, 0, 0]} maxBarSize={14} />)}
                </BarChart>
              </ResponsiveContainer>
            </div>
          </figure>
          {hasRoll && (
            <figure>
              <figcaption className="text-xs text-muted">Operating cash flow over the last 12 months, at each quarter-end (smooths out one big quarter; a gap means a quarter is missing)</figcaption>
              <div className="mt-1 h-40" role="img" aria-label="Rolling 12-month operating cash flow">
                <ResponsiveContainer>
                  <LineChart data={roll} margin={{ left: 0, right: 8, top: 6, bottom: 0 }}>
                    <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
                    <XAxis dataKey="q" tick={AXIS} tickLine={false} axisLine={{ stroke: 'var(--line)' }} />
                    <YAxis tickFormatter={(x: number) => fmtBig(x)} tick={AXIS} width={52} tickLine={false} axisLine={false} />
                    <ReferenceLine y={0} stroke="var(--muted)" strokeWidth={1} />
                    <Tooltip formatter={x => rs(Number(x))} contentStyle={TIP} />
                    <Line dataKey="Operating, last 12 months" stroke={FLOW_COLORS.cfo} strokeWidth={2} dot={{ r: 3 }} activeDot={{ r: 5 }} connectNulls={false} isAnimationActive={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </figure>
          )}
        </>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-xs">
            <thead><tr className="text-left text-muted"><th className="py-1 font-normal">Quarter to</th><th className="pl-3 text-right font-normal">Operating</th>
              <th className="pl-3 text-right font-normal">Investing</th><th className="pl-3 text-right font-normal">Financing</th>
              <th className="whitespace-nowrap pl-3 text-right font-normal">Operating, 12 months</th></tr></thead>
            <tbody>{[...q].reverse().map(x => (
              <tr key={x.period_end} className="border-t border-line">
                <td className="whitespace-nowrap py-1">{x.period_end}{x.mixed_basis && <span className="ml-1 text-amber" title="one year to date restated, the other as first printed">*</span>}</td>
                {(['cfo', 'cfi', 'cff', 'cfo_12m'] as const).map(k => <td key={k} className={`whitespace-nowrap pl-3 text-right num ${tone(x[k])}`}>{rs(x[k])}</td>)}
              </tr>))}</tbody>
          </table>
        </div>
      ))}
      {yoy.length > 0 && (
        <div className="overflow-x-auto">
          <p className="text-xs text-muted">Same quarter, a year apart: operating cash flow without the seasonal swing</p>
          <table className="mt-1 w-full min-w-[480px] text-xs">
            <thead><tr className="text-left text-muted"><th className="py-1 font-normal">Quarter</th><th className="pl-3 text-right font-normal">This year</th>
              <th className="pl-3 text-right font-normal">A year earlier</th><th className="pl-3 text-right font-normal">Change</th></tr></thead>
            <tbody>{[...yoy].reverse().map(x => (
              <tr key={x.period_end} className="border-t border-line">
                <td className="whitespace-nowrap py-1">{qLabel(x.period_end)}</td>
                <td className={`pl-3 text-right num ${tone(x.cfo)}`}>{rs(x.cfo)}</td>
                <td className={`pl-3 text-right num ${tone(x.cfo_last_year)}`}>{rs(x.cfo_last_year)}</td>
                <td className={`pl-3 text-right num ${x.cfo_change != null && x.cfo_change < 0 ? 'text-bear' : 'text-bull'}`}>{x.cfo_change == null ? '–' : `${x.cfo_change >= 0 ? '+' : ''}${rs(x.cfo_change)}`}</td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
      {a.length >= 2 && (
        <div className="overflow-x-auto">
          <p className="text-xs text-muted">The last {a.length} financial years (full-year statements; TradingView where a statement wasn't read)</p>
          <table className="mt-1 w-full min-w-[640px] text-xs">
            <thead><tr className="text-left text-muted"><th className="py-1 font-normal">Year to</th>
              {a.map(y => <th key={y.fy_end} className="whitespace-nowrap pl-3 text-right font-normal">{y.fy_end.slice(0, 7)}{y.source === 'tv' ? ' (TV)' : ''}{y.restated ? ' *' : ''}</th>)}</tr></thead>
            <tbody>{([['cfo', 'Operating'], ['cfi', 'Investing'], ['cff', 'Financing'], ['capex', 'Capex'], ['fcf', 'Free cash flow'], ['net_income', 'Net profit'],
              ['dividends_paid', 'Dividends paid']] as const).map(([k, lab]) => (
              <tr key={k} className="border-t border-line">
                <td className="whitespace-nowrap py-1">{lab}</td>
                {a.map(y => <td key={y.fy_end} className={`whitespace-nowrap pl-3 text-right num ${tone(y[k])}`}>{rs(y[k])}</td>)}
              </tr>))}</tbody>
          </table>
          {a.some(y => y.restated) && <p className="mt-1 text-[11px] text-muted">* restated in a later statement (the newer figure is shown)</p>}
        </div>
      )}
    </div>
  )
}
