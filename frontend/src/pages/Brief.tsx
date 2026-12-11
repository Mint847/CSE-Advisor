// BRIEF: the morning brief (built 08:30 Colombo on weekdays, a short version sent to the phone). Claude's summary first
// when AI is on (labelled), then the figures it was built from: the world overnight, the CSE, rates, your stocks, today.
import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ticker, type Brief as BR, type LlmStatus } from '../api'
import { useSession } from '../auth/session'
import { ErrorBox, Section, Spinner } from '../components/ui'

const pct = (v: number | null | undefined, nd = 1) => v == null ? '–' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(nd)}%`
const tone = (v: number | null | undefined) => v == null ? 'text-muted' : v >= 0 ? 'text-bull' : 'text-bear'
const colombo = (iso: string | null | undefined) => iso ? new Date(iso).toLocaleString('en-GB', { timeZone: 'Asia/Colombo', weekday: 'short', hour: '2-digit', minute: '2-digit' }) : '–'

export default function BriefPage() {
  const admin = useSession().profile?.admin ?? true
  const [day, setDay] = useState<string | undefined>(undefined)
  const [b, setB] = useState<BR | null | undefined>(undefined)
  const [llm, setLlm] = useState<LlmStatus | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => api.brief(day).then(x => { setB(x.brief); setLlm(x.llm); setErr(null) }).catch(e => setErr(String(e.message ?? e))), [day])
  useEffect(() => { load() }, [load])
  const build = async () => { setBusy(true); try { await api.briefRun(false); setDay(undefined); await load() } catch (e) { setErr(String((e as Error).message)) } finally { setBusy(false) } }
  if (err) return <div className="p-3"><ErrorBox msg={err} /></div>
  if (b === undefined) return <Spinner label="Reading the brief…" />
  const d = b?.data
  return (
    <div className="mx-auto max-w-[1200px] space-y-2 px-3 py-3">
      <section className="card">
        <div className="panel-title flex-wrap">
          <h1 className="flex-1">BRIEF · Morning brief {b && <span className="font-normal normal-case text-muted">{new Date(b.day + 'T00:00:00').toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' })} · built {colombo(b.built_at)}</span>}</h1>
          {b && b.days.length > 1 && <select className="input mr-2 !py-0 text-[11px]" aria-label="Day" value={b.day} onChange={e => setDay(e.target.value)}>{b.days.map(x => <option key={x} value={x}>{x}</option>)}</select>}
          {admin && <button className="btn !py-0.5" disabled={busy} onClick={build}>{busy ? 'Building…' : 'Build now'}</button>}
        </div>
        {!b ? <p className="p-3 text-[12px] text-muted">No brief yet: it is built at 08:30 Colombo time on weekdays{admin ? ', or press "Build now"' : ''}.</p> : (
          <div className="p-3">
            {b.ai_text ? (
              <div className="border border-line bg-panel-2 px-3 py-2">
                <div className="label mb-1">Summary · written by Claude from the figures below: check them</div>
                <p className="whitespace-pre-line text-[13px] leading-relaxed text-fg">{b.ai_text}</p>
              </div>
            ) : <p className="text-[12px] text-muted">No AI summary{b.ai_note ? `: ${b.ai_note.replace(/\.+$/, '')}` : ''}. The figures below are the brief.</p>}
          </div>
        )}
      </section>
      {d && <>
        <div className="grid gap-2 lg:grid-cols-2 [&>*]:min-w-0">
          <Section title="World overnight">
            <table className="bb-table num w-full text-[12px]"><tbody>{(d.world?.rows ?? []).map(r => (
              <tr key={r.code}><td className="text-left text-fg">{r.name}</td><td className="text-right">{r.value.toLocaleString(undefined, { maximumFractionDigits: 2 })}</td>
                <td className={`text-right ${tone(r.chg)}`}>{pct(r.chg)}</td><td className="text-right text-muted">{r.date}</td></tr>))}</tbody></table>
            {!!d.world?.moves.length && <ul className="mt-2 text-[12px]">{d.world.moves.map(m => <li key={m.symbol + m.date}><Link to={`/global/${encodeURIComponent(m.symbol)}`} className="text-amber hover:underline">{m.name}</Link> <span className={tone(m.pct)}>{pct(m.pct)}</span> <span className="text-muted">{m.date}</span></li>)}</ul>}
          </Section>
          <Section title="CSE and rates">
            {d.cse && <p className="text-[12px]">Last session {d.cse.date}: ASPI <b className="num">{d.cse.aspi.toLocaleString(undefined, { maximumFractionDigits: 0 })}</b> <span className={tone(d.cse.chg)}>{pct(d.cse.chg, 2)}</span>
              {d.cse.advancers != null && <span className="text-muted"> · {d.cse.advancers} up, {d.cse.decliners} down</span>}
              {d.cse.foreign_net != null && <span className="text-muted"> · foreign net <span className={tone(d.cse.foreign_net)}>{(d.cse.foreign_net / 1e6).toFixed(0)} mn</span></span>}</p>}
            {d.rates && <p className="mt-1 text-[12px]">Rates: <b>{d.rates.stance}</b>{d.rates.lean ? ` (${d.rates.lean})` : ''}; T-bills: {d.rates.bills}{d.rates.cpi != null ? `; CCPI ${d.rates.cpi.toFixed(1)}%` : ''}{d.rates.next_decision ? `; next decision ${d.rates.next_decision}` : ''}.
              {d.rates.auction && <span className="block text-muted">{d.rates.auction}</span>}</p>}
            {d.economy?.text && <p className="mt-1 text-[12px]">{d.economy.text} <Link to="/eco" className="text-amber hover:underline">ECO</Link></p>}
            {!!d.opens?.length && <p className="mt-2 text-[12px] text-muted">{d.opens.map(o => `${o.label} ${o.status === 'open' ? 'open' : `opens ${colombo(o.open_at)}`}`).join(' · ')}</p>}
          </Section>
        </div>
        <div className="grid gap-2 lg:grid-cols-2 [&>*]:min-w-0">
          <Section title="Your stocks">
            {d.mine && (d.mine.announcements.length + d.mine.headlines.length + d.mine.alerts.length) > 0 ? <ul className="space-y-1 text-[12px]">
              {d.mine.announcements.map((a, i) => <li key={'a' + i}><Link to={`/stock/${a.symbol}?tab=cn`} className="text-amber hover:underline">{ticker(a.symbol)}</Link> {a.title} <span className="text-muted">({a.category ?? 'announcement'})</span></li>)}
              {d.mine.headlines.map((h, i) => <li key={'h' + i}><span className="text-amber">{h.symbols.map(ticker).join(', ')}</span> {h.title} <span className="text-muted">{h.outlet}</span></li>)}
              {d.mine.alerts.slice(0, 6).map((a, i) => <li key={'x' + i} className="text-muted">🔔 {a.symbol ? `${ticker(a.symbol)}: ` : ''}{a.text}</li>)}
            </ul> : <p className="text-[12px] text-muted">Nothing new on your stocks since yesterday afternoon.</p>}
          </Section>
          <Section title="Today and yesterday">
            <ul className="space-y-1 text-[12px]">
              {d.today?.xd.map(x => <li key={'xd' + x.symbol}><b className="text-amber">{ticker(x.symbol)}</b> goes ex-dividend {x.xd} (LKR {x.dps}) · in {x.sessions} session{x.sessions === 1 ? '' : 's'}</li>)}
              {d.today?.paid.map(x => <li key={'pd' + x.symbol}><b className="text-amber">{ticker(x.symbol)}</b> pays its dividend today (LKR {x.dps})</li>)}
              {d.today?.results.map(x => <li key={'r' + x.symbol}><b className="text-amber">{ticker(x.symbol)}</b> results expected {x.expected}</li>)}
              {d.today?.rates.map(x => <li key={'rt' + x.kind}>{x.kind === 'decision' ? 'CBSL rate decision' : 'Inflation figures'} {x.date}</li>)}
              {d.yesterday?.dealings_mine.map((t, i) => <li key={'dm' + i}>👔 <b className="text-amber">{ticker(t.symbol)}</b> director {t.side === 'buy' ? 'bought' : 'sold'} {t.qty.toLocaleString()} @ {t.price}</li>)}
              {d.yesterday?.dealings.slice(0, 3).map((t, i) => <li key={'d' + i} className="text-muted">👔 {ticker(t.symbol)}: director {t.side === 'buy' ? 'bought' : 'sold'} LKR {(t.value / 1e6).toFixed(1)} mn</li>)}
              {d.yesterday?.crossings.slice(0, 3).map(c => <li key={'c' + c.symbol} className={c.mine ? '' : 'text-muted'}>🔀 {ticker(c.symbol)} crossing ≈ LKR {(c.value / 1e6).toFixed(1)} mn ({d.yesterday?.crossing_day})</li>)}
            </ul>
          </Section>
        </div>
      </>}
      <p className="px-1 text-[11px] text-muted">The brief is sent to your phone at 08:30 Colombo on weekdays (notifications, or Telegram). {llm && (llm.on ? `AI summary on (${llm.brief_model}); this month USD ${llm.spent_usd.toFixed(2)} of USD ${llm.cap_usd}.` : `AI summary off: ${llm.why_off}.`)} Not advice.</p>
    </div>
  )
}
