// Quant Lab › Value: do the intrinsic value (margin of safety) and the cash flow readings pick stocks that then beat the
// ASPI over 12 months? Point in time, once a year since 2013; the last three years are the held-out test. Measurement only.
import { useEffect, useState } from 'react'
import { api, type ValueStudy } from '../api'
import { useSession } from '../auth/session'
import { ErrorBox, Spinner } from './ui'

const pp = (v: number | null | undefined) => v == null ? '–' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(1)}`
const tone = (v: number | null | undefined) => v == null ? '' : v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : ''

export default function LabValue() {
  const admin = useSession().profile?.admin ?? true
  const [d, setD] = useState<{ result: ValueStudy | null; running: boolean; error: string | null } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [liquid, setLiquid] = useState(false)
  const load = () => api.valueStudy().then(setD).catch(e => setErr(String(e.message ?? e)))
  useEffect(() => { load() }, [])
  useEffect(() => {
    if (!d?.running) return
    const t = window.setInterval(load, 5000)
    return () => window.clearInterval(t)
  }, [d?.running])
  if (err) return <ErrorBox msg={err} />
  if (!d) return <Spinner />
  const r = d.result
  return (
    <div className="space-y-2">
      <section className="card">
        <div className="panel-title flex-wrap">
          <h3 className="flex-1">Do intrinsic value and cash flows pick the winners? <span className="font-normal normal-case text-muted">12 months after, against the ASPI</span></h3>
          <label className="flex items-center gap-1 text-[11px] normal-case text-muted"><input type="checkbox" checked={liquid} onChange={e => setLiquid(e.target.checked)} /> liquid stocks only</label>
          {admin && <button className="btn !py-0.5" disabled={d.running} onClick={() => api.runValueStudy().then(load)}>{d.running ? 'Running…' : 'Run again'}</button>}
        </div>
        {d.error && <p className="px-3 py-1 text-[12px] text-bear">{d.error}</p>}
        {!r ? <p className="p-3 text-muted">Not run yet (it runs with the nightly job, or press Run again).</p> : (
          <>
            <ul className="space-y-1 px-3 py-2 text-[12px]">{r.verdict.map(v => <li key={v}>{v}</li>)}</ul>
            <p className="px-3 pb-1 text-[11px] text-muted">{r.observations.toLocaleString()} company-years, {r.companies} companies, {r.years[0]}–{r.years[r.years.length - 1]}. Each 30 June the companies are split into five groups by the figure; the
              table shows each group's average return against the ASPI over the next 12 months, in percentage points. t is over the yearly top-minus-bottom spreads; 2 or more = probably not chance.</p>
            <div className="scroll-thin overflow-x-auto">
              <table className="bb-table num w-full text-[12px]">
                <thead><tr><th className="text-left">Figure</th><th className="text-right">Lowest / no</th><th className="text-right">Low</th><th className="text-right">Middle</th><th className="text-right">High</th>
                  <th className="text-right">Highest / yes</th><th className="text-right">Spread</th><th className="text-right">t</th><th className="text-right">Before</th><th className="text-right">Held-out</th><th className="text-right">Years up</th></tr></thead>
                <tbody>{Object.entries(r.tests).map(([k, t]) => {
                  const a = liquid ? t.liquid : t.all
                  const g = a.groups ?? []
                  const cells = g.length === 2 ? [g[0], null, null, null, g[1]] : g
                  return (
                    <tr key={k}>
                      <td className="text-left">{t.label}{a.held ? <b className="text-bull"> · held</b> : ''}</td>
                      {cells.map((c, i) => <td key={i} className={`text-right ${tone(c?.mean)}`}>{c ? pp(c.mean) : ''}</td>)}
                      {cells.length === 0 && <td colSpan={5} className="text-right text-muted">too few years</td>}
                      <td className={`text-right ${tone(a.spread)}`}>{pp(a.spread)}</td>
                      <td className={`text-right ${(a.t ?? 0) >= 2 ? 'font-semibold text-fg' : 'text-muted'}`}>{a.t ?? '–'}</td>
                      <td className={`text-right ${tone(a.early)}`}>{pp(a.early)}</td>
                      <td className={`text-right ${tone(a.held_out)}`}>{pp(a.held_out)}{a.held_out_years ? <span className="text-muted"> ({a.held_out_years[0]}–{a.held_out_years[a.held_out_years.length - 1]})</span> : ''}</td>
                      <td className="text-right text-muted">{a.hit_years != null ? `${a.hit_years} of ${a.years}` : '–'}</td>
                    </tr>
                  )
                })}</tbody>
              </table>
            </div>
            <ul className="list-disc space-y-0.5 px-7 py-2 text-[11px] text-muted">{r.caveats.map(c => <li key={c}>{c}</li>)}</ul>
          </>
        )}
      </section>
    </div>
  )
}
