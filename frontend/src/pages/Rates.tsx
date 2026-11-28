// RATE: Sri Lanka interest rates. The stance and outlook (what the T-bills price, inflation against CBSL's target, the
// next decision), shares vs T-bills, the CBSL policy rate and its decisions, T-bill auction yields and demand, government
// bond yields (dealer quotes, twice a day), the yield curve, rate-sensitive stocks, monthly credit / money / reserves,
// and what the CSE did after past decisions. Display only: no engine uses it.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, ticker, type Curve, type Rates as R, type RatesWatch, type RateEventRow, type StudyCell } from '../api'
import { useSession } from '../auth/session'
import { COMPARE_COLORS, COMPARE_MAIN } from '../chart/PriceChart'
import { when } from '../components/Inbox'
import { ErrorBox, Section, Spinner, Stat } from '../components/ui'
import { AuctionsSection, MonthlySection, OutlookSection, SensitivitySection, StanceStat, VsBillsSection } from '../components/RatesSections'

const pc = (v: number | null | undefined, nd = 2) => v == null || !Number.isFinite(v) ? '–' : `${v.toFixed(nd)}%`
export const bp = (v: number | null | undefined) => v == null || !Number.isFinite(v) ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(0)} bp`
const bpTone = (v: number | null | undefined) => v == null || v === 0 ? 'text-muted' : v > 0 ? 'text-bear' : 'text-bull'   // rates up = tighter
const ret = (v: number | null | undefined) => v == null || !Number.isFinite(v) ? '–' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`
const retTone = (v: number | null | undefined) => v == null ? 'text-muted' : v >= 0 ? 'text-bull' : 'text-bear'
const KIND_WORD: Record<string, string> = { decision: 'Rate decision', cpi: 'CCPI inflation', ncpi: 'NCPI inflation', gdp: 'GDP growth', crr: 'Reserve ratio' }
const RANGES: [number, string][] = [[1, '1Y'], [2, '2Y'], [5, '5Y']]

/** Several dated series on one % axis: joined on dates, gaps left as gaps (a step line for the policy rate). */
function RateChart({ lines, height = 260 }: { lines: { key: string; label: string; color: string; pts: [string, number][]; step?: boolean; dash?: boolean }[]; height?: number }) {
  const data = useMemo(() => {
    const m = new Map<string, Record<string, number | string>>()
    for (const l of lines) for (const [d, v] of l.pts) m.set(d, { ...(m.get(d) ?? { d }), [l.key]: v })
    return [...m.values()].sort((a, b) => String(a.d).localeCompare(String(b.d)))
  }, [lines])
  const shown = lines.filter(l => l.pts.length > 0)
  if (!shown.length) return <p className="p-3 text-[12px] text-muted">No figures yet: they fill in from the next reports.</p>
  return (
    <figure>
      <figcaption className="flex flex-wrap gap-x-3 px-1 pb-1 text-[11px]">
        {shown.map(l => (
          <span key={l.key} className="flex items-center gap-1">
            <svg width="16" height="8" aria-hidden="true"><line x1="0" x2="16" y1="4" y2="4" stroke={l.color} strokeWidth="2" strokeDasharray={l.dash ? '4 3' : undefined} /></svg>
            <span className="text-fg">{l.label}</span><span className="num text-muted">{pc(l.pts.at(-1)?.[1])}</span>
          </span>
        ))}
      </figcaption>
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 6, right: 8, bottom: 0, left: -12 }}>
            <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
            <XAxis dataKey="d" tick={{ fontSize: 10, fill: 'var(--muted)' }} minTickGap={40} tickFormatter={(d: string) => d.slice(0, 7)} />
            <YAxis tick={{ fontSize: 10, fill: 'var(--muted)' }} domain={['auto', 'auto']} tickFormatter={(v: number) => `${v}%`} width={48} />
            <Tooltip contentStyle={{ background: 'var(--panel)', border: '1px solid var(--line)', fontSize: 11 }} labelStyle={{ color: 'var(--text)' }}
                     formatter={(v, n) => [pc(Number(v)), lines.find(l => l.key === n)?.label ?? String(n)]} />
            {shown.map(l => <Line key={l.key} dataKey={l.key} name={l.key} stroke={l.color} strokeWidth={2} dot={false} connectNulls
                                  type={l.step ? 'stepAfter' : 'monotone'} strokeDasharray={l.dash ? '5 4' : undefined} isAnimationActive={false} />)}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}

/** Yield against years to maturity: today's quoted bonds, and the curve a week / a month / the day before the decision. */
function CurveChart({ curves }: { curves: R['curves'] }) {
  const sets: { key: string; label: string; c: Curve | null | undefined; color: string; dash?: boolean }[] = [
    { key: 'now', label: 'Now', c: curves.now, color: COMPARE_MAIN },
    { key: 'week', label: 'A week ago', c: curves.week, color: COMPARE_COLORS[0], dash: true },
    { key: 'month', label: 'A month ago', c: curves.month, color: COMPARE_COLORS[1], dash: true },
    { key: 'decision', label: 'Day before the last decision', c: curves.decision, color: COMPARE_COLORS[2], dash: true },
  ]
  const shown = sets.filter(x => x.c && x.c.points.length > 1 && (x.key === 'now' || x.c.date !== curves.now?.date))
  if (!curves.now) return <p className="p-3 text-[12px] text-muted">No bond quotes yet.</p>
  const xs = shown.flatMap(x => x.c!.points.map(p => p.years))
  const lo = Math.floor(Math.min(...xs)), hi = Math.ceil(Math.max(...xs))
  return (
    <figure>
      <figcaption className="flex flex-wrap gap-x-3 px-1 pb-1 text-[11px]">
        {shown.map(x => (
          <span key={x.key} className="flex items-center gap-1">
            <svg width="16" height="8" aria-hidden="true"><line x1="0" x2="16" y1="4" y2="4" stroke={x.color} strokeWidth="2" strokeDasharray={x.dash ? '4 3' : undefined} /></svg>
            <span className="text-fg">{x.label}</span><span className="text-muted">{x.c!.date} {x.c!.session}</span>
          </span>
        ))}
      </figcaption>
      <div className="h-[240px]">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart margin={{ top: 6, right: 8, bottom: 0, left: -12 }}>
            <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
            <XAxis type="number" dataKey="years" domain={[lo, hi]} tick={{ fontSize: 10, fill: 'var(--muted)' }} tickFormatter={(v: number) => `${v}y`} allowDuplicatedCategory={false} />
            <YAxis tick={{ fontSize: 10, fill: 'var(--muted)' }} domain={['auto', 'auto']} tickFormatter={(v: number) => `${v}%`} width={48} />
            <Tooltip contentStyle={{ background: 'var(--panel)', border: '1px solid var(--line)', fontSize: 11 }}
                     labelFormatter={(v) => `${Number(v).toFixed(1)} years to maturity`} formatter={(v, n) => [pc(Number(v)), sets.find(x => x.key === n)?.label ?? String(n)]} />
            {shown.map(x => <Line key={x.key} data={x.c!.points} dataKey="mid" name={x.key} stroke={x.color} strokeWidth={2} isAnimationActive={false}
                                  strokeDasharray={x.dash ? '5 4' : undefined} dot={x.key === 'now' ? { r: 4, fill: x.color, stroke: 'var(--panel)', strokeWidth: 2 } : false} />)}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}

function Cell({ c, nd = 1 }: { c: StudyCell | undefined; nd?: number }) {
  if (!c || !c.n) return <td className="text-right text-muted">–</td>
  return <td className="text-right num" title={`n = ${c.n}, mean ${ret(c.mean)}, rose ${((c.up ?? 0) * 100).toFixed(0)}% of the time${c.few ? ' (too few to rely on)' : ''}`}>
    <span className={retTone(c.median)}>{c.median == null ? '–' : `${c.median >= 0 ? '+' : ''}${(c.median * 100).toFixed(nd)}%`}</span>
    <span className={`ml-1 text-[10px] ${c.few ? 'text-warn' : 'text-muted'}`}>n{c.n}</span></td>
}

function Study({ st }: { st: R['study'] }) {
  if (!st) return <p className="text-[12px] text-muted">The study runs once the history is loaded (a few minutes after the app starts).</p>
  const idents = Object.keys(st.series).filter(k => st.by_kind.hike[k])
  return (
    <div className="space-y-2">
      <div className="scroll-thin overflow-x-auto">
        <table className="bb-table w-full text-[12px]" aria-label="Median change after past decisions">
          <thead><tr><th className="text-left">After a…</th><th className="text-left">Index</th>{st.horizons.map(h => <th key={h} className="text-right">{h} session{h > 1 ? 's' : ''}</th>)}</tr></thead>
          <tbody>
            {(['hike', 'cut', 'hold'] as const).flatMap(k => idents.map((id, i) => (
              <tr key={k + id} className={i === 0 ? 'border-t border-line' : ''}>
                <td className="text-left">{i === 0 ? <b className={k === 'hike' ? 'text-bear' : k === 'cut' ? 'text-bull' : 'text-fg'}>{k.toUpperCase()} <span className="font-normal text-muted">({st.counts[k] ?? 0})</span></b> : ''}</td>
                <td className="text-left text-muted">{st.series[id]}</td>
                {st.horizons.map(h => <Cell key={h} c={st.by_kind[k][id]?.[String(h)]} />)}
              </tr>
            )))}
          </tbody>
        </table>
      </div>
      <p className="text-[11px] text-muted">Median change from the close before each decision (policy history since {st.since ?? '?'}; ASPI prices from {st.available['^ASPI']?.[0] ?? '?'}).
        {st.available['sector:BNK'] ? ` Sector indices from ${st.available['sector:BNK'][0]}.` : ' Sector indices (banks, finance, insurance, property) are added as the app’s own daily sector history grows: TradingView does not give their history.'} n = how many decisions; amber = fewer than 5, too few to rely on. A record of what followed, not a forecast.</p>
    </div>
  )
}

const colomboTime = (utc: string | null | undefined) => utc
  ? new Date(utc.endsWith('Z') ? utc : utc + 'Z').toLocaleTimeString('en-GB', { timeZone: 'Asia/Colombo', hour: '2-digit', minute: '2-digit' }) : '–'
const minsAgo = (utc: string | null | undefined) => utc ? (Date.now() - new Date(utc.endsWith('Z') ? utc : utc + 'Z').getTime()) / 60000 : Infinity

/** The watcher: is it reading, how often, and what is due today. */
function WatchStrip({ w }: { w: RatesWatch }) {
  const errs = Object.entries(w.errors ?? {})
  const fresh = minsAgo(w.last.feed) <= Math.max(20, w.feed_every_minutes * 3)
  const state = errs.length ? 'bad' : !w.in_hours ? 'rest' : fresh ? 'ok' : 'late'
  const dot = state === 'ok' ? 'bg-bull' : state === 'rest' ? 'bg-muted' : 'bg-bear'
  const name: Record<string, string> = { feed: 'EconomyNext', calendar: "TradingView's calendar" }
  return (
    <div className="space-y-1 border-t border-line px-3 py-1.5 text-[12px]" aria-label="Rates watcher">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-muted">
        <span className="flex items-center gap-1.5"><span className={`inline-block h-2 w-2 rounded-full ${dot}`} />
          <b className="text-fg">{state === 'ok' ? 'Watching' : state === 'rest' ? 'Resting' : state === 'late' ? 'Behind' : 'Source failing'}</b></span>
        <span>news every {w.feed_every_minutes} min, {w.hours} Colombo{w.weekends ? ', every day' : ', Mon-Fri'}</span>
        <span>last read <b className="text-fg">{colomboTime(w.last.feed)}</b></span>
        <span>calendar <b className="text-fg">{colomboTime(w.last.calendar)}</b></span>
        <span>alerts reach Telegram the moment a decision, an inflation figure or a big auction move is read</span>
      </div>
      {w.due.map(d => (
        <div key={d.id} className="text-amber"><b>Due {d.date}:</b> {d.label}. Checking every {w.release_every_minutes} min (news and calendar) until it is out; if nothing has come by its usual time you get an alert saying so.</div>
      ))}
      {errs.map(([k, e]) => (
        <div key={k} className="text-bear">{name[k] ?? k} has failed since {colomboTime(e.since)} ({e.error}). Rate news may be late until it recovers; you get one alert if this lasts.</div>
      ))}
    </div>
  )
}

export default function Rates() {
  const admin = useSession().profile?.admin ?? true
  const [years, setYears] = useState(2)
  const [d, setD] = useState<R | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => api.rates(years).then(x => { setD(x); setErr(null) }).catch(e => setErr(String(e.message ?? e))), [years])
  useEffect(() => {                                                    // every minute, and at once when the tab comes back
    load()
    const t = window.setInterval(() => { if (document.visibilityState === 'visible') load() }, 60_000)
    const vis = () => { if (document.visibilityState === 'visible') load() }
    document.addEventListener('visibilitychange', vis)
    return () => { window.clearInterval(t); document.removeEventListener('visibilitychange', vis) }
  }, [load])
  if (err) return <div className="p-3"><ErrorBox msg={err} /></div>
  if (!d) return <Spinner label="Reading the rates…" />
  const c = d.charts, ld = d.last_decision, nd = d.next_decision
  const opr = c.lk_opr ?? []
  return (
    <div className="mx-auto max-w-[1700px] space-y-2 px-3 py-3">
      <section className="card">
        <div className="panel-title flex-wrap">
          <h1 className="flex-1">RATE · Sri Lanka rates <span className="font-normal normal-case text-muted">policy rate, T-bills, bonds, inflation</span></h1>
          {admin && <button className="btn !py-0.5" disabled={busy} onClick={async () => { setBusy(true); try { await api.ratesRefresh(); await load() } finally { setBusy(false) } }}>{busy ? 'Reading…' : 'Update now'}</button>}
        </div>
        <div className="grid grid-cols-2 gap-2 p-2 sm:grid-cols-4 xl:grid-cols-7">
          <StanceStat o={d.outlook} />
          <Stat label="Policy rate (OPR)" value={pc(d.opr?.value)} tone={ld?.change_bp ? (ld.change_bp > 0 ? 'bear' : 'bull') : undefined}
                sub={ld ? `${ld.verb ?? ''} ${ld.change_bp ? bp(ld.change_bp) : ''} on ${ld.date}${ld.surprise_bp ? ' · a surprise' : ld.forecast != null ? ' · as expected' : ''}` : undefined} />
          <Stat label="Next decision" value={nd ? nd.date : 'not scheduled yet'} sub={nd ? `in ${nd.days} days${nd.forecast != null ? ` · consensus ${pc(nd.forecast)}` : ''}` : 'appears once CBSL publishes it'} />
          <Stat label="12-month T-bill" value={pc(d.table.find(r => r.code === 'lk_tb12m')?.value)} sub={`week ${bp(d.table.find(r => r.code === 'lk_tb12m')?.w1)}`} />
          <Stat label="5-year bond" value={pc(d.table.find(r => r.code === 'lk_y5')?.value)} sub={`since the decision ${bp(d.table.find(r => r.code === 'lk_y5')?.since_decision)}`} />
          <Stat label="CCPI inflation" value={pc(d.cpi?.value, 1)} sub={d.cpi?.real_rate != null ? `real policy rate ${d.cpi.real_rate >= 0 ? '+' : ''}${d.cpi.real_rate.toFixed(2)}%` : undefined} />
          <Stat label="USD / LKR" value={d.usdlkr ? d.usdlkr.value.toFixed(2) : '–'} sub={d.usdlkr?.as_of} />
        </div>
        {ld?.text && <p className="border-t border-line px-3 py-1.5 text-[12px]"><b className="text-amber">Last decision:</b> {ld.text}.</p>}
        {d.watch && <WatchStrip w={d.watch} />}
      </section>

      <OutlookSection d={d} />
      <VsBillsSection v={d.vs_bills} />

      <div className="grid gap-2 lg:grid-cols-2 [&>*]:min-w-0">
        <Section title={<>Yields over time <span className="font-normal normal-case text-muted">in % a year</span></>}
          right={<span className="flex gap-1 pr-2" role="radiogroup" aria-label="Range">{RANGES.map(([y, l]) => <button key={y} role="radio" aria-checked={years === y} className="btn !py-0 text-[11px]" onClick={() => setYears(y)}>{l}</button>)}</span>}>
          <div className="space-y-3">
            <RateChart lines={[{ key: 'lk_opr', label: 'Policy rate', color: COMPARE_MAIN, pts: opr, step: true, dash: true },
                               { key: 'lk_tb3m', label: '3-month bill', color: COMPARE_COLORS[0], pts: c.lk_tb3m ?? [] },
                               { key: 'lk_tb6m', label: '6-month bill', color: COMPARE_COLORS[1], pts: c.lk_tb6m ?? [] },
                               { key: 'lk_tb12m', label: '12-month bill', color: COMPARE_COLORS[2], pts: c.lk_tb12m ?? [] }]} />
            <RateChart lines={[{ key: 'lk_opr', label: 'Policy rate', color: COMPARE_MAIN, pts: opr, step: true, dash: true },
                               { key: 'lk_y5', label: '5-year bond', color: COMPARE_COLORS[0], pts: c.lk_y5 ?? [] },
                               { key: 'lk_y7', label: '7-year bond', color: COMPARE_COLORS[1], pts: c.lk_y7 ?? [] }]} />
          </div>
        </Section>
        <Section title={<>Yield curve <span className="font-normal normal-case text-muted">government bonds quoted by dealers, % a year</span></>}>
          <CurveChart curves={d.curves} />
          {d.curves.now && (
            <details className="mt-2 text-[12px]"><summary className="cursor-pointer text-muted">Today's quoted bonds ({d.curves.now.points.length})</summary>
              <div className="scroll-thin overflow-x-auto"><table className="bb-table num mt-1 w-full">
                <thead><tr><th className="text-left">Matures</th><th className="text-right">Years</th><th className="text-right">Bid / ask</th><th className="text-right">Change</th></tr></thead>
                <tbody>{d.curves.now.points.map(p => <tr key={p.maturity}><td className="text-left">{p.maturity}</td><td className="text-right">{p.years.toFixed(1)}</td>
                  <td className="text-right">{p.bid.toFixed(2)} / {p.ask.toFixed(2)}%</td><td className={`text-right ${bpTone(p.prev_mid == null ? null : (p.mid - p.prev_mid) * 100)}`}>{p.prev_mid == null ? '–' : bp((p.mid - p.prev_mid) * 100)}</td></tr>)}</tbody>
              </table></div>
            </details>
          )}
        </Section>
      </div>

      <Section title={<>Changes <span className="font-normal normal-case text-muted">in basis points (1 bp = 0.01%); higher yields = tighter money</span></>}>
        <div className="scroll-thin overflow-x-auto">
          <table className="bb-table num w-full text-[12px]">
            <thead><tr><th className="text-left">Rate</th><th className="text-right">Now</th><th className="text-right">As at</th><th className="text-right">1 day</th><th className="text-right">1 week</th><th className="text-right">1 month</th><th className="text-right">Since the decision</th></tr></thead>
            <tbody>{d.table.map(r => (
              <tr key={r.code}><td className="text-left">{r.label}</td><td className="text-right"><b className="text-fg">{pc(r.value)}</b></td><td className="text-right text-muted">{r.as_of}</td>
                {([r.d1, r.w1, r.m1, r.since_decision] as (number | null)[]).map((v, i) => <td key={i} className={`text-right ${bpTone(v)}`}>{bp(v)}</td>)}</tr>
            ))}</tbody>
          </table>
        </div>
      </Section>

      <SensitivitySection st={d.sensitivity} admin={admin} onRun={async () => { await api.rateSensitivityRun(); window.setTimeout(load, 15_000) }} />

      <div className="grid gap-2 lg:grid-cols-2 [&>*]:min-w-0">
        <AuctionsSection a={d.auctions} />
        <MonthlySection m={d.monthly} />
      </div>

      <div className="grid gap-2 lg:grid-cols-2 [&>*]:min-w-0">
        <Section title="What the market did after past decisions"><Study st={d.study} /></Section>
        <Section title={<>Your stocks since the last decision <span className="font-normal normal-case text-muted">{ld?.date ?? ''}</span></>}>
          {d.mine_since_decision.length === 0 ? <p className="text-[12px] text-muted">None of your stocks has traded since then, or you follow none yet.</p> : (
            <div className="flex flex-wrap gap-1.5 text-[12px]">{d.mine_since_decision.map(m => (
              <Link key={m.symbol} to={`/stock/${m.symbol}`} className="chip border border-line bg-panel-2 !normal-case"><b className="text-amber">{ticker(m.symbol)}</b>&nbsp;<span className={`num ${retTone(m.change)}`}>{ret(m.change)}</span></Link>
            ))}</div>
          )}
        </Section>
      </div>

      <div className="grid gap-2 lg:grid-cols-2 [&>*]:min-w-0">
        <Section title="Policy rate since 2003">
          <RateChart height={200} lines={[{ key: 'p', label: 'Policy rate', color: '#ffa028', pts: d.policy_all, step: true }]} />
          <div className="scroll-thin mt-2 max-h-[220px] overflow-y-auto">
            <table className="bb-table w-full text-[12px]">
              <thead><tr><th className="text-left">Decision</th><th className="text-right">Rate</th><th className="text-right">Change</th><th className="text-right">Consensus</th></tr></thead>
              <tbody>{d.decisions.map(e => (
                <tr key={e.id}><td className="text-left num">{e.date}</td><td className="text-right num">{pc(e.actual)}</td>
                  <td className={`text-right num ${bpTone(e.change_bp)}`}>{e.change_bp ? bp(e.change_bp) : 'hold'}</td>
                  <td className="text-right num">{e.forecast == null ? '–' : <>{pc(e.forecast)}{e.surprise_bp ? <span className="ml-1 text-warn">surprise</span> : ''}</>}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </Section>
        <Section title="Coming up and latest releases">
          <ul className="space-y-1 text-[12px]">
            {d.upcoming.map((e: RateEventRow) => <li key={e.id}><b className="num text-fg">{e.date}</b> <span className="text-amber">{KIND_WORD[e.kind] ?? e.title}</span>
              <span className="text-muted"> · in {e.days} day{e.days === 1 ? '' : 's'}{e.previous != null ? ` · previous ${e.previous}%` : ''}{e.forecast != null ? ` · forecast ${e.forecast}%` : ''}</span></li>)}
            {d.upcoming.length === 0 && <li className="text-muted">Nothing scheduled in the next months yet.</li>}
          </ul>
          <ul className="mt-2 space-y-1 border-t border-line pt-2 text-[12px]">
            {d.releases.map(e => <li key={e.id}><span className="num text-muted">{e.date}</span> {KIND_WORD[e.kind] ?? e.title} <b className="num text-fg">{e.actual}%</b>
              <span className="text-muted"> (previous {e.previous ?? '–'}%)</span></li>)}
          </ul>
          <div className="mt-2 border-t border-line pt-2">
            <div className="label mb-1">Rate headlines</div>
            <ul className="space-y-1 text-[12px]">{d.headlines.map(h => <li key={h.link} className="truncate"><a href={h.link} target="_blank" rel="noreferrer noopener" className="hover:text-amber hover:underline" title={h.title}>{h.title}</a> <span className="text-[10px] text-muted">{h.outlet} · {h.published?.slice(5, 16).replace('T', ' ')}</span></li>)}</ul>
          </div>
        </Section>
      </div>
      <p className="px-1 text-[11px] text-muted">Policy rate and calendar from TradingView (decision history since 2003, consensus forecasts); T-bill auction yields and bond quotes from EconomyNext's market reports (dealer quotes, twice each trading day), read {d.sources.feed ? when(d.sources.feed + 'Z') : 'not yet'}. CBSL's own website refuses automated requests, so it is not used. Bond yields at 5 and 7 years are interpolated on each day's quoted bonds (no 10-year bond is quoted). Auction amounts from the same weekly reports; lending rate, credit, M2 and reserves are CBSL's monthly figures via TradingView. The stance, the bill pricing and the shares-vs-T-bills gap are rules of thumb (thresholds in settings rates.signals). Rising yields mean tighter money: usually a headwind for share prices and borrowers, mixed for banks. Not advice.</p>
    </div>
  )
}
