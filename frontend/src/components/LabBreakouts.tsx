// Quant Lab › Breakouts: does a daily close that breaks structure (BoS / CHoCH) or makes a new 52-week high / low lead
// anywhere, with and without a volume spike? And how the live breakout alerts have gone so far. Measurement only.
import { useEffect, useState } from 'react'
import { api, type BreakoutLive, type BreakoutStudy, type StudyCell } from '../api'
import { brkLook } from '../alerts/breakoutStyle'
import { useSession } from '../auth/session'
import { ErrorBox, Spinner } from './ui'

const pp = (v: number | null | undefined) => v == null ? '–' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(1)}%`
const tone = (v: number | null | undefined) => v == null ? '' : v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : ''
const NAME: Record<string, string> = { bos: 'BoS', choch: 'CHoCH', high_52w: 'New 52-week high', low_52w: 'New 52-week low' }
const STYLE_SHORT: Record<string, string> = { fractal: 'Original (3 bars each side)', tjr_close: 'TJR swings, any close', tjr: 'TJR swings + displacement' }

function Cell({ c }: { c: StudyCell }) {
  if (!c || c.n < 30) return <td className="text-right text-muted" colSpan={5}>{c?.n ?? 0} breaks: too few</td>
  return (<>
    <td className="text-right">{c.n}</td>
    <td className={`text-right ${tone(c.mean)}`}>{pp(c.mean)}</td>
    <td className={`text-right ${tone(c.net)}`}>{pp(c.net)}</td>
    <td className={`text-right ${(c.t ?? 0) >= 2 ? 'font-semibold text-fg' : 'text-muted'}`}>{c.t ?? '–'}</td>
    <td className="text-right text-muted">{pp(c.early)} / {pp(c.held_out)}</td>
  </>)
}

export default function LabBreakouts() {
  const admin = useSession().profile?.admin ?? true
  const [d, setD] = useState<{ result: (BreakoutStudy & { live: BreakoutLive }) | null; running: boolean; error: string | null; live: BreakoutLive } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [hz, setHz] = useState<'h5' | 'h20'>('h20')
  const load = () => api.breakoutStudy().then(setD).catch(e => setErr(String(e.message ?? e)))
  useEffect(() => { load() }, [])
  useEffect(() => {
    if (!d?.running) return
    const t = window.setInterval(load, 5000)
    return () => window.clearInterval(t)
  }, [d?.running])
  if (err) return <ErrorBox msg={err} />
  if (!d) return <Spinner />
  const r = d.result
  const live = d.live
  return (
    <div className="space-y-2">
      <section className="card">
        <div className="panel-title flex-wrap">
          <h3 className="flex-1">Do breaks with a volume spike lead anywhere? <span className="font-normal normal-case text-muted">daily closes since 2013, against the ASPI</span></h3>
          <span className="flex gap-1 text-[11px] normal-case">{(['h5', 'h20'] as const).map(h => (
            <button key={h} className="btn !py-0" aria-pressed={hz === h} onClick={() => setHz(h)}>{h === 'h5' ? '5 sessions' : '20 sessions'}</button>))}</span>
          {admin && <button className="btn !py-0.5" disabled={d.running} onClick={() => api.runBreakoutStudy().then(load)}>{d.running ? 'Running…' : 'Run again'}</button>}
        </div>
        {d.error && <p className="px-3 py-1 text-[12px] text-bear">{d.error}</p>}
        {!r ? <p className="p-3 text-muted">Not run yet (it runs weekly, or press Run again).</p> : (<>
          <ul className="space-y-1 px-3 py-2 text-[12px]">{r.verdict.map(v => <li key={v}>{v}</li>)}</ul>
          <p className="px-3 pb-1 text-[11px] text-muted">{r.breaks.toLocaleString()} breaks in {r.stocks} stocks, {r.from} to {r.to}. Return in the break's direction from the
            breaking close, minus the ASPI; "net" takes off a round trip's costs ({(r.round_trip_cost * 100).toFixed(2)}%). Before / since {r.held_out_from.slice(0, 4)} = the held-out split.</p>
          <div className="scroll-thin overflow-x-auto">
            <table className="bb-table num w-full text-[12px]">
              <thead><tr><th className="text-left">Break</th><th className="text-left">Volume</th><th className="text-right">n</th><th className="text-right">Mean</th>
                <th className="text-right">Net</th><th className="text-right">t</th><th className="text-right">Before / since</th></tr></thead>
              <tbody>{r.groups.map(g => {
                const look = brkLook('break', g.dir, g.kind)
                return (
                  <tr key={g.kind + g.dir + g.vol}>
                    <td className="text-left"><span style={{ color: look.color }}>{g.dir === 'up' ? '▲' : '▼'} {NAME[g.kind] ?? g.kind} {g.scenario === 'smc' ? (g.dir === 'up' ? 'up' : 'down') : ''}</span></td>
                    <td className={`text-left ${g.vol === '2x and over' ? 'font-semibold text-fg' : 'text-muted'}`}>{g.vol}</td>
                    <Cell c={g[hz]} />
                  </tr>
                )
              })}</tbody>
            </table>
          </div>
          <ul className="list-disc space-y-0.5 px-7 py-2 text-[11px] text-muted">{r.caveats.map(c => <li key={c}>{c}</li>)}</ul>
        </>)}
      </section>
      {r?.styles?.length ? (
        <section className="card">
          <div className="panel-title"><h3>Which BoS definition? <span className="font-normal normal-case text-muted">the same breaks under three rules, on 2× volume and over; the watcher uses {STYLE_SHORT[r.style ?? 'tjr'] ?? r.style}</span></h3></div>
          <ul className="space-y-1 px-3 py-2 text-[12px]">{(r.style_verdict ?? []).map(v => <li key={v}>{v}</li>)}</ul>
          <div className="scroll-thin overflow-x-auto">
            <table className="bb-table num w-full text-[12px]">
              <thead><tr><th className="text-left">Definition</th><th className="text-left">Break</th><th className="text-right">A stock a year</th><th className="text-right">n</th><th className="text-right">Mean</th>
                <th className="text-right">Net</th><th className="text-right">t</th><th className="text-right">Before / since</th></tr></thead>
              <tbody>{r.styles.map(x => {
                const look = brkLook('break', x.dir, x.kind)
                return (
                  <tr key={x.style + x.kind + x.dir} className={x.style === r.style ? 'font-semibold' : ''}>
                    <td className="text-left">{STYLE_SHORT[x.style] ?? x.style}</td>
                    <td className="text-left"><span style={{ color: look.color }}>{x.dir === 'up' ? '▲' : '▼'} {NAME[x.kind]} {x.dir}</span></td>
                    <td className="text-right text-muted">{x.per_stock_year.toFixed(1)}</td>
                    <Cell c={hz === 'h5' ? x.h5_vol2 : x.vol2} />
                  </tr>
                )
              })}</tbody>
            </table>
          </div>
          <p className="px-3 py-2 text-[11px] text-muted">Original: a swing is a high above the 3 days each side, and any close beyond breaks it. TJR swings: a swing sits
            where the candles turn colour. Displacement: the breaking candle's body is at least half its range. "A stock a year" counts breaks on any volume.</p>
        </section>) : null}
      <section className="card">
        <div className="panel-title"><h3>The live alerts so far <span className="font-normal normal-case text-muted">{live.total} sent; the move after them is filled in as sessions pass</span></h3></div>
        <div className="scroll-thin overflow-x-auto">
          <table className="bb-table num w-full text-[12px]">
            <thead><tr><th className="text-left">Stage</th><th className="text-right">Alerts</th><th className="text-right">Scored</th><th className="text-right">After 5 sessions</th>
              <th className="text-right">Went the right way</th><th className="text-right">After 20</th></tr></thead>
            <tbody>{live.stages.map(s => {
              const look = brkLook(s.stage, 'up')
              return (
                <tr key={s.stage}>
                  <td className="text-left"><span className="px-1 text-[10px] font-bold text-black" style={{ background: look.color }}>{look.icon} {look.word}</span></td>
                  <td className="text-right">{s.n}</td><td className="text-right text-muted">{s.n5}</td>
                  <td className={`text-right ${tone(s.r5)}`}>{pp(s.r5)}</td>
                  <td className="text-right">{s.hit5 == null ? '–' : `${Math.round(s.hit5 * 100)}%`}</td>
                  <td className={`text-right ${tone(s.r20)}`}>{pp(s.r20)}</td>
                </tr>
              )
            })}</tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
