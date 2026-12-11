// FX: the rupee against the main currencies, and the commodities that move Sri Lankan companies, with what each touches.
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type FxRow } from '../api'
import { secHref } from '../secCommand'
import { COMPARE_COLORS } from '../chart/PriceChart'
import { ErrorBox, Section, Spinner } from '../components/ui'

const pct = (v: number | null | undefined) => v == null || !Number.isFinite(v) ? '–' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`

function Spark({ pts }: { pts: [string, number][] }) {
  if (pts.length < 2) return null
  const w = 110, h = 24, ys = pts.map(p => p[1]), lo = Math.min(...ys), hi = Math.max(...ys), rng = hi - lo || 1
  const line = ys.map((y, i) => `${(i / (ys.length - 1)) * w},${h - 2 - ((y - lo) / rng) * (h - 4)}`).join(' ')
  return <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true"><polyline points={line} fill="none" stroke={COMPARE_COLORS[0]} strokeWidth="1.5" strokeLinejoin="round" /></svg>
}

function Table({ rows, fx }: { rows: FxRow[]; fx: boolean }) {
  // for the rupee pairs a rise means the rupee weakened: shown in words, coloured neutrally
  const c = (v: number | null) => v == null ? 'text-muted' : fx ? 'text-fg' : v >= 0 ? 'text-bull' : 'text-bear'
  return (
    <div className="scroll-thin overflow-x-auto">
      <table className="bb-table num w-full text-[12px]" aria-label={fx ? 'Currencies' : 'Commodities'}>
        <thead><tr><th className="text-left">{fx ? 'Pair' : 'Commodity'}</th><th className="text-right">Latest</th><th className="text-right">1 day</th><th className="text-right">1 month</th>
          <th className="text-right">1 year</th><th className="text-left">{fx ? '1 year' : 'Recent'}</th><th className="text-left">Touches</th></tr></thead>
        <tbody>{rows.map(r => (
          <tr key={r.code}>
            <td className="text-left">{secHref(r.code) ? <Link to={secHref(r.code)!} className="font-bold text-fg hover:text-amber hover:underline" title="Open its chart (GP)">{r.name}</Link> : <b className="text-fg">{r.name}</b>}</td>
            <td className="whitespace-nowrap text-right">{r.value.toLocaleString(undefined, { maximumFractionDigits: r.value < 10 ? 4 : 2 })} <span className="text-[10px] text-muted">{r.unit}</span><div className="text-[10px] text-muted">{r.date}</div></td>
            <td className={`text-right ${c(r.d1)}`}>{pct(r.d1)}</td><td className={`text-right ${c(r.m1)}`}>{pct(r.m1)}</td><td className={`text-right ${c(r.y1)}`}>{pct(r.y1)}</td>
            <td className="text-left"><Spark pts={r.points} /></td>
            <td className="min-w-[200px] text-left text-muted">{r.touches}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  )
}

export default function FxCom() {
  const [d, setD] = useState<{ fx: FxRow[]; commodities: FxRow[] } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { api.fxcom().then(setD).catch(e => setErr(String(e.message ?? e))) }, [])
  if (err) return <div className="p-3"><ErrorBox msg={err} /></div>
  if (!d) return <Spinner label="Reading currencies and commodities…" />
  const usd = d.fx.find(r => r.code === 'usdlkr')
  return (
    <div className="mx-auto max-w-[1700px] space-y-2 px-3 py-3">
      <Section title={<>FX · The rupee <span className="font-normal normal-case text-muted">rupees per unit of each currency; up = the rupee weakened</span></>}>
        {usd?.y1 != null && <p className="mb-2 text-[12px]">Over the last year the rupee {usd.y1 > 0 ? 'weakened' : 'strengthened'} {Math.abs(usd.y1 * 100).toFixed(1)}% against the US dollar: {usd.y1 > 0 ? 'good for exporters\' rupee earnings, costlier imports and fuel' : 'cheaper imports, less for exporters in rupees'}.</p>}
        <Table rows={d.fx} fx />
      </Section>
      <Section title={<>Commodities <span className="font-normal normal-case text-muted">daily futures (front month) and the World Bank's monthly prices</span></>}>
        <Table rows={d.commodities} fx={false} />
        <p className="mt-2 text-[11px] text-muted">Futures are the nearest contract, so the switch to the next month can show as a small jump. Tea (Colombo auction), coconut oil and rubber RSS3 are the World Bank's monthly averages, out a few days after each month. See DRV for how each has moved with its sector.</p>
      </Section>
    </div>
  )
}
