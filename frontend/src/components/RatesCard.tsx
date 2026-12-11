// MKT: Sri Lanka rates at a glance (stance, policy rate, 12-month bill, 10-year bond and the 10Y-2Y spread, inflation, shares vs T-bills, the next
// decision); RATE has it all.
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type Rates } from '../api'
import { Sparkline } from './ui'
import { STANCE_TONE } from './RatesSections'

const pc = (v: number | null | undefined, nd = 2) => v == null || !Number.isFinite(v) ? '–' : `${v.toFixed(nd)}%`
const bp = (v: number | null | undefined) => v == null ? '' : `${v > 0 ? '+' : ''}${v.toFixed(0)} bp`
const tone = (v: number | null | undefined) => v == null || v === 0 ? 'text-muted' : v > 0 ? 'text-bear' : 'text-bull'

export default function RatesCard() {
  const [d, setD] = useState<Rates | null>(null)
  useEffect(() => { api.rates(1).then(setD).catch(() => {}) }, [])
  if (!d || (!d.opr && !d.table.length)) return null
  const row = (code: string) => d.table.find(r => r.code === code)
  const items: [string, string, number | null | undefined, number | null | undefined, [string, number][] | undefined][] = [
    ['Policy rate (OPR)', 'lk_opr', d.opr?.value, d.last_decision?.change_bp ?? null, d.charts.lk_opr],
    ['12-month T-bill', 'lk_tb12m', row('lk_tb12m')?.value, row('lk_tb12m')?.w1, d.charts.lk_tb12m],
    ['10-year bond', 'lk_y10', row('lk_y10')?.value, row('lk_y10')?.w1, d.charts.lk_y10],
  ]
  const s102 = d.yield_curve?.spreads.find(x => x.key === '10y_2y')
  return (
    <section className="card" aria-label="Sri Lanka rates">
      <div className="panel-title"><h2 className="flex-1">Sri Lanka rates</h2><Link to="/eco" className="pr-2 text-[11px] text-amber hover:underline">ECO ›</Link><Link to="/rates" className="pr-2 text-[11px] text-amber hover:underline">RATE ›</Link></div>
      <div className="grid grid-cols-2 gap-2 p-2 sm:grid-cols-4 xl:grid-cols-8">
        {d.outlook && <div className="min-w-0"><div className="label">Stance</div><b className={`text-[15px] ${STANCE_TONE[d.outlook.stance.label]}`}>{d.outlook.stance.label}</b>
          <div className="text-[11px] text-muted">bills: {d.outlook.pricing.words}</div></div>}
        {items.map(([label, code, v, ch, pts]) => (
          <div key={code} className="min-w-0">
            <div className="label">{label}</div>
            <div className="flex items-baseline gap-1.5"><b className="num text-[15px] text-fg">{pc(v)}</b><span className={`num text-[11px] ${tone(ch)}`}>{code === 'lk_opr' ? (d.last_decision ? `${bp(ch) || 'hold'} ${d.last_decision.date.slice(5)}` : '') : bp(ch) ? `${bp(ch)} wk` : ''}</span></div>
            {pts && pts.length > 2 && <Sparkline data={pts.map(p => p[1])} w={110} h={20} />}
          </div>
        ))}
        {s102 && <div className="min-w-0"><div className="label">10Y − 2Y</div><b className="num text-[15px] text-fg">{bp(s102.bp)}</b>
          <div className="text-[11px] text-muted">{s102.shape === 'inverted' ? 'inverted curve' : s102.shape === 'flat' ? 'flat curve' : 'normal curve'}
            {s102.trend ? `, ${s102.trend}` : ''}</div></div>}
        <div className="min-w-0"><div className="label">CCPI inflation</div><b className="num text-[15px] text-fg">{pc(d.cpi?.value, 1)}</b>
          {d.cpi?.real_rate != null && <div className="text-[11px] text-muted">real rate {d.cpi.real_rate >= 0 ? '+' : ''}{d.cpi.real_rate.toFixed(2)}%</div>}</div>
        {d.vs_bills?.now && <div className="min-w-0"><div className="label">Shares vs T-bills</div>
          <b className={`num text-[15px] ${d.vs_bills.now.gap_pp >= 0 ? 'text-bull' : 'text-bear'}`}>{d.vs_bills.now.gap_pp > 0 ? '+' : ''}{d.vs_bills.now.gap_pp.toFixed(1)} pp</b>
          <div className="text-[11px] text-muted">earnings yield {d.vs_bills.now.earnings_yield.toFixed(1)}% vs bill {d.vs_bills.now.bill_net.toFixed(2)}%</div></div>}
        <div className="min-w-0"><div className="label">Next decision</div><b className="num text-[13px] text-fg">{d.next_decision?.date ?? 'not set yet'}</b>
          {d.next_decision && <div className="text-[11px] text-muted">in {d.next_decision.days} days{d.next_decision.forecast != null ? ` · consensus ${pc(d.next_decision.forecast)}` : ''}</div>}</div>
      </div>
    </section>
  )
}
