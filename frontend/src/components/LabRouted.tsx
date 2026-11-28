// Quant Lab › Routed events: does the event layer's routing (rates, world shocks, laws) call the direction for the stocks it
// links, out of sample? Links come from the years before the split; only the events after it are tested. Measurement only.
import { useEffect, useState } from 'react'
import { api, type RoutedStudy } from '../api'
import { useSession } from '../auth/session'
import { ErrorBox, Spinner } from './ui'

const p = (v: number | null | undefined) => v == null ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(2)}%`
const tone = (v: number | null | undefined) => v == null ? '' : v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : ''

export default function LabRouted() {
  const admin = useSession().profile?.admin ?? true
  const [d, setD] = useState<{ result: RoutedStudy | null; running: boolean; error: string | null } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const load = () => api.routedStudy().then(setD).catch(e => setErr(String(e.message ?? e)))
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
          <h3 className="flex-1">Do routed events move the linked stocks the way the chart says? <span className="font-normal normal-case text-muted">held-out test</span></h3>
          {admin && <button className="btn !py-0.5" disabled={d.running} onClick={() => api.runRoutedStudy().then(load)}>{d.running ? 'Running…' : 'Run again'}</button>}
        </div>
        {d.error && <p className="px-3 py-1 text-[12px] text-bear">{d.error}</p>}
        {!r ? <p className="p-3 text-muted">Not run yet.</p> : (
          <>
            <p className="px-3 py-1.5 text-[12px] text-muted">Links measured {r.train[0]} to {r.train[1]}; tested on events {r.test[0]} to {r.test[1]} ({r.stocks} stocks).
              <b className="text-fg"> Signed move</b>: the move against the ASPI × the direction the routing called, so above zero = called right. t over event dates; 2 or more = probably not chance.</p>
            <div className="scroll-thin overflow-x-auto">
              <table className="bb-table num w-full text-[12px]">
                <thead><tr><th className="text-left">Events</th><th className="text-right">Sessions</th><th className="text-right">Events</th><th className="text-right">Stock-events</th>
                  <th className="text-right">Signed move</th><th className="text-right">Called right</th><th className="text-right">t</th><th className="text-right">Halves</th>
                  <th className="text-right">Linked move size</th><th className="text-right">Others' size</th></tr></thead>
                <tbody>{r.families.flatMap(f => Object.entries(f.horizons).map(([h, v], i) => (
                  <tr key={f.family + h}>
                    <td className="text-left">{i === 0 ? <>{f.label}{f.in_sample ? <span className="text-warn"> (in sample)</span> : ''}{f.linked_stocks != null ? <span className="text-muted"> · {f.linked_stocks} linked stocks</span> : ''}</> : ''}</td>
                    <td className="text-right">{h}</td><td className="text-right">{v.linked.events ?? 0}</td><td className="text-right">{v.linked.n}</td>
                    <td className={`text-right ${tone(v.linked.mean)}`}>{p(v.linked.mean)}</td>
                    <td className="text-right">{v.linked.hit != null ? `${Math.round(v.linked.hit * 100)}%` : '–'}</td>
                    <td className={`text-right ${(v.linked.t ?? 0) >= 2 ? 'font-semibold text-fg' : 'text-muted'}`}>{v.linked.t ?? '–'}</td>
                    <td className="text-right text-muted">{p(v.linked.first_half)} / {p(v.linked.second_half)}</td>
                    <td className="text-right">{v.linked_abs != null ? `${v.linked_abs.toFixed(2)}%` : '–'}</td>
                    <td className="text-right text-muted">{v.others_abs != null ? `${v.others_abs.toFixed(2)}%` : '–'}</td>
                  </tr>
                )))}</tbody>
              </table>
            </div>
            <ul className="list-disc space-y-0.5 px-7 py-2 text-[11px] text-muted">{r.caveats.map(c => <li key={c}>{c}</li>)}</ul>
          </>
        )}
      </section>
    </div>
  )
}
