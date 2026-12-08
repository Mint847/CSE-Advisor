// The RATE page's government bond curve: every listed rupee treasury bond's ICE price (TradingView), smoothed to fixed
// maturities 3M-15Y (lk_curve.py), with the curve a month / six months / a year ago, the maturity table, spreads, year
// ends, other countries' 10-year yields and the credit ratings read from the news. Display only.
import { useEffect, useMemo, useRef, useState } from 'react'
import { api, type Curve, type RatingRow, type Ratings, type YcPoint, type YieldCurve } from '../api'
import { COMPARE_COLORS, COMPARE_MAIN } from '../chart/PriceChart'
import { Section } from './ui'

const pc = (v: number | null | undefined, nd = 2) => v == null || !Number.isFinite(v) ? '–' : `${v.toFixed(nd)}%`
const bp = (v: number | null | undefined) => v == null || !Number.isFinite(v) ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(0)} bp`
const bpTone = (v: number | null | undefined) => v == null || Math.abs(v) < 0.5 ? 'text-muted' : v > 0 ? 'text-bear' : 'text-bull'   // yields up = tighter
const sgn = (v: number, nd = 2) => `${v > 0 ? '+' : ''}${v.toFixed(nd)}`
const day = (d: string) => new Date(d + 'T00:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
const SURFACE = 'var(--panel)'
const PEER_BAR = COMPARE_COLORS[0]

type Key = 'now' | 'm1' | 'm6' | 'y1'
const SERIES: { key: Key; label: string; color: string; dash?: string }[] = [
  { key: 'now', label: 'Latest', color: COMPARE_MAIN },
  { key: 'm1', label: 'A month ago', color: COMPARE_COLORS[0], dash: '6 4' },
  { key: 'm6', label: '6 months ago', color: COMPARE_COLORS[1], dash: '6 4' },
  { key: 'y1', label: 'A year ago', color: COMPARE_COLORS[2], dash: '6 4' },
]

function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null)
  const [w, setW] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(() => setW(el.clientWidth))
    ro.observe(el)
    setW(el.clientWidth)
    return () => ro.disconnect()
  }, [])
  return [ref, w]
}

/** Linear between a curve's fixed maturities; null outside them. */
function at(points: YcPoint[], x: number): number | null {
  if (!points.length || x < points[0].years || x > points[points.length - 1].years) return null
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1], b = points[i]
    if (x <= b.years) return a.yield + (b.yield - a.yield) * (x - a.years) / (b.years - a.years || 1)
  }
  return points[points.length - 1].yield
}

function niceStep(span: number) {
  return span > 6 ? 2 : span > 3 ? 1 : span > 1.2 ? 0.5 : 0.25
}

// ------------------------------------------------------------------ the curve
function CurvePlot({ yc, shown, height = 300 }: { yc: YieldCurve; shown: Set<Key>; height?: number }) {
  const [box, w] = useWidth<HTMLDivElement>()
  const [hx, setHx] = useState<number | null>(null)
  const lines = SERIES.filter(s => shown.has(s.key) && yc.curves[s.key]?.points.length)
  const bonds = yc.bonds
  const dealer = yc.dealer?.points ?? []
  const xs = [...lines.flatMap(s => yc.curves[s.key]!.points.map(p => p.years)), ...bonds.map(b => b.years)]
  const ys = [...lines.flatMap(s => yc.curves[s.key]!.points.map(p => p.yield)), ...bonds.filter(b => !b.stale).map(b => b.ytm),
              ...dealer.map(p => p.mid), ...(yc.policy ? [yc.policy.value] : [])]
  const x1 = Math.max(10, Math.ceil(Math.max(...xs, 1)))
  const lo = Math.min(...ys), hi = Math.max(...ys)
  const step = niceStep(hi - lo)
  const y0 = Math.floor((lo - 0.1) / step) * step, y1 = Math.ceil((hi + 0.1) / step) * step
  const m = { l: 44, r: 12, t: 10, b: 24 }
  const W = Math.max(w, 280), H = height
  const sx = (x: number) => m.l + (x / x1) * (W - m.l - m.r)
  const sy = (y: number) => m.t + (1 - (y - y0) / (y1 - y0)) * (H - m.t - m.b)
  const yTicks: number[] = []
  for (let v = y0; v <= y1 + 1e-9; v += step) yTicks.push(+v.toFixed(2))
  const xTicks = [0, 1, 2, 3, 5, 7, 10, 15, 20].filter(v => v <= x1)
  const path = (pts: YcPoint[]) => pts.map((p, i) => `${i ? 'L' : 'M'}${sx(p.years).toFixed(1)},${sy(p.yield).toFixed(1)}`).join('')

  const tip = useMemo(() => {
    if (hx == null) return null
    const rows = lines.map(s => ({ s, v: at(yc.curves[s.key]!.points, hx) }))
    const near = bonds.reduce<typeof bonds[number] | null>((b, x) => Math.abs(x.years - hx) < 0.35 && (!b || Math.abs(x.years - hx) < Math.abs(b.years - hx)) ? x : b, null)
    const dq = dealer.reduce<typeof dealer[number] | null>((b, x) => Math.abs(x.years - hx) < 0.35 && (!b || Math.abs(x.years - hx) < Math.abs(b.years - hx)) ? x : b, null)
    return { rows, near, dq }
  }, [hx, lines, bonds, dealer, yc.curves])

  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    const x = ((e.clientX - r.left) - m.l) / (W - m.l - m.r) * x1
    setHx(x < 0 || x > x1 ? null : Math.max(0.1, x))
  }
  const now = yc.curves.now.points
  const label = `Yield curve on ${day(yc.date)}: ${now.map(p => `${p.label} ${p.yield.toFixed(2)}%`).join(', ')}`
  const tipLeft = hx != null && sx(hx) > W * 0.6

  return (
    <div ref={box} className="relative select-none">
      {w > 0 && (
        <svg width={W} height={H} role="img" aria-label={label} onPointerMove={onMove} onPointerLeave={() => setHx(null)} className="block touch-pan-y">
          {yTicks.map(v => <g key={v}>
            <line x1={m.l} x2={W - m.r} y1={sy(v)} y2={sy(v)} stroke="var(--line)" strokeOpacity={0.5} />
            <text x={m.l - 6} y={sy(v) + 3} textAnchor="end" fontSize={10} fill="var(--muted)">{v}%</text>
          </g>)}
          {xTicks.map(v => <text key={v} x={sx(v)} y={H - 8} textAnchor="middle" fontSize={10} fill="var(--muted)">{v === 0 ? '0' : `${v}y`}</text>)}
          {yc.policy && <g>
            <line x1={m.l} x2={W - m.r} y1={sy(yc.policy.value)} y2={sy(yc.policy.value)} stroke="var(--muted)" strokeDasharray="2 4" />
            <text x={W - m.r - 2} y={sy(yc.policy.value) - 4} textAnchor="end" fontSize={10} fill="var(--muted)">policy rate {yc.policy.value.toFixed(2)}%</text>
          </g>}
          {bonds.map(b => <circle key={b.isin} cx={sx(b.years)} cy={sy(b.ytm)} r={b.stale ? 2.5 : 3} fill={b.stale ? 'none' : COMPARE_MAIN}
                                  fillOpacity={0.35} stroke={b.stale ? 'var(--muted)' : 'none'} strokeWidth={1} />)}
          {[...lines].reverse().map(s => <path key={s.key} d={path(yc.curves[s.key]!.points)} fill="none" stroke={s.color} strokeWidth={2}
                                               strokeDasharray={s.dash} strokeLinejoin="round" />)}
          {now.map(p => <circle key={p.tenor} cx={sx(p.years)} cy={sy(p.yield)} r={4} fill={COMPARE_MAIN} stroke={SURFACE} strokeWidth={2} />)}
          {dealer.map(p => <circle key={p.maturity} cx={sx(p.years)} cy={sy(p.mid)} r={4.5} fill="none" stroke="var(--amber)" strokeWidth={1.5} />)}
          {hx != null && <line x1={sx(hx)} x2={sx(hx)} y1={m.t} y2={H - m.b} stroke="var(--muted)" strokeOpacity={0.7} />}
          {hx != null && tip?.rows.map(({ s, v }) => v == null ? null :
            <circle key={s.key} cx={sx(hx)} cy={sy(v)} r={3.5} fill={s.color} stroke={SURFACE} strokeWidth={2} />)}
        </svg>
      )}
      {hx != null && tip && (
        <div className="pointer-events-none absolute top-2 z-10 min-w-[190px] border border-line bg-panel px-2 py-1 text-[11px] shadow"
             style={tipLeft ? { right: W - sx(hx) + 10 } : { left: sx(hx) + 10 }}>
          <div className="mb-0.5 text-fg">{hx < 1 ? `${Math.round(hx * 12)} months` : `${hx.toFixed(1)} years`} to maturity</div>
          {tip.rows.map(({ s, v }) => <div key={s.key} className="flex items-center gap-1.5">
            <svg width="14" height="6" aria-hidden="true"><line x1="0" x2="14" y1="3" y2="3" stroke={s.color} strokeWidth="2" strokeDasharray={s.dash ? '4 2' : undefined} /></svg>
            <span className="text-muted">{s.label}</span><span className="num ml-auto text-fg">{pc(v)}</span></div>)}
          {tip.near && <div className="mt-0.5 border-t border-line/60 pt-0.5 text-muted">
            Bond {tip.near.coupon}% {tip.near.maturity}: <span className="num text-fg">{pc(tip.near.ytm)}</span> at {tip.near.price.toFixed(2)}
            {tip.near.stale ? ' (old price, not used)' : tip.near.fit_gap_bp != null ? ` · ${bp(tip.near.fit_gap_bp)} vs the curve` : ''}</div>}
          {tip.dq && <div className="text-muted">Dealer quote {tip.dq.maturity}: <span className="num text-fg">{tip.dq.bid.toFixed(2)} / {tip.dq.ask.toFixed(2)}%</span></div>}
        </div>
      )}
    </div>
  )
}

function Legend({ yc, shown, toggle }: { yc: YieldCurve; shown: Set<Key>; toggle: (k: Key) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-1 pb-1 text-[11px]">
      {SERIES.map(s => {
        const c = yc.curves[s.key]
        if (!c) return null
        const on = shown.has(s.key)
        const inner = <>
          <svg width="18" height="8" aria-hidden="true"><line x1="0" x2="18" y1="4" y2="4" stroke={s.color} strokeWidth="2" strokeDasharray={s.dash ? '4 3' : undefined} /></svg>
          <span className={on ? 'text-fg' : 'text-muted line-through'}>{s.label}</span><span className="text-muted">{day(c.date)}</span>
        </>
        return s.key === 'now'
          ? <span key={s.key} className="flex items-center gap-1">{inner}</span>
          : <button key={s.key} aria-pressed={on} onClick={() => toggle(s.key)} title={on ? 'Hide' : 'Show'}
                    className={`flex items-center gap-1 border px-1 py-0.5 ${on ? 'border-line' : 'border-line/40'} hover:border-fg/50`}>{inner}</button>
      })}
      <span className="flex items-center gap-1 text-muted"><svg width="10" height="10" aria-hidden="true"><circle cx="5" cy="5" r="3" fill={COMPARE_MAIN} fillOpacity={0.35} /></svg>each bond</span>
      {yc.dealer && <span className="flex items-center gap-1 text-muted"><svg width="12" height="12" aria-hidden="true"><circle cx="6" cy="6" r="4.5" fill="none" stroke="var(--amber)" strokeWidth="1.5" /></svg>dealer quotes {yc.dealer.date} {yc.dealer.session}</span>}
    </div>
  )
}

// ------------------------------------------------------------------ the table
function MaturityTable({ yc }: { yc: YieldCurve }) {
  return (
    <div className="scroll-thin overflow-x-auto">
      <table className="bb-table num w-full text-[12px]" aria-label="Yields by maturity">
        <thead><tr>
          <th className="text-left">Maturity</th><th className="text-right">Yield</th>
          <th className="text-right">1 wk</th><th className="text-right">1 mo</th><th className="text-right">6 mo</th><th className="text-right">12 mo</th>
          <th className="text-right" title="Yield minus the CBSL policy rate">vs policy</th>
          <th className="text-right" title="Price of a zero-coupon bond paying 100 at maturity, at this yield">Zero price</th>
          <th className="text-right" title="How much a bond's price moves if yields rise 1 percentage point (a bond paying this yield as its coupon)">Yields +1%</th>
          <th className="text-right" title="… and if yields fall 1 percentage point">Yields −1%</th>
          <th className="text-right" title="Modified duration: the % price change for each 1% move in yields">Duration</th>
        </tr></thead>
        <tbody>{yc.table.map(r => (
          <tr key={r.tenor}>
            <td className="text-left"><b className="text-fg">{r.label}</b>
              {r.source === 'auction' && <span className="ml-1 border border-line px-1 text-[9px] uppercase text-muted" title={`The weekly T-bill auction of ${r.source_date}`}>auction</span>}</td>
            <td className="text-right"><b className="text-fg">{pc(r.yield, 3)}</b></td>
            {[r.ch_w1, r.ch_m1, r.ch_m6, r.ch_y1].map((v, i) => <td key={i} className={`text-right ${bpTone(v)}`}>{bp(v)}</td>)}
            <td className="text-right">{bp(r.vs_policy_bp)}</td>
            <td className="text-right">{r.zero_price.toFixed(2)}</td>
            <td className="text-right text-bear">{sgn(r.up_100)}%</td>
            <td className="text-right text-bull">{sgn(r.down_100)}%</td>
            <td className="text-right text-muted">{r.duration.toFixed(1)}</td>
          </tr>))}</tbody>
      </table>
    </div>
  )
}

// ------------------------------------------------------------------ spreads
const SHAPE_WORD: Record<string, string> = { normal: 'Normal (longer pays more)', flat: 'Flat', inverted: 'Inverted (shorter pays more)' }

function tint(v: number | null) {
  if (v == null || Math.abs(v) < 1) return undefined
  const a = Math.min(Math.abs(v) / 300, 1) * 0.5
  return v > 0 ? `rgba(47,143,214,${a.toFixed(2)})` : `rgba(184,137,10,${a.toFixed(2)})`
}

function SpreadsPanel({ yc }: { yc: YieldCurve }) {
  const { tenors, rows } = yc.matrix
  const t = Object.fromEntries(yc.table.map(r => [r.tenor, r]))
  const words = [t['3m'] && `the 3-month pays ${bp(t['3m'].vs_policy_bp)} against the policy rate`, t['10y'] && `the 10-year ${bp(t['10y'].vs_policy_bp)}`].filter(Boolean)
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {yc.spreads.map(s => (
          <div key={s.key} className="border border-line px-2 py-1">
            <div className="text-[10px] uppercase tracking-wide text-muted">{s.label}</div>
            <div className="num text-[18px] font-semibold text-fg">{bp(s.bp)}</div>
            <div className="text-[11px] text-muted">{s.shape ? SHAPE_WORD[s.shape] : ''}</div>
            {s.ch_m1 != null && <div className="text-[11px] text-muted">{s.trend ? <b className="text-fg">{s.trend === 'steepening' ? 'Steepening' : 'Flattening'}</b> : 'Little changed'} {bp(s.ch_m1)} in a month</div>}
          </div>
        ))}
      </div>
      <div className="scroll-thin overflow-x-auto">
        <table className="bb-table num w-full text-[12px]" aria-label="Spread matrix: the row's yield minus the column's, in basis points">
          <thead><tr><th className="text-left text-muted">row − column</th>{tenors.map(x => <th key={x} className="text-right">{x}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => (
            <tr key={tenors[i]}><td className="text-left"><b className="text-fg">{tenors[i]}</b></td>
              {r.map((v, j) => <td key={j} className="text-right text-fg" style={{ background: tint(v) }}>{i === j ? '·' : bp(v)}</td>)}</tr>))}</tbody>
        </table>
      </div>
      <p className="text-[11px] text-muted">Blue: the row's maturity pays more; amber: less. {words.length ? `Against the CBSL policy rate (${pc(yc.policy?.value)}): ${words.join(', ')}.` : ''}</p>
    </div>
  )
}

// ------------------------------------------------------------------ history
const HIST_LABEL: Record<string, string> = { '3m': '3M', '6m': '6M', '1y': '1Y', '2y': '2Y', '3y': '3Y', '5y': '5Y', '7y': '7Y', '10y': '10Y' }

function SpreadLine({ pts, height = 130 }: { pts: [string, number][]; height?: number }) {
  const [box, w] = useWidth<HTMLDivElement>()
  const [hi, setHi] = useState<number | null>(null)
  if (pts.length < 2) return <div ref={box} />
  const W = Math.max(w, 260), H = height, m = { l: 44, r: 8, t: 8, b: 20 }
  const vs = pts.map(p => p[1])
  const lo = Math.min(0, ...vs), top = Math.max(0, ...vs)
  const step = top - lo > 300 ? 100 : 50
  const y0 = Math.floor(lo / step) * step, y1 = Math.ceil(top / step) * step || step
  const sx = (i: number) => m.l + i / (pts.length - 1) * (W - m.l - m.r)
  const sy = (v: number) => m.t + (1 - (v - y0) / (y1 - y0)) * (H - m.t - m.b)
  const ticks: number[] = []
  for (let v = y0; v <= y1; v += step) ticks.push(v)
  const years = [...new Set(pts.map(p => p[0].slice(0, 4)))]
  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    const i = Math.round(((e.clientX - r.left) - m.l) / (W - m.l - m.r) * (pts.length - 1))
    setHi(i < 0 || i >= pts.length ? null : i)
  }
  return (
    <div ref={box} className="relative">
      {w > 0 && <svg width={W} height={H} role="img" aria-label={`10-year minus 2-year spread, weekly, now ${pts.at(-1)![1].toFixed(0)} bp`}
                     onPointerMove={onMove} onPointerLeave={() => setHi(null)} className="block touch-pan-y">
        {ticks.map(v => <g key={v}><line x1={m.l} x2={W - m.r} y1={sy(v)} y2={sy(v)} stroke="var(--line)" strokeOpacity={v === 0 ? 1 : 0.5} />
          <text x={m.l - 6} y={sy(v) + 3} textAnchor="end" fontSize={10} fill="var(--muted)">{v}</text></g>)}
        {years.map(y => { const i = pts.findIndex(p => p[0].startsWith(y)); return i > 0 || years.length < 3
          ? <text key={y} x={sx(i)} y={H - 5} fontSize={10} fill="var(--muted)" textAnchor="middle">{y}</text> : null })}
        <path d={pts.map((p, i) => `${i ? 'L' : 'M'}${sx(i).toFixed(1)},${sy(p[1]).toFixed(1)}`).join('')} fill="none" stroke={PEER_BAR} strokeWidth={2} strokeLinejoin="round" />
        {hi != null && <><line x1={sx(hi)} x2={sx(hi)} y1={m.t} y2={H - m.b} stroke="var(--muted)" />
          <circle cx={sx(hi)} cy={sy(pts[hi][1])} r={3.5} fill={PEER_BAR} stroke={SURFACE} strokeWidth={2} /></>}
      </svg>}
      {hi != null && <div className="pointer-events-none absolute top-1 border border-line bg-panel px-2 py-0.5 text-[11px]"
                          style={sx(hi) > W * 0.6 ? { right: W - sx(hi) + 8 } : { left: sx(hi) + 8 }}>
        <span className="text-muted">week of {day(pts[hi][0])}: </span><b className="num text-fg">{bp(pts[hi][1])}</b></div>}
    </div>
  )
}

function HistoryPanel({ yc }: { yc: YieldCurve }) {
  const cols = Object.keys(HIST_LABEL)
  return (
    <div className="space-y-2">
      <div className="scroll-thin overflow-x-auto">
        <table className="bb-table num w-full text-[12px]" aria-label="Yields at each year end">
          <thead><tr><th className="text-left">Year end</th>{cols.map(c => <th key={c} className="text-right">{HIST_LABEL[c]}</th>)}<th className="text-right">10Y−2Y</th></tr></thead>
          <tbody>{yc.history.map(h => (
            <tr key={h.year}><td className="text-left"><b className="text-fg">{h.partial ? `Now (${day(h.date)})` : `Dec ${h.year}`}</b></td>
              {cols.map(c => <td key={c} className="text-right">{h.values[c] == null ? <span className="text-muted">–</span> : h.values[c]!.toFixed(2)}</td>)}
              <td className="text-right">{bp(h.spread_10_2)}</td></tr>))}</tbody>
        </table>
      </div>
      <div>
        <div className="px-1 text-[11px] text-muted">10-year minus 2-year, bp (weekly). Above 0: longer bonds pay more (the usual shape); below: inverted.</div>
        <SpreadLine pts={yc.spread_series} />
      </div>
      <p className="text-[11px] text-muted">Bond yields from the ICE prices TradingView carries since 2019; earlier rows show only the T-bill auction yields. “–”: no figure for that maturity then.</p>
    </div>
  )
}

// ------------------------------------------------------------------ other countries
function PeersPanel({ yc }: { yc: YieldCurve }) {
  const lk = yc.table.find(r => r.tenor === '10y')
  if (!yc.peers.length) return <p className="p-2 text-[12px] text-muted">Other countries' yields arrive with the next update.</p>
  const rows = [...(lk ? [{ cc: 'lk', name: 'Sri Lanka', yield: lk.yield, ch_m1: lk.ch_m1, lk_spread_bp: null as number | null, date: yc.date }] : []), ...yc.peers]
    .sort((a, b) => b.yield - a.yield)
  const max = Math.max(...rows.map(r => r.yield))
  return (
    <div className="space-y-1">
      <table className="w-full text-[12px]" aria-label="10-year government bond yields">
        <tbody>{rows.map(r => (
          <tr key={r.cc} className={r.cc === 'lk' ? 'font-semibold' : ''}>
            <td className="w-[96px] whitespace-nowrap py-0.5 pr-2 text-left text-fg">{r.name}</td>
            <td className="py-0.5"><div className="h-2.5 rounded-r-[3px]" style={{ width: `${Math.max(2, r.yield / max * 100)}%`, background: r.cc === 'lk' ? COMPARE_MAIN : PEER_BAR }} /></td>
            <td className="num w-[56px] py-0.5 text-right text-fg">{pc(r.yield)}</td>
            <td className={`num w-[64px] py-0.5 text-right ${bpTone(r.ch_m1)}`} title="Change in a month">{bp(r.ch_m1)}</td>
            <td className="num w-[92px] whitespace-nowrap py-0.5 text-right text-muted" title="Sri Lanka's 10-year minus this country's">{r.cc === 'lk' ? '' : `SL ${bp(r.lk_spread_bp)}`}</td>
          </tr>))}</tbody>
      </table>
      <p className="text-[11px] text-muted">10-year government bond yields (TradingView); the month's change; and how much more Sri Lanka pays. A wider gap = more risk priced in.</p>
    </div>
  )
}

// ------------------------------------------------------------------ ratings
const ACTION_WORD: Record<string, string> = { upgrade: 'upgrade ⬆', downgrade: 'downgrade ⬇', affirm: 'affirmed', new: 'assigned', outlook: 'outlook change' }

function RatingForm({ onDone }: { onDone: () => void }) {
  const [f, setF] = useState({ agency: 'Fitch', rating: '', day: new Date().toISOString().slice(0, 10), outlook: '', action: 'affirm', url: '' })
  const [err, setErr] = useState<string | null>(null)
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value })
  return (
    <form className="flex flex-wrap items-end gap-1.5 border-t border-line/60 pt-2 text-[11px]" onSubmit={async e => {
      e.preventDefault()
      try { await api.ratingAdd({ ...f, outlook: f.outlook || null, url: f.url || null }); setErr(null); onDone() } catch (x) { setErr(String((x as Error).message ?? x)) }
    }}>
      <label className="flex flex-col">Agency<select className="input !py-0.5" value={f.agency} onChange={set('agency')}>{['S&P', "Moody's", 'Fitch'].map(a => <option key={a}>{a}</option>)}</select></label>
      <label className="flex flex-col">Rating<input className="input w-[70px] !py-0.5" required maxLength={8} value={f.rating} onChange={set('rating')} placeholder="CCC+" /></label>
      <label className="flex flex-col">Date<input className="input !py-0.5" type="date" required value={f.day} onChange={set('day')} /></label>
      <label className="flex flex-col">Outlook<select className="input !py-0.5" value={f.outlook} onChange={set('outlook')}>{['', 'positive', 'stable', 'negative', 'developing'].map(a => <option key={a} value={a}>{a || '–'}</option>)}</select></label>
      <label className="flex flex-col">Action<select className="input !py-0.5" value={f.action} onChange={set('action')}>{Object.keys(ACTION_WORD).map(a => <option key={a} value={a}>{a}</option>)}</select></label>
      <label className="flex min-w-[140px] flex-1 flex-col">Source link<input className="input !py-0.5" type="url" value={f.url} onChange={set('url')} placeholder="https://…" /></label>
      <button className="btn !py-0.5">Save</button>
      {err && <span className="w-full text-bear">{err}</span>}
    </form>
  )
}

function RatingsPanel({ r, admin, onChanged }: { r: Ratings | null | undefined; admin: boolean; onChanged: () => void }) {
  const [adding, setAdding] = useState(false)
  const line = (x: RatingRow) => <>{x.title && x.url ? <a href={x.url} target="_blank" rel="noreferrer" className="text-blue hover:underline">{x.title}</a> : x.title}
    {x.source === 'manual' && <span className="ml-1 text-muted">(entered by hand)</span>}</>
  return (
    <div className="space-y-2 text-[12px]">
      {!r?.latest.length ? <p className="text-muted">No rating action read yet. They are picked up from rating headlines in the news (EconomyNext and the other feeds){admin ? '; you can also add one below' : ''}.</p> : (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          {r.latest.map(x => (
            <div key={x.agency} className="border border-line px-2 py-1">
              <div className="text-[10px] uppercase tracking-wide text-muted">{x.agency}</div>
              <div className="text-[20px] font-semibold text-fg">{x.rating}</div>
              <div className="text-[11px] text-muted">{x.outlook ? `outlook ${x.outlook} · ` : ''}{x.action ? `${ACTION_WORD[x.action] ?? x.action} · ` : ''}{day(x.date)}</div>
            </div>))}
        </div>)}
      {!!r?.history.length && (
        <details><summary className="cursor-pointer text-muted">Rating actions read ({r.history.length})</summary>
          <ul className="mt-1 space-y-0.5">{r.history.map(x => (
            <li key={x.id} className="flex gap-2"><span className="num w-[78px] shrink-0 text-muted">{x.date}</span>
              <span className="min-w-0 flex-1"><b className="text-fg">{x.agency} {x.rating}</b>{x.scale === 'lc' ? ' (local currency)' : ''} · {line(x)}</span>
              {admin && <button className="text-[11px] text-muted hover:text-bear" title="Hide this one (read wrongly)" onClick={async () => { await api.ratingHide(x.id); onChanged() }}>hide</button>}</li>))}</ul>
        </details>)}
      {admin && (adding ? <RatingForm onDone={() => { setAdding(false); onChanged() }} />
        : <button className="text-[11px] text-amber hover:underline" onClick={() => setAdding(true)}>+ Add or correct a rating</button>)}
      <p className="text-[11px] text-muted">Foreign-currency sovereign ratings. No free ratings feed exists: each one is read from a news headline (linked), so a change shows up when the news reports it.</p>
    </div>
  )
}

// ------------------------------------------------------------------ the bonds behind it
function BondsUsed({ yc, dealer }: { yc: YieldCurve; dealer: Curve | null }) {
  return (
    <details className="text-[12px]"><summary className="cursor-pointer text-muted">The {yc.bonds.length} bonds behind the curve{yc.dealer ? ', and the dealer quotes' : ''}</summary>
      <div className="scroll-thin mt-1 max-h-[360px] overflow-auto">
        <table className="bb-table num w-full">
          <thead><tr><th className="text-left">ISIN</th><th className="text-right">Coupon</th><th className="text-left">Matures</th><th className="text-right">Years</th>
            <th className="text-right">Price</th><th className="text-right">Yield</th><th className="text-right" title="The bond's yield minus the curve's at its maturity">vs curve</th></tr></thead>
          <tbody>{yc.bonds.map(b => (
            <tr key={b.isin} className={b.stale ? 'text-muted' : ''}><td className="text-left">{b.isin}</td><td className="text-right">{b.coupon}%</td><td className="text-left">{b.maturity}</td>
              <td className="text-right">{b.years.toFixed(1)}</td><td className="text-right">{b.price.toFixed(3)}</td><td className="text-right">{pc(b.ytm, 3)}</td>
              <td className="text-right">{b.stale ? 'old price' : bp(b.fit_gap_bp)}</td></tr>))}</tbody>
        </table>
      </div>
      {dealer && <>
        <div className="mt-2 text-muted">Dealer quotes, {dealer.date} {dealer.session} (EconomyNext){yc.dealer?.gap_bp != null ? `: ${bp(yc.dealer.gap_bp)} from the curve on average` : ''}</div>
        <div className="scroll-thin overflow-x-auto"><table className="bb-table num mt-1 w-full">
          <thead><tr><th className="text-left">Matures</th><th className="text-right">Years</th><th className="text-right">Bid / ask</th><th className="text-right">Change</th></tr></thead>
          <tbody>{dealer.points.map(p => <tr key={p.maturity}><td className="text-left">{p.maturity}</td><td className="text-right">{p.years.toFixed(1)}</td>
            <td className="text-right">{p.bid.toFixed(2)} / {p.ask.toFixed(2)}%</td>
            <td className={`text-right ${bpTone(p.prev_mid == null ? null : (p.mid - p.prev_mid) * 100)}`}>{p.prev_mid == null ? '–' : bp((p.mid - p.prev_mid) * 100)}</td></tr>)}</tbody>
        </table></div>
      </>}
    </details>
  )
}

// ------------------------------------------------------------------ the section
export function YieldCurveSections({ yc, ratings, dealer, admin, onChanged, load }: {
  yc: YieldCurve | null | undefined; ratings: Ratings | null | undefined; dealer: Curve | null; admin: boolean; onChanged: () => void
  load?: { text: string | null; at: string | null; bonds: number; prices: number } | null
}) {
  const [shown, setShown] = useState<Set<Key>>(() => new Set<Key>(['now', 'm1', 'y1']))
  const toggle = (k: Key) => setShown(s => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n })
  if (!yc) return (
    <Section title="Yield curve">
      <div className="space-y-1 p-3 text-[12px] text-muted" role="status">
        <p><b className="text-fg">{load?.text ?? 'Waiting for the first load'}</b>
          {load && (load.bonds > 0 || load.prices > 0) ? ` · ${load.bonds} bonds found, ${load.prices.toLocaleString()} prices stored so far` : ''}</p>
        <p>The first time, the app reads every listed bond's price from TradingView: the latest months first (the curve appears as soon as they are in), then the history back to 2019.
          The latest months take about 10 minutes on a laptop (TradingView is read one bond at a time), longer on a Raspberry Pi; the full history follows. It happens once. This page updates by itself.</p>
        {load?.text == null && !load?.bonds && <p>Nothing has started yet. It begins about a minute after the app starts; if it stays like this, look at the app's log for “yield curve”.</p>}
      </div>
    </Section>
  )
  const q = yc.quality
  return (
    <>
      <Section title={<>Yield curve <span className="font-normal normal-case text-muted">LKR government bonds, % a year, {day(yc.date)}</span></>}>
        <div className="grid gap-3 xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
          <div className="min-w-0">
            <Legend yc={yc} shown={shown} toggle={toggle} />
            <CurvePlot yc={yc} shown={shown} />
            <p className="px-1 pt-1 text-[11px] text-muted">
              Every listed treasury bond's price (ICE, via TradingView) turned into a yield, then smoothed to fixed maturities{yc.fit ? `: ${yc.fit.n} bonds, the curve within ${yc.fit.rms_bp.toFixed(0)} bp of them on average` : ''}
              {q.stale ? `; ${q.stale} with old prices left out` : ''}{yc.fit?.dropped ? `; ${yc.fit.dropped} far off the rest left out` : ''}.
              {yc.table.some(r => r.source === 'auction') ? ' The 3- and 6-month points are the latest weekly T-bill auction.' : ''}
              {yc.dealer?.gap_bp != null ? ` Dealers' quotes (${yc.dealer.date}) sit ${bp(yc.dealer.gap_bp)} from the curve.` : ''} Never extended past the longest bond.
            </p>
          </div>
          <div className="min-w-0 space-y-2">
            <MaturityTable yc={yc} />
            <BondsUsed yc={yc} dealer={dealer} />
          </div>
        </div>
      </Section>
      <div className="grid gap-2 lg:grid-cols-2 [&>*]:min-w-0">
        <Section title={<>Spreads <span className="font-normal normal-case text-muted">the curve's shape, in basis points (1 bp = 0.01%)</span></>}><SpreadsPanel yc={yc} /></Section>
        <Section title={<>Year ends <span className="font-normal normal-case text-muted">the curve each December, % a year</span></>}><HistoryPanel yc={yc} /></Section>
        <Section title={<>10-year yields <span className="font-normal normal-case text-muted">Sri Lanka against other countries</span></>}><PeersPanel yc={yc} /></Section>
        <Section title={<>Credit ratings <span className="font-normal normal-case text-muted">Sri Lanka, from the news</span></>}><RatingsPanel r={ratings} admin={admin} onChanged={onChanged} /></Section>
      </div>
    </>
  )
}
