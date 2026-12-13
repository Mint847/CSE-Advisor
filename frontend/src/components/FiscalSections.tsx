// Fiscal-year sections of the Fundamentals page (13 Dec 2026): the year so far against last year, the quarters laid out
// by fiscal year, records & streaks, and the net-margin trend. One fetch feeds all four; each has its own metric switch.
import { useEffect, useState, type ReactNode } from 'react'
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, type Fiscal, type FiscalMetric, type FiscalMetricView } from '../api'
import { cellBg, compareBars, METRIC_NAME, money, ordinal, pct, quartersNote, recordPeriod, statusWords, streakText, type Tone } from './fiscalView'
import { Ccy, Section, Stat } from './ui'

/** The fiscal view for a stock (null while loading or when the request fails: the sections then stay hidden). */
export function useFiscal(symbol: string): Fiscal | null {
  const [d, setD] = useState<Fiscal | null>(null)
  useEffect(() => {
    let live = true
    setD(null)
    api.fiscal(symbol).then(x => { if (live) setD(x) }).catch(() => {})
    return () => { live = false }
  }, [symbol])
  return d
}

const METRICS: FiscalMetric[] = ['net_income', 'revenue', 'eps']

// in the title bar on wider screens; on a phone the title bar has no room, so it sits at the top of the section instead
function MetricSwitch({ v, set, have, phone = false }: { v: FiscalMetric; set: (m: FiscalMetric) => void; have: Fiscal['metrics']; phone?: boolean }) {
  return (
    <span className={phone ? 'mb-2 flex gap-1 sm:hidden' : 'hidden gap-1 sm:flex'} role="group" aria-label="Figure shown">
      {METRICS.filter(m => have[m]).map(m => (
        <button key={m} className="btn !px-2 !py-0.5 text-xs" aria-pressed={v === m} onClick={() => set(m)}>{METRIC_NAME[m]}</button>
      ))}
    </span>
  )
}

function useMetric(d: Fiscal): [FiscalMetric, (m: FiscalMetric) => void, FiscalMetricView | undefined] {
  const [m, setM] = useState<FiscalMetric>('net_income')
  const pick = d.metrics[m] ? m : (METRICS.find(k => d.metrics[k]) ?? 'net_income')
  return [pick, setM, d.metrics[pick]]
}

const toneCls = (t: Tone) => t === 'bull' ? 'text-bull' : t === 'bear' ? 'text-bear' : t === 'warn' ? 'text-amber' : 'text-fg'
const signTone = (g: number | null | undefined): Tone => g == null ? undefined : g > 0 ? 'bull' : g < 0 ? 'bear' : undefined
/** TradingView's quarterly figures far off the annual report (e.g. MSL): said at the top of the year and grid sections. */
function Warning({ text }: { text?: string | null }) {
  if (!text) return null
  return <div className="mb-2 border border-amber px-2 py-1 text-xs text-amber" role="note" data-testid="fy-warning">⚠ {text}</div>
}

const restName = (done: number[]) => {
  const rest = [1, 2, 3, 4].filter(q => !done.includes(q))
  if (rest.length === 2 && rest[0] === 3) return 'H2'
  if (rest.length === 1) return `Q${rest[0]}`
  return rest.length ? `Q${rest[0]}-Q${rest[rest.length - 1]}` : ''
}

// ---------------------------------------------------------------- 1. the year so far
export function YearSoFarSection({ d, currency }: { d: Fiscal; currency: string }) {
  const [m, setM, mv] = useMetric(d)
  const p = mv?.progress
  const st = statusWords(p)
  const bars = mv && p ? compareBars(mv.grid, p) : null
  const qm = d.q_months
  return (
    <Section title={<>Year so far vs last year<Ccy c={currency} /></>} right={<MetricSwitch v={m} set={setM} have={d.metrics} />}>
      <MetricSwitch v={m} set={setM} have={d.metrics} phone />
      <Warning text={mv?.warning} />
      {!p ? <div className="text-sm text-muted">No fiscal year to compare yet.</div> : <>
        <div className={`mb-2 text-sm font-semibold ${toneCls(st.tone)}`} data-testid="fy-status">{st.text}</div>
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          <Stat label={`${p.fy} so far · ${p.span}`} value={money(p.ytd, m)} sub={`${p.quarters_done} of 4 quarters${p.gaps ? ' (one missing)' : ''}`} />
          <Stat label={`Same quarters ${p.last_fy ?? 'last year'}`} value={money(p.ly_same, m)}
                sub={p.change != null ? <span className={toneCls(signTone(p.change))}>{pct(p.change)} this year</span> : 'not comparable'} />
          <Stat label={`${p.last_fy ?? 'Last year'} full year`} value={money(p.ly_total, m)}
                sub={<>{p.of_last != null ? `${(p.of_last * 100).toFixed(0)}% of it reached` : p.ly_total != null && p.ly_total <= 0 ? 'a loss year' : '–'}
                  {p.ly_total_source && <span title={p.ly_total_source === 'annual' ? 'The audited figure from the annual report' : 'No annual-report figure yet: the four quarters added up'}>
                    {' · '}{p.ly_total_source === 'annual' ? 'annual report' : '4 quarters added'}</span>}</>} />
          {p.status === 'complete' ? (
            <Stat label="Full year change" value={pct(p.change)} tone={signTone(p.change)} />
          ) : p.status === 'beaten' ? (
            <Stat label="To beat last year" value="Already beaten" tone="bull" sub={`${4 - p.quarters_done} quarter${4 - p.quarters_done > 1 ? 's' : ''} to go`} />
          ) : (
            <Stat label={`${restName(p.done)} needs`} value={money(p.needs, m)}
                  sub={p.needs_vs_ly_rest != null ? `${pct(p.needs_vs_ly_rest - 1, 0)} on ${p.last_fy}'s ${restName(p.done)} (${money(p.ly_rest, m)})` : '–'} />
          )}
        </div>
        {bars && (
          <div className="mt-3" aria-label="This year's quarters stacked against last year's">
            {([[p.fy, bars.cur, 'var(--series-1)'], [p.last_fy!, bars.last, 'var(--series-2)']] as const).map(([fy, segs, col]) => (
              <div key={fy} className="mb-1.5 flex items-center gap-2">
                <div className="w-16 shrink-0 text-[11px] text-muted num">{fy}</div>
                <div className="relative h-6 flex-1 bg-panel-2">
                  {segs.map(s => (
                    <div key={s.q} className="absolute top-0 flex h-full items-center justify-center overflow-hidden text-[10px] font-semibold text-black"
                         style={{ left: `${s.left}%`, width: `calc(${s.width}% - 2px)`, background: col }}
                         title={`${fy} Q${s.q} (${qm[s.q - 1]}): ${money(s.value, m)}`}>{s.width > 7 ? s.label : ''}</div>
                  ))}
                  {bars.mark != null && <div className="absolute -top-1 -bottom-1 w-0.5 bg-amber" style={{ left: `calc(${bars.mark}% - 1px)` }} />}
                </div>
                <div className="w-20 shrink-0 text-right text-[11px] num">{money(segs === bars.last && bars.lastTotal != null ? bars.lastTotal : segs.reduce((a, s) => a + s.value, 0), m)}</div>
              </div>
            ))}
            <div className="ml-[4.5rem] text-[11px] text-muted"><span className="mr-1 inline-block h-2.5 w-0.5 bg-amber align-middle" />{p.last_fy}'s total{p.ly_total_source === 'annual' ? ', from the annual report' : ''}</div>
          </div>
        )}
        <ul className="mt-2 space-y-1 text-sm">
          {p.text.map((t, i) => <li key={i}>{t}</li>)}
        </ul>
        {(p.pace_seasonal != null || p.pace_simple != null) && p.status !== 'complete' && (
          <div className="mt-2 text-xs text-muted">
            Full-year pace <span className="text-amber">(estimate, not a forecast)</span>:
            {p.pace_seasonal != null && <> if the rest of the year splits like {p.last_fy}'s, <span className="text-fg num">{money(p.pace_seasonal, m)}</span>;</>}
            {p.pace_simple != null && <> the same per quarter as so far, <span className="text-fg num">{money(p.pace_simple, m)}</span>.</>}
          </div>
        )}
        {d.data_notes.length > 0 && (
          <div className="mt-2 border-t border-line pt-1.5 text-[11px] text-muted">
            {d.data_notes.map((n, i) => <div key={i}>≈ {n}</div>)}
          </div>
        )}
      </>}
    </Section>
  )
}

// ---------------------------------------------------------------- 2. the quarters by fiscal year
export function FiscalGridSection({ d, currency }: { d: Fiscal; currency: string }) {
  const [m, setM, mv] = useMetric(d)
  if (!mv) return null
  const g = mv.grid
  const rec = recordPeriod(g)
  return (
    <Section title={<>Quarters by fiscal year<Ccy c={currency} /></>} right={<MetricSwitch v={m} set={setM} have={d.metrics} />}>
      <MetricSwitch v={m} set={setM} have={d.metrics} phone />
      <Warning text={mv.warning} />
      <div className="overflow-x-auto">
        <table className="bb-table w-full" aria-label="Quarters by fiscal year">
          <thead>
            <tr>
              <th className="text-left">Year</th>
              {g.q_months.map((q, i) => <th key={q} className="text-right">Q{i + 1}<div className="text-[10px] font-normal text-muted">{q}</div></th>)}
              <th className="text-right">Full year</th>
            </tr>
          </thead>
          <tbody>
            {g.years.map(y => {
              const sofar = y.quarters.reduce((a, c) => a + (c?.value ?? 0), 0)
              const n = y.quarters.filter(Boolean).length
              const qn = quartersNote(y, m)
              return (
                <tr key={y.fy}>
                  <td className="whitespace-nowrap text-left num">{y.fy}</td>
                  {y.quarters.map((c, i) => (
                    <td key={i} className="text-right num" style={{ background: cellBg(c?.change), outline: c && c.period === rec ? '1px solid var(--amber)' : undefined, outlineOffset: -1 }}
                        title={c ? `${c.label}: ${money(c.value, m)}${c.change != null ? `, ${pct(c.change)} on the year before` : ''}${c.derived ? ' (worked out from EPS × shares)' : ''}${c.period === rec ? ' · the record quarter' : ''}` : 'not reported'}>
                      {c ? <>
                        <div className="whitespace-nowrap">{c.derived ? '≈' : ''}{money(c.value, m)}</div>
                        <div className="text-[10px] text-muted">{pct(c.change, 0)}</div>
                      </> : <span className="text-muted">–</span>}
                    </td>
                  ))}
                  <td className="text-right num" style={{ background: cellBg(y.change) }}
                      title={y.total == null ? undefined : y.total_source === 'annual'
                        ? `${y.fy}: ${money(y.total, m)} from the audited annual report${y.q_sum != null ? `; the four quarterly reports add up to ${money(y.q_sum, m)}` : ''}`
                        : `${y.fy}: the four quarters added up (no annual-report figure)`}>
                    {y.total != null ? <>
                      <div className="whitespace-nowrap font-semibold">{money(y.total, m)}</div>
                      <div className="text-[10px] text-muted">{pct(y.change, 0)}</div>
                      {qn && <div className="whitespace-nowrap text-[10px] text-amber">{qn}</div>}
                    </> : n > 0 ? <>
                      <div className="whitespace-nowrap text-muted">{money(sofar, m)}</div>
                      <div className="text-[10px] text-muted">{n} of 4 so far</div>
                    </> : <span className="text-muted">–</span>}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <div className="mt-2 text-[11px] text-muted">
        Shade: change on the same quarter a year before (<span className="text-bull">green up</span>, <span className="text-bear">red down</span>, under 5% unshaded; the % is under each figure).
        {rec && <> <span className="outline outline-1 outline-amber px-1">Outlined</span> = the highest quarter shown.</>}
        {' '}≈ = worked out from EPS × shares. Full year = the audited figure from the annual report where there is one, else the four quarters added up;
        {' '}<span className="text-amber">qtrs</span> = what the quarterly reports add up to, when that is 1% or more away from the annual report.
        {g.all_years > g.years.length && <> Showing the latest {g.years.length} of {g.all_years} years.</>}
      </div>
    </Section>
  )
}

// ---------------------------------------------------------------- 3. records and streaks
export function RecordsSection({ d, currency }: { d: Fiscal; currency: string }) {
  const [m, setM, mv] = useMetric(d)
  const r = mv?.records
  if (!r) return null
  const streak = streakText(r)
  const latestBadge = <span className="chip ml-1.5 bg-amber text-black">latest</span>
  const rows: [string, ReactNode, string?][] = [
    ['Record quarter', <>{money(r.record_quarter.value, m)} <span className="text-muted">{r.record_quarter.label}</span>{r.record_quarter.is_latest && latestBadge}</>],
    [`Best Q${r.best_same_quarter.fq}`, <>{money(r.best_same_quarter.value, m)} <span className="text-muted">{r.best_same_quarter.label}</span>{r.best_same_quarter.is_latest && latestBadge}</>,
      `the best of ${r.best_same_quarter.of} Q${r.best_same_quarter.fq}s`],
    ...(r.record_year ? [['Record fiscal year', <>{money(r.record_year.value, m)} <span className="text-muted">{r.record_year.fy}</span>{r.record_year.is_latest && latestBadge}</>] as [string, ReactNode]] : []),
    ['Latest quarter', <>{money(r.latest.value, m)} <span className="text-muted">{r.latest.label}</span></>, `${ordinal(r.latest.rank)} highest of ${r.latest.of}`],
    ['Streak', <span className={toneCls(streak.tone)}>{streak.text}</span>],
    ['Last 8 quarters', <>{r.grew_last8} of {r.last8_of} grew</>, 'on the same quarter a year before'],
  ]
  return (
    <Section title={<>Records &amp; streaks<Ccy c={currency} /></>} right={<MetricSwitch v={m} set={setM} have={d.metrics} />}>
      <MetricSwitch v={m} set={setM} have={d.metrics} phone />
      <dl className="space-y-1.5 text-sm">
        {rows.map(([k, v, sub]) => (
          <div key={k} className="flex flex-wrap items-baseline gap-x-2 border-b border-line pb-1.5 last:border-0">
            <dt className="label w-36 shrink-0">{k}</dt>
            <dd className="num">{v}{sub && <span className="ml-1.5 text-[11px] text-muted">{sub}</span>}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-2 text-[11px] text-muted">{r.quarters} quarters since {r.since}.</div>
    </Section>
  )
}

// ---------------------------------------------------------------- 4. the net-margin trend
export function MarginSection({ d }: { d: Fiscal }) {
  const mg = d.margins
  if (!mg) return null
  const pp = (v: number) => `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(1)} pts`
  const data = mg.points.map(p => ({ label: p.label, margin: Number(p.margin.toFixed(2)), derived: p.derived }))
  return (
    <Section title="Net margin trend">
      <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <Stat label={`Latest · ${mg.latest_label}`} value={`${mg.latest.toFixed(1)}%`} sub={<span className={toneCls(signTone(mg.vs_average_pp))}>{pp(mg.vs_average_pp)} vs average</span>} />
        <Stat label="Same quarter a year ago" value={mg.year_ago != null ? `${mg.year_ago.toFixed(1)}%` : '–'}
              sub={mg.year_ago != null ? <span className={toneCls(signTone(mg.latest - mg.year_ago))}>{pp(mg.latest - mg.year_ago)} since</span> : undefined} />
        <Stat label={`Average · ${mg.points.length} quarters`} value={`${mg.average.toFixed(1)}%`} />
        <Stat label="Best / worst" value={`${mg.best.margin.toFixed(1)}% / ${mg.worst.margin.toFixed(1)}%`} sub={`${mg.best.label} / ${mg.worst.label}`} />
      </div>
      <div className="mt-3 h-52" aria-label="Net margin per quarter">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 6, right: 12, left: 0, bottom: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
            <XAxis dataKey="label" tick={{ fill: 'var(--muted)', fontSize: 10 }} axisLine={false} tickLine={false} minTickGap={24} />
            <YAxis tickFormatter={v => `${v}%`} tick={{ fill: 'var(--muted)', fontSize: 11 }} axisLine={false} tickLine={false} width={44} domain={['auto', 'auto']} />
            <Tooltip formatter={(v, _n, item) => [`${Number(v).toFixed(1)}%${item?.payload?.derived ? ' (≈ profit from EPS × shares)' : ''}`, 'Net margin']}
                     contentStyle={{ background: 'var(--panel)', border: '1px solid var(--border)', borderRadius: 0, color: 'var(--text)', fontSize: 12 }}
                     cursor={{ stroke: 'var(--muted)', strokeDasharray: '3 3' }} />
            <ReferenceLine y={Number(mg.average.toFixed(2))} stroke="var(--amber)" strokeDasharray="4 4"
                           label={{ value: `avg ${mg.average.toFixed(1)}%`, position: 'insideTopRight', fill: 'var(--amber)', fontSize: 10 }} />
            <Line type="monotone" dataKey="margin" stroke="var(--series-1)" strokeWidth={2} dot={false} activeDot={{ r: 4 }} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <div className="mt-1 text-[11px] text-muted">
        Net profit ÷ revenue each quarter. The dashed line is the average over the quarters shown.
        {mg.note && <div className="mt-1 text-amber">{mg.note}</div>}
      </div>
    </Section>
  )
}
