// RATE: the newer sections. Outlook (stance and its reasons, what the T-bills price, inflation against CBSL's target,
// the next decision), shares vs T-bills, rate-sensitive stocks, T-bill auction demand, and the monthly credit / money /
// reserves cards. Rules of thumb and records of the past, not forecasts; display only (no engine uses any of it).
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { ticker, type RateSensRow, type Rates, type RatesAuctions, type RatesMonthly, type RatesMonthlyCard, type RatesOutlook, type RatesSensitivity, type RatesVsBills } from '../api'
import { COMPARE_COLORS, COMPARE_MAIN } from '../chart/PriceChart'
import { betaText, byChance, gaugePos, sortSens, type SensKey } from '../rates/rateRules.ts'
import { Section } from './ui'

const pc = (v: number | null | undefined, nd = 2) => v == null || !Number.isFinite(v) ? '–' : `${v.toFixed(nd)}%`
const pp = (v: number | null | undefined) => v == null || !Number.isFinite(v) ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(1)} pp`
const ret = (v: number | null | undefined) => v == null || !Number.isFinite(v) ? '–' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`
const retTone = (v: number | null | undefined) => v == null ? 'text-muted' : v >= 0 ? 'text-bull' : 'text-bear'
const TIP = { contentStyle: { background: 'var(--panel)', border: '1px solid var(--line)', fontSize: 11 }, labelStyle: { color: 'var(--text)' } }
const AX = { fontSize: 10, fill: 'var(--muted)' }
export const STANCE_TONE: Record<string, string> = { Tightening: 'text-bear', Easing: 'text-bull', 'On hold': 'text-fg' }
const VERDICT_TONE: Record<string, string> = { hike: 'text-bear', cut: 'text-bull', none: 'text-fg', unknown: 'text-muted' }
const SIGN = (s: number) => s > 0 ? <span className="text-bear" aria-label="tighter">▲</span> : s < 0 ? <span className="text-bull" aria-label="easier">▼</span> : <span className="text-muted" aria-label="neutral">●</span>

function Key({ items }: { items: { label: string; color: string; dash?: boolean; value?: string }[] }) {
  return (
    <figcaption className="flex flex-wrap gap-x-3 px-1 pb-1 text-[11px]">
      {items.map(l => (
        <span key={l.label} className="flex items-center gap-1">
          <svg width="16" height="8" aria-hidden="true"><line x1="0" x2="16" y1="4" y2="4" stroke={l.color} strokeWidth="2" strokeDasharray={l.dash ? '4 3' : undefined} /></svg>
          <span className="text-fg">{l.label}</span>{l.value && <span className="num text-muted">{l.value}</span>}
        </span>
      ))}
    </figcaption>
  )
}

/** The header tile: Tightening / Easing / On hold. */
export function StanceStat({ o }: { o: RatesOutlook | null | undefined }) {
  const st = o?.stance
  return (
    <div className="border border-line bg-panel px-2.5 py-1.5">
      <div className="label">Stance</div>
      <div className={`text-[15px] font-semibold ${st ? STANCE_TONE[st.label] : 'text-muted'}`}>{st?.label ?? '–'}</div>
      <div className="text-[11px] text-muted">{st ? (st.lean ?? `from ${st.parts.length} signals`) : 'not enough figures yet'}</div>
    </div>
  )
}

// ---------------------------------------------------------------- outlook
function Gauge({ excess, th }: { excess: number | null | undefined; th: number }) {
  const pos = gaugePos(excess), lo = gaugePos(-th) ?? 30, hi = gaugePos(th) ?? 70
  return (
    <div className="mt-1.5">
      <div className="relative h-3 w-full bg-panel-2" role="img"
           aria-label={excess == null ? 'Not enough auctions to compare' : `${excess.toFixed(0)} basis points from the usual spread; ±${th} marks a priced move`}>
        <div className="absolute inset-y-0 left-0 bg-bull/20" style={{ width: `${lo}%` }} />
        <div className="absolute inset-y-0 right-0 bg-bear/20" style={{ width: `${100 - hi}%` }} />
        <div className="absolute inset-y-0 w-px bg-muted/60" style={{ left: '50%' }} />
        {pos != null && <div className="absolute -top-0.5 h-4 w-1 bg-amber" style={{ left: `calc(${pos}% - 2px)` }} />}
      </div>
      <div className="mt-0.5 grid grid-cols-3 text-[10px] text-muted"><span>pricing a cut</span><span className="text-center">usual spread</span><span className="text-right">pricing a hike</span></div>
      <div className="grid grid-cols-3 text-[10px] text-muted num"><span>−100 bp</span><span className="text-center">0</span><span className="text-right">+100 bp</span></div>
    </div>
  )
}

function SpreadChart({ o }: { o: RatesOutlook }) {
  const leg = o.pricing.m12
  if (!leg || leg.history.length < 3) return null
  const data = leg.history.map(([d, v]) => ({ d, v }))
  const th = o.pricing.threshold_bp
  return (
    <figure className="mt-2">
      <Key items={[{ label: '12-month T-bill minus the policy rate', color: COMPARE_COLORS[0], value: `${leg.spread_bp.toFixed(0)} bp` },
                   { label: `usual ± ${th} bp`, color: 'var(--muted)', dash: true }]} />
      <div className="h-[130px]">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: -14 }}>
            <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
            <XAxis dataKey="d" tick={AX} minTickGap={40} tickFormatter={(d: string) => d.slice(2, 7)} />
            <YAxis tick={AX} width={44} domain={['auto', 'auto']} tickFormatter={(v: number) => `${v}`} />
            {leg.usual_bp != null && <ReferenceArea y1={leg.usual_bp - th} y2={leg.usual_bp + th} fill="var(--muted)" fillOpacity={0.1} />}
            {leg.usual_bp != null && <ReferenceLine y={leg.usual_bp} stroke="var(--muted)" strokeDasharray="4 3" />}
            <Tooltip {...TIP} formatter={(v) => [`${Number(v).toFixed(0)} bp`, 'spread']} />
            <Line dataKey="v" stroke={COMPARE_COLORS[0]} strokeWidth={2} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}

function InflationChart({ o, opr }: { o: RatesOutlook; opr: [string, number][] }) {
  const inf = o.inflation
  const data = useMemo(() => {
    if (!inf) return []
    const first = inf.history[0]?.[0] ?? ''
    const m = new Map<string, { d: string; cpi?: number; opr?: number }>()
    for (const [d, v] of inf.history) m.set(d, { ...(m.get(d) ?? { d }), cpi: v })
    for (const [d, v] of opr) if (d >= first) m.set(d, { ...(m.get(d) ?? { d }), opr: v })
    return [...m.values()].sort((a, b) => a.d.localeCompare(b.d))
  }, [inf, opr])
  if (!inf || data.length < 3) return null
  return (
    <figure className="mt-1">
      <Key items={[{ label: 'CCPI inflation', color: COMPARE_COLORS[1], value: pc(inf.value, 1) }, { label: 'Policy rate', color: COMPARE_MAIN, dash: true, value: pc(inf.opr) },
                   { label: `${inf.target}% target, ${inf.target - inf.band}–${inf.target + inf.band}% band`, color: 'var(--bull)', dash: true }]} />
      <div className="h-[150px]">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: -14 }}>
            <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
            <XAxis dataKey="d" tick={AX} minTickGap={40} tickFormatter={(d: string) => d.slice(2, 7)} />
            <YAxis tick={AX} width={44} domain={[0, 'auto']} tickFormatter={(v: number) => `${v}%`} />
            <ReferenceArea y1={inf.target - inf.band} y2={inf.target + inf.band} fill="var(--bull)" fillOpacity={0.08} />
            <ReferenceLine y={inf.target} stroke="var(--bull)" strokeOpacity={0.6} strokeDasharray="4 3" />
            <Tooltip {...TIP} formatter={(v, n) => [pc(Number(v), n === 'cpi' ? 1 : 2), n === 'cpi' ? 'CCPI inflation' : 'Policy rate']} />
            <Line dataKey="opr" type="stepAfter" stroke={COMPARE_MAIN} strokeWidth={2} strokeDasharray="5 4" dot={false} connectNulls isAnimationActive={false} />
            <Line dataKey="cpi" stroke={COMPARE_COLORS[1]} strokeWidth={2} dot={{ r: 2.5, fill: COMPARE_COLORS[1], stroke: 'var(--panel)', strokeWidth: 1 }} connectNulls isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}

export function OutlookSection({ d }: { d: Rates }) {
  const o = d.outlook
  if (!o) return null
  const st = o.stance, pr = o.pricing, inf = o.inflation, pv = o.preview
  return (
    <Section title={<>Outlook <span className="font-normal normal-case text-muted">where rates look to be heading · rules of thumb, not CBSL guidance</span></>}>
      <div className="grid gap-4 lg:grid-cols-3 [&>*]:min-w-0">
        <div>
          <div className="label">Stance</div>
          <div className="flex items-baseline gap-2"><b className={`text-[20px] ${STANCE_TONE[st.label]}`}>{st.label}</b>{st.lean && <span className="text-[12px] text-muted">{st.lean}</span>}</div>
          <ul className="mt-1 space-y-1 text-[12px]">
            {st.parts.map(p => <li key={p.factor} className="flex gap-1.5"><span className="w-3 shrink-0 text-center">{SIGN(p.sign)}</span>
              <span><span className="text-muted">{p.factor}:</span> {p.text}</span></li>)}
          </ul>
          <p className="mt-1.5 text-[11px] text-muted">▲ points to tighter money, ▼ to easier. Two or more the same way make the stance; otherwise "On hold".</p>
          {st.history && <p className="mt-1.5 border-t border-line pt-1.5 text-[12px]"><span className="text-amber">What followed before: </span>{st.history.text}</p>}
        </div>
        <div>
          <div className="label">What the T-bills price</div>
          <b className={`text-[15px] ${VERDICT_TONE[pr.verdict]}`}>{pr.words}</b>
          <Gauge excess={pr.m12?.excess_bp} th={pr.threshold_bp} />
          <p className="mt-1.5 text-[11px] text-muted">{pr.text}</p>
          <SpreadChart o={o} />
        </div>
        <div>
          <div className="label">Inflation vs CBSL's target</div>
          {inf ? <>
            <div className="flex flex-wrap items-baseline gap-x-3"><b className={`num text-[15px] ${inf.zone === 'inside' ? 'text-fg' : 'text-amber'}`}>CCPI {pc(inf.value, 1)}</b>
              <span className="text-[12px] text-muted">real policy rate <b className={`num ${inf.real_rate != null && inf.real_rate < 0 ? 'text-bear' : 'text-fg'}`}>{inf.real_rate == null ? '–' : `${inf.real_rate >= 0 ? '+' : ''}${inf.real_rate.toFixed(2)}%`}</b></span></div>
            <InflationChart o={o} opr={d.charts.lk_opr ?? []} />
            <p className="mt-1 text-[11px] text-muted">{inf.text}</p>
          </> : <p className="text-[12px] text-muted">No inflation figures stored yet.</p>}
        </div>
      </div>
      {pv && (
        <p className="mt-3 border-t border-line pt-2 text-[12px]"><b className="text-amber">Next decision {pv.date}</b> <span className="text-muted">(in {pv.days} day{pv.days === 1 ? '' : 's'}{pv.forecast != null ? `, consensus ${pc(pv.forecast)}` : ''}{pv.now != null ? `, now ${pc(pv.now)}` : ''}):</span> {pv.text}</p>
      )}
    </Section>
  )
}

// ---------------------------------------------------------------- shares vs T-bills
function Tile({ label, value, sub, tone = 'text-fg' }: { label: string; value: string; sub?: string; tone?: string }) {
  return <div className="border border-line bg-panel-2 px-2 py-1.5"><div className="label">{label}</div><b className={`num text-[15px] ${tone}`}>{value}</b>{sub && <div className="text-[11px] text-muted">{sub}</div>}</div>
}

function AspiAndBills({ v }: { v: RatesVsBills }) {
  const data = useMemo(() => {
    const m = new Map<string, Record<string, number | string>>()
    for (const [d, x] of v.aspi) m.set(d, { ...(m.get(d) ?? { d }), aspi: x })
    for (const [code, pts] of Object.entries(v.bills)) for (const [d, x] of pts) m.set(d, { ...(m.get(d) ?? { d }), [code]: x })
    return [...m.values()].sort((a, b) => String(a.d).localeCompare(String(b.d)))
  }, [v])
  if (data.length < 5) return <p className="text-[12px] text-muted">No ASPI or T-bill history yet.</p>
  const last = (code: string) => { const p = v.bills[code]; return p?.length ? pc(p[p.length - 1][1]) : undefined }
  return (
    <div>
      <figure>
        <Key items={[{ label: 'ASPI (index points)', color: COMPARE_MAIN, value: v.aspi.length ? Math.round(v.aspi[v.aspi.length - 1][1]).toLocaleString() : undefined }]} />
        <div className="h-[150px]">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} syncId="rates-vs-bills" margin={{ top: 4, right: 8, bottom: 0, left: -4 }}>
              <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
              <XAxis dataKey="d" hide />
              <YAxis tick={AX} width={52} domain={['auto', 'auto']} tickFormatter={(x: number) => `${Math.round(x / 1000)}k`} />
              <Tooltip {...TIP} formatter={(x) => [Math.round(Number(x)).toLocaleString(), 'ASPI']} />
              <Line dataKey="aspi" stroke={COMPARE_MAIN} strokeWidth={2} dot={false} connectNulls isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </figure>
      <figure className="mt-1">
        <Key items={[{ label: '12-month T-bill', color: COMPARE_COLORS[2], value: last('lk_tb12m') }, { label: '3-month T-bill', color: COMPARE_COLORS[0], value: last('lk_tbill_3m') }]} />
        <div className="h-[130px]">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} syncId="rates-vs-bills" margin={{ top: 4, right: 8, bottom: 0, left: -4 }}>
              <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
              <XAxis dataKey="d" tick={AX} minTickGap={40} tickFormatter={(d: string) => d.slice(0, 7)} />
              <YAxis tick={AX} width={52} domain={['auto', 'auto']} tickFormatter={(x: number) => `${x}%`} />
              <Tooltip {...TIP} formatter={(x, n) => [pc(Number(x)), n === 'lk_tb12m' ? '12-month T-bill' : '3-month T-bill']} />
              <Line dataKey="lk_tb12m" stroke={COMPARE_COLORS[2]} strokeWidth={2} dot={false} connectNulls isAnimationActive={false} />
              <Line dataKey="lk_tbill_3m" stroke={COMPARE_COLORS[0]} strokeWidth={2} dot={false} connectNulls isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </figure>
      <p className="text-[11px] text-muted">Two charts on one date axis (hover either): the index in points, the bills in % a year.</p>
    </div>
  )
}

export function VsBillsSection({ v }: { v: RatesVsBills | null | undefined }) {
  if (!v) return null
  const n = v.now, p = v.portfolio
  const taxNote = v.tbill_tax_pct ? `after ${v.tbill_tax_pct}% tax` : 'tax-free for individuals'
  return (
    <Section title={<>Shares vs T-bills <span className="font-normal normal-case text-muted">what each pays a year</span></>}>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)] [&>*]:min-w-0">
        <div>
          {n ? (
            <div className="grid grid-cols-2 gap-1.5">
              <Tile label="CSE earnings yield" value={pc(n.earnings_yield)} sub={`1 ÷ market P/E ${n.pe.toFixed(1)}`} />
              <Tile label={`${v.bill_label ?? '12-month'} T-bill`} value={pc(n.bill_net)} sub={taxNote} />
              <Tile label="Yield gap" value={pp(n.gap_pp)} tone={n.gap_pp > 0 ? 'text-bull' : n.gap_pp < 0 ? 'text-bear' : 'text-fg'}
                    sub={n.gap_pp >= 0 ? 'shares pay more' : 'T-bills pay more'} />
              <Tile label={`Dividend yield (after ${v.dividend_tax_pct}% tax)`} value={pc(n.dividend_yield_net)} sub={`vs T-bill ${pp(n.dy_gap_pp)}`} />
            </div>
          ) : <p className="text-[12px] text-muted">Needs the CSE's market P/E and a stored T-bill yield.</p>}
          {v.text && <p className="mt-2 text-[12px]">{v.text}</p>}
          {p && (
            <p className="mt-2 border-t border-line pt-2 text-[12px]"><b className="text-amber">Your portfolio:</b> dividends of the last 12 months come to <b className="num">{pc(p.yield)}</b> a year on today's value
              ({pc(p.dividend_net)} after tax){p.vs_bill_pp != null ? <>, <span className={p.vs_bill_pp >= 0 ? 'text-bull' : 'text-bear'}>{pp(p.vs_bill_pp)}</span> against the T-bill</> : ''}{p.blr != null ? `; banks lend at about ${pc(p.blr)}` : ''}.
              {p.stocks.length > 0 && <span className="text-muted"> Highest: {p.stocks.slice(0, 3).map(x => `${ticker(x.symbol)} ${pc(x.yield, 1)}`).join(', ')}.</span>}</p>
          )}
          {v.history.length >= 5 ? (
            <figure className="mt-2">
              <Key items={[{ label: 'Yield gap (earnings yield − T-bill)', color: COMPARE_COLORS[0], value: pp(v.history[v.history.length - 1][1]) }]} />
              <div className="h-[110px]">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={v.history.map(([d, g]) => ({ d, g }))} margin={{ top: 4, right: 8, bottom: 0, left: -14 }}>
                    <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
                    <XAxis dataKey="d" tick={AX} minTickGap={40} tickFormatter={(d: string) => d.slice(5)} />
                    <YAxis tick={AX} width={44} domain={['auto', 'auto']} tickFormatter={(x: number) => `${x}`} />
                    <ReferenceLine y={0} stroke="var(--muted)" />
                    <Tooltip {...TIP} formatter={(x) => [pp(Number(x)), 'gap']} />
                    <Line dataKey="g" stroke={COMPARE_COLORS[0]} strokeWidth={2} dot={false} isAnimationActive={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </figure>
          ) : <p className="mt-2 text-[11px] text-muted">The gap's history builds up from 2 Nov 2026, when the app began storing the CSE's market P/E ({v.history.length} day{v.history.length === 1 ? '' : 's'} so far).</p>}
          <p className="mt-2 text-[11px] text-muted">Shares usually need to earn more than risk-free T-bills to draw buyers; when T-bills pay more, money tends to favour them. Earnings yield = 1 ÷ P/E ({v.pe_source ?? '?'}, {v.pe_date ?? '?'}); T-bill {v.bill_date ?? ''}. Tax rates are settings (rates.signals).</p>
        </div>
        <AspiAndBills v={v} />
      </div>
    </Section>
  )
}

// ---------------------------------------------------------------- auctions
export function AuctionsSection({ a }: { a: RatesAuctions | null | undefined }) {
  if (!a) return null
  const rows = a.rows.filter(r => r.ratio != null).map(r => ({ ...r, pct: Math.round((r.ratio ?? 0) * 1000) / 10 }))
  const af = a.after
  const tenor = (r: typeof a.rows[number], t: string) => {
    const x = r.tenors[t]
    if (!x || x.yield == null) return <td className="text-right text-muted">–</td>
    return <td className="text-right">{x.yield.toFixed(2)}%{x.change_bp ? <span className={`ml-1 text-[10px] ${x.change_bp > 0 ? 'text-bear' : 'text-bull'}`}>{x.change_bp > 0 ? '+' : ''}{x.change_bp}</span> : ''}</td>
  }
  return (
    <Section title={<>T-bill auctions <span className="font-normal normal-case text-muted">demand each week: sold ÷ offered, LKR billion</span></>}>
      {a.text && <p className="mb-2 text-[12px]">{a.text}</p>}
      {rows.length > 1 ? (
        <figure>
          <figcaption className="flex flex-wrap gap-x-3 px-1 pb-1 text-[11px]">
            <span className="flex items-center gap-1"><span className="inline-block h-2.5 w-2.5" style={{ background: COMPARE_COLORS[0] }} /><span className="text-fg">sold ÷ offered</span></span>
            <span className="flex items-center gap-1"><span className="inline-block h-2.5 w-2.5 bg-bear" /><span className="text-fg">weak (under {a.weak_pct}%)</span></span>
            <span className="text-muted">line: 100% = all sold</span>
          </figcaption>
          <div className="h-[170px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={rows} margin={{ top: 6, right: 8, bottom: 0, left: -14 }}>
                <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
                <XAxis dataKey="date" tick={AX} minTickGap={24} tickFormatter={(d: string) => d.slice(5)} />
                <YAxis tick={AX} width={44} domain={[0, (max: number) => Math.max(120, Math.ceil(max / 10) * 10)]} tickFormatter={(x: number) => `${x}%`} />
                <ReferenceLine y={100} stroke="var(--muted)" />
                <ReferenceLine y={a.weak_pct} stroke="var(--bear)" strokeDasharray="4 3" strokeOpacity={0.7} />
                <Tooltip {...TIP} cursor={{ fill: 'var(--muted)', fillOpacity: 0.1 }}
                         formatter={(_x, _n, item) => { const r = item.payload as (typeof rows)[number]; return [`${r.sold?.toFixed(1)} of ${r.offered?.toFixed(0)} bn (${r.pct}%)`, 'sold'] }} />
                <Bar dataKey="pct" radius={[3, 3, 0, 0]} isAnimationActive={false}>
                  {rows.map(r => <Cell key={r.date} fill={(r.ratio ?? 1) * 100 < a.weak_pct ? 'var(--bear)' : COMPARE_COLORS[0]} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </figure>
      ) : <p className="text-[12px] text-muted">The amounts fill in as the weekly auction reports are read (the past year is read once).</p>}
      {a.rows.length > 0 && (
        <div className="scroll-thin mt-2 overflow-x-auto">
          <table className="bb-table num w-full text-[12px]" aria-label="Recent T-bill auctions">
            <thead><tr><th className="text-left">Auction</th><th className="text-right">Offered</th><th className="text-right">Sold</th><th className="text-right">Sold %</th><th className="text-right">3M</th><th className="text-right">6M</th><th className="text-right">12M</th></tr></thead>
            <tbody>{[...a.rows].reverse().slice(0, 8).map(r => (
              <tr key={r.date}><td className="text-left">{r.date}</td><td className="text-right">{r.offered?.toFixed(0) ?? '–'}</td><td className="text-right">{r.sold?.toFixed(1) ?? '–'}</td>
                <td className={`text-right ${r.ratio != null && r.ratio * 100 < a.weak_pct ? 'text-bear' : ''}`}>{r.ratio == null ? '–' : `${(r.ratio * 100).toFixed(0)}%`}</td>
                {tenor(r, '3')}{tenor(r, '6')}{tenor(r, '12')}</tr>
            ))}</tbody>
          </table>
        </div>
      )}
      <p className="mt-2 text-[11px] text-muted">
        {af.weak.n > 0 ? <>After weak auctions ({af.weak.n}), the 12-month yield moved a median {af.weak.median_bp?.toFixed(0)} bp by the next auction; after the others ({af.normal.n}), {af.normal.median_bp?.toFixed(0)} bp.{af.weak.n < 5 ? ' Too few weak auctions to rely on yet.' : ''} </> : ''}
        Yields: the auction's weighted average, with the change on the week before in bp (small figures). Source: EconomyNext's weekly report of the Public Debt Management Office results.
      </p>
    </Section>
  )
}

// ---------------------------------------------------------------- monthly credit, money, reserves
function Spark({ pts }: { pts: [string, number][] }) {
  if (pts.length < 2) return null
  const w = 120, h = 26, ys = pts.map(p => p[1]), lo = Math.min(...ys), hi = Math.max(...ys), rng = hi - lo || 1
  const line = ys.map((y, i) => `${(i / (ys.length - 1)) * w},${h - 2 - ((y - lo) / rng) * (h - 4)}`).join(' ')
  return <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true"><polyline points={line} fill="none" stroke={COMPARE_COLORS[0]} strokeWidth="1.5" strokeLinejoin="round" /></svg>
}

function MonthCard({ c }: { c: RatesMonthlyCard | null }) {
  if (!c) return null
  const unit = c.unit === '%' || c.unit === '% a year'
  const val = unit ? `${c.value.toFixed(2)}%` : `${c.value.toFixed(2)} bn`
  const ch = c.change_3m == null ? '' : unit ? `${c.change_3m > 0 ? '+' : ''}${c.change_3m.toFixed(2)} pp in 3 months` : `${c.change_3m > 0 ? '+' : ''}${c.change_3m.toFixed(2)} bn in 3 months`
  return (
    <div className="min-w-0 border border-line bg-panel-2 px-2 py-1.5">
      <div className="label truncate" title={c.label}>{c.label}</div>
      <div className="flex items-baseline gap-1.5"><b className="num text-[15px] text-fg">{val}</b>{c.unit === 'USD bn' && <span className="text-[10px] text-muted">USD</span>}</div>
      <div className="text-[11px] text-muted">{c.date.slice(0, 7)}{ch ? ` · ${ch}` : ''}</div>
      <Spark pts={c.points} />
      <div className="text-[10px] text-muted">{c.what}</div>
    </div>
  )
}

export function MonthlySection({ m }: { m: RatesMonthly | null | undefined }) {
  if (!m || !(m.blr || m.psc || m.m2 || m.fer)) return null
  return (
    <Section title={<>Credit, money and reserves <span className="font-normal normal-case text-muted">monthly</span></>}>
      <div className="grid grid-cols-2 gap-1.5">
        <MonthCard c={m.blr} /><MonthCard c={m.psc} /><MonthCard c={m.m2} /><MonthCard c={m.fer} />
      </div>
      {m.notes.map(n => <p key={n} className="mt-2 text-[12px]"><span className="text-amber">Note: </span>{n}</p>)}
      <p className="mt-2 text-[11px] text-muted">CBSL's monthly figures via TradingView's economics data (they come out 4-8 weeks after the month). Credit and M2 shown as growth over a year.</p>
    </Section>
  )
}

// ---------------------------------------------------------------- rate-sensitive stocks
const WHO: Record<string, string> = { yours: 'Yours', bank: 'Bank', finance: 'Finance co.' }
const COLS: [SensKey, string, string][] = [['symbol', 'Stock', 'text-left'], ['beta', 'Move per +1 pp', 'text-right'], ['t', 'Clear?', 'text-right'],
  ['de', 'Debt / equity', 'text-right'], ['hike', 'After hikes', 'text-right'], ['cut', 'After cuts', 'text-right']]

export function SensitivitySection({ st, admin, onRun }: { st: RatesSensitivity | null | undefined; admin: boolean; onRun: () => void }) {
  const [key, setKey] = useState<SensKey>('default')
  const [asc, setAsc] = useState(true)
  const [who, setWho] = useState<'all' | 'yours' | 'bank' | 'finance'>('all')
  const rows = useMemo(() => st ? sortSens(st.rows.filter(r => who === 'all' || r.why === who), key, asc) : [], [st, who, key, asc])
  const sortBy = (k: SensKey) => { if (k === key) setAsc(!asc); else { setKey(k); setAsc(k === 'symbol' || k === 'beta') } }
  const clear = st?.rows.filter(r => r.clear).length ?? 0
  const after = (r: RateSensRow, k: 'hike' | 'cut') => {
    const c = r.after?.[k]
    if (!c || !c.n || c.median == null) return <td className="text-right text-muted">–</td>
    return <td className="text-right"><span className={retTone(c.median)}>{ret(c.median)}</span><span className={`ml-1 text-[10px] ${c.n < 5 ? 'text-warn' : 'text-muted'}`}>n{c.n}</span></td>
  }
  return (
    <Section title={<>Rate-sensitive stocks <span className="font-normal normal-case text-muted">how each moved when T-bill yields rose</span></>}
      right={<span className="flex flex-wrap gap-1 pr-2" role="radiogroup" aria-label="Which stocks">
        {(['all', 'yours', 'bank', 'finance'] as const).map(w => <button key={w} role="radio" aria-checked={who === w} className="btn !py-0 text-[11px]" onClick={() => setWho(w)}>{w === 'all' ? 'All' : WHO[w]}</button>)}
        {admin && <button className="btn !py-0 text-[11px]" onClick={onRun} title="Re-run the table now (it runs after each evening analysis)">Run</button>}
      </span>}>
      {!st ? <p className="text-[12px] text-muted">The table is built after the evening run (or a few minutes after the app starts).</p> : <>
        <p className="mb-2 text-[12px]"><b className="text-amber">{clear}</b> of {st.rows.length} stocks show a clear link (|t| ≥ 2); about {byChance(st.rows.length)} would by chance alone, so treat single names with care.
          {st.market && <> The ASPI itself: {st.market.words} ({betaText(st.market)} per +1 pp).</>}</p>
        <div className="scroll-thin overflow-x-auto">
          <table className="bb-table num w-full text-[12px]" aria-label="Rate-sensitive stocks">
            <thead><tr>
              {COLS.map(([k, label, cls]) => (
                <th key={k} className={cls} aria-sort={key === k ? (asc ? 'ascending' : 'descending') : 'none'}>
                  <button className="hover:text-amber" onClick={() => sortBy(k)}>{label}{key === k ? (asc ? ' ▲' : ' ▼') : ''}</button></th>
              ))}
              <th className="text-left">Group</th><th className="text-left">In words</th>
            </tr></thead>
            <tbody>{rows.map(r => (
              <tr key={r.symbol} className={r.clear ? '' : 'text-muted'}>
                <td className="text-left"><Link to={`/stock/${r.symbol}`} className="text-amber hover:underline" title={r.name ?? undefined}>{ticker(r.symbol)}</Link></td>
                <td className={`text-right ${r.clear ? (r.beta! < 0 ? 'text-bear' : 'text-bull') : ''}`}>{betaText(r)}</td>
                <td className="text-right">{r.t == null ? '–' : <>{r.clear ? <b className="text-fg">yes</b> : 'no'}<span className="ml-1 text-[10px] text-muted">t {r.t.toFixed(1)}</span></>}</td>
                <td className="text-right">{r.debt_to_equity == null ? '–' : r.debt_to_equity.toFixed(2)}</td>
                {after(r, 'hike')}{after(r, 'cut')}
                <td className="text-left text-muted">{WHO[r.why]}{r.industry ? ` · ${r.industry}` : ''}</td>
                <td className="min-w-[220px] text-left">{r.words}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        <p className="mt-2 text-[11px] text-muted">Move per +1 pp: the stock's average weekly change for each 1 percentage point rise in the 3-month T-bill yield (weekly, since {st.since}; ± its standard error). Negative = it tended to fall when rates rose.
          "After hikes / cuts": median change over the 20 sessions after each CBSL rate change (n = how many; amber = under 5). Debt / equity from TradingView's latest quarter. Banks and finance companies are always included; leasing companies fund at short-term rates, so their margins tend to squeeze when rates rise. A record of the past, not a forecast.</p>
      </>}
    </Section>
  )
}

// ---------------------------------------------------------------- the DES chip
export function RateChip({ row }: { row: (RateSensRow & { since: string }) | null | undefined }) {
  if (!row || !row.clear || row.beta == null) return null
  return (
    <p className="mt-3 border border-line bg-panel-2 px-2 py-1.5 text-[12px]">
      <b className="text-amber">Rate-sensitive:</b> {row.words} <span className="text-muted">(weekly since {row.since}, t {row.t?.toFixed(1)})</span>{' '}
      <Link to="/rates" className="text-amber hover:underline">RATE ›</Link>
    </p>
  )
}
