// Quant Lab › Earnings signal: does the EPS card's signal (results grade, valuation, move already made) predict the price after the
// results, on the CSE since 2018? The study's own words and caveats come from the server. Measurement only.
import { useEffect, useState } from 'react'
import { api, type EarningsStudy, type StudyRow, type StudyStats } from '../api'
import { useSession } from '../auth/session'
import { ErrorBox, Spinner } from './ui'

const p1 = (v: number | undefined) => v == null ? '–' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(1)}%`
const tone = (v: number | undefined) => v == null ? '' : v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : ''

function Cells({ s }: { s?: StudyStats }) {
  if (!s || s.mean == null) return <td colSpan={4} className="text-center text-[11px] text-muted">{s?.n ? `${s.n} events: too few` : '–'}</td>
  const strong = (s.t ?? 0) >= 2 && (s.first_half ?? -1) > 0 && (s.second_half ?? -1) > 0 && (s.net_mean ?? -1) > 0
  return (
    <>
      <td className="text-right text-muted">{s.n}</td>
      <td className={`text-right ${tone(s.mean)}`} title={`median ${p1(s.median)} · beat the ASPI ${Math.round((s.hit ?? 0) * 100)}% of the time · halves ${p1(s.first_half)} / ${p1(s.second_half)}`}>{p1(s.mean)}</td>
      <td className={`text-right ${tone(s.net_mean)}`}>{p1(s.net_mean)}</td>
      <td className={`text-right ${strong ? 'font-semibold text-fg' : 'text-muted'}`} title="t-statistic clustered by posting date: 2 or more = probably not chance">{s.t ?? '–'}</td>
    </>
  )
}

function Table({ title, rows, hs, note }: { title: string; rows: StudyRow[]; hs: number[]; note?: string }) {
  return (
    <section className="card">
      <div className="panel-title"><h3 className="flex-1">{title}</h3></div>
      <div className="scroll-thin overflow-x-auto">
        <table className="bb-table num w-full text-[12px]">
          <thead>
            <tr><th rowSpan={2}>Group</th>{hs.map(h => <th key={h} colSpan={4} className="border-l border-line text-center">{h} session{h > 1 ? 's' : ''}</th>)}</tr>
            <tr>{hs.map(h => [<th key={h + 'n'} className="border-l border-line text-right">n</th>, <th key={h + 'm'} className="text-right">vs ASPI</th>,
              <th key={h + 'c'} className="text-right">after costs</th>, <th key={h + 't'} className="text-right">t</th>])}</tr>
          </thead>
          <tbody>{rows.map(r => <tr key={r.group}><td className="whitespace-nowrap">{r.group}</td>{hs.map(h => <Cells key={h} s={r[`h${h}`] as StudyStats} />)}</tr>)}</tbody>
        </table>
      </div>
      {note && <p className="px-2 py-1 text-[11px] text-muted">{note}</p>}
    </section>
  )
}

export default function LabEarnings() {
  const admin = useSession().profile?.admin ?? false
  const [d, setD] = useState<{ result: EarningsStudy | null; running: boolean; progress: string | null; error: string | null } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    let live = true, timer: number | undefined
    const load = () => api.earningsStudy().then(x => { if (!live) return; setD(x); if (x.running) timer = window.setTimeout(load, 3000) }).catch(e => live && setErr(String(e.message ?? e)))
    load()
    return () => { live = false; window.clearTimeout(timer) }
  }, [])
  const start = async () => {
    try { await api.runEarningsStudy(); setD(x => x ? { ...x, running: true, progress: 'starting' } : x); window.setTimeout(() => api.earningsStudy().then(setD), 1500) }
    catch (e) { setErr(String((e as Error).message)) }
  }
  if (err) return <ErrorBox msg={err} />
  if (!d) return <Spinner />
  const r = d.result
  const hs = r?.horizons ?? [1, 5, 20, 60]
  return (
    <div className="space-y-3">
      <section className="card px-3 py-2 text-[12px]">
        <p>Does the earnings signal (the grade, valuation and reaction on each stock's EPS card) tell you anything about the price afterwards? Every quarterly result
          posted since 2018 is graded with the same rules, using only the quarters known by then. The return is measured from the first open the market could act on,
          against the ASPI, before and after the {r ? (r.round_trip_cost * 100).toFixed(2) : '2.64'}% round-trip cost.</p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {admin && <button className="btn" disabled={d.running} onClick={start}>{d.running ? `Running… ${d.progress ?? ''}` : r ? 'Run again' : 'Run the study'}</button>}
          {!admin && !r && <span className="text-muted">The study has not been run yet (an admin starts it).</span>}
          {r && <span className="text-muted">{r.events.toLocaleString()} results from {r.companies} companies, {r.from} to {r.to} · made {r.made.replace('T', ' ')}</span>}
          {d.error && <span className="text-bear" role="alert">{d.error}</span>}
        </div>
      </section>
      {r && (
        <>
          <section className="card px-3 py-2 text-[12px]" aria-label="What the study found">
            <div className="label mb-1">In plain words</div>
            <ul className="list-disc space-y-0.5 pl-5">{r.verdict.map(v => <li key={v}>{v}</li>)}</ul>
          </section>
          <Table title="The full signal: STRONG BEAT · CHEAP · not yet moved" hs={hs}
                 rows={[{ group: 'All stocks', ...r.top_signal }, { group: `Liquid only (≥ LKR ${(r.min_turnover / 1e6).toFixed(0)}M a day)`, ...r.top_signal_liquid }, { group: 'Every graded result', ...r.all }] as StudyRow[]}
                 note="vs ASPI = average return minus the ASPI's over the same days. t of 2 or more with both halves of the period positive and a positive after-cost figure (shown in bold) is the study's bar for 'held'." />
          <Table title="By results grade" rows={r.by_grade} hs={hs} />
          <Table title="By results grade, liquid stocks only" rows={r.by_grade_liquid} hs={hs} />
          <Table title="By valuation (forward P/E vs the sector median at the time)" rows={r.by_valuation} hs={hs} />
          <Table title="STRONG BEAT, by valuation" rows={r.strong_by_valuation} hs={hs} />
          <Table title="STRONG BEAT, by the move already made by the entry open" rows={r.strong_by_moved} hs={hs}
                 note="The gap from the last close before the results to the first open you could buy at." />
          <section className="card px-3 py-2 text-[11px] text-muted">
            <div className="label mb-1">Careful</div>
            <ul className="list-disc space-y-0.5 pl-5">{r.caveats.map(c => <li key={c}>{c}</li>)}</ul>
          </section>
        </>
      )}
    </div>
  )
}
