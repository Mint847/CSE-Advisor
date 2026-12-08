import { useEffect, useMemo, useRef, useState } from 'react'
import {
  CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle, PriceScaleMode, createChart, createSeriesMarkers,
  type IChartApi, type IPriceLine, type ISeriesApi, type ISeriesMarkersPluginApi, type Logical, type SeriesMarker, type Time,
  type UTCTimestamp,
} from 'lightweight-charts'
import type { Analysis, Candles, ChartStyle, Engine, EngineMask, EventMark, Pattern, Quote } from '../api'
import { ALL_ENGINES, engines, fmt, fmtBig } from '../api'
import { CHART_FONT, PatternOverlay, SESSION_CLOSE, SESSION_OPEN, TimeMapper, readPalette, type DrawnPlan, type Palette } from './overlay'
import { EventsOverlay } from './events'
import { eventsShown } from './eventFilter'
import { EventPeek } from '../components/EventCards'
import {
  DrawingsOverlay, MAX_DRAWINGS, POINTS, POSITION_BARS, indexPast, labelAt, movePoint, newId, newPosition, rangeStats, shifted, snapPrice, tidy,
  type DrawKind, type DrawPoint, type Drawing, type Hit,
} from './drawings'

export type ScaleMode = 'normal' | 'log' | 'pct'
// dragging and pinching stay with the chart library; the mouse wheel is handled by our own listener (TradingView's rules)
const SCROLL_ON = { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false }
const SCALE_ON = { mouseWheel: false, pinch: true, axisPressedMouseMove: true, axisDoubleClickReset: true }
/** A comparison line: another series' closes, drawn as % change from the first visible bar beside this one. */
export interface CompareLine { id: string; label: string; color: string; dash: 0 | 1 | 2; points: { time: string; value: number }[] }
/** Compare colours, checked with the dataviz palette validator on the black chart, all pairs and beside the stock's own
 *  near-white line: lightness band, colour-blind separation (worst dE 12.5), normal vision (21.2), contrast. Three at
 *  most; each also has its own dash style and a label on the price scale, so colour is never the only cue. */
export const COMPARE_COLORS = ['#2f8fd6', '#b8890a', '#d1497a']
export const COMPARE_MAIN = '#e6e6e6'
export const MAX_COMPARE = 3
/** What the page can ask of the chart (PNG export). */
export interface ChartHandle {
  screenshot: () => HTMLCanvasElement | null
  /** scroll the chart so that a drawing's first point is in view */
  scrollTo: (p: DrawPoint) => void
}

/** Another series' closes on this chart's bars: each bar takes the last close on or before its date (no extra bars on
 *  days only the other market traded). Bars before the other series starts are left out. */
export function alignTo(times: string[], pts: { time: string; value: number }[]): { time: string; value: number }[] {
  const out: { time: string; value: number }[] = []
  let j = -1
  for (const t of times) {
    const day = t.slice(0, 10)
    while (j + 1 < pts.length && pts[j + 1].time <= day) j++
    if (j >= 0) out.push({ time: t, value: pts[j].value })
  }
  return out
}

/** Chart time for a bar label. Daily 'YYYY-MM-DD' stays a business-day string; intraday 'YYYY-MM-DD HH:MM'
 *  (Colombo wall time) becomes a UTC timestamp of that same wall time, so the axis reads Colombo time. */
export function ct(t: string): Time {
  if (t.length <= 10) return t as Time
  return (Date.UTC(+t.slice(0, 4), +t.slice(5, 7) - 1, +t.slice(8, 10), +t.slice(11, 13), +t.slice(14, 16)) / 1000) as UTCTimestamp
}
/** Inverse of ct(): the bar label for a chart time. */
export function barLabel(t: Time): string {
  if (typeof t === 'number') return new Date(t * 1000).toISOString().slice(0, 16).replace('T', ' ')
  if (typeof t === 'string') return t
  return `${t.year}-${String(t.month).padStart(2, '0')}-${String(t.day).padStart(2, '0')}`
}
const TF_MIN: Record<string, number> = { '1m': 1, '5m': 5, '15m': 15, '1h': 60, '4h': 240 }

export interface Layers {
  sr: boolean; vp: boolean; pools: boolean; plan: boolean
  ema: boolean; bb: boolean; volume: boolean; rsi: boolean; macd: boolean
  fib: boolean; tl: boolean; swing: boolean; zones: boolean; events: boolean
  sellz: boolean; avp: boolean; apat: boolean
  ob: boolean; obkey: boolean; fvg: boolean; pd: boolean; bos: boolean; sliq: boolean
  sess: boolean; zigzag: boolean
  /** the breakout watcher's next levels (⚡ BoS / CHoCH / resistance / trendline lines) */
  brk: boolean
  /** the event layer: families of events, future items, and only measured or named links (no grey market-wide pins) */
  ev_company: boolean; ev_rates: boolean; ev_macro: boolean; ev_policy: boolean; ev_future: boolean; ev_measured_only: boolean
}
export const DEFAULT_LAYERS: Layers = { sr: true, vp: true, pools: false, plan: true, ema: true, bb: false, volume: true, rsi: true, macd: false,
  fib: true, tl: true, swing: false, zones: true, events: true, sellz: false, avp: false, apat: true,
  ob: false, obkey: true, fvg: false, pd: false, bos: false, sliq: false, sess: false, zigzag: false, brk: true,
  ev_company: true, ev_rates: true, ev_macro: true, ev_policy: true, ev_future: true, ev_measured_only: true }

/** CSE opening-hour and closing-hour windows for each session in an intraday series (1m / 5m / 15m only). */
export function sessionWindows(times: string[], tf: string): { t1: string; t2: string; label: string }[] {
  if (tf !== '1m' && tf !== '5m' && tf !== '15m') return []
  const byDay = new Map<string, string[]>()
  for (const t of times) {
    const d = t.slice(0, 10)
    if (!byDay.has(d)) byDay.set(d, [])
    byDay.get(d)!.push(t)
  }
  const out: { t1: string; t2: string; label: string }[] = []
  const m = (t: string) => +t.slice(11, 13) * 60 + +t.slice(14, 16)
  for (const day of byDay.values()) {
    const open = day.filter(t => m(t) < SESSION_OPEN + 60), close = day.filter(t => m(t) >= SESSION_CLOSE - 60)
    if (open.length) out.push({ t1: open[0], t2: open[open.length - 1], label: 'OPEN HR' })
    if (close.length) out.push({ t1: close[0], t2: close[close.length - 1], label: 'CLOSE HR' })
  }
  return out
}

/** The engine a drawing belongs to: SMC drawings, Analyst level drawings and hidden divergences / long flags, else Original. */
export function engineOf(p: Pattern): Engine {
  return p.engine === 'smc' || p.category === 'smc' ? 'smc' : p.engine === 'analyst' || p.category === 'level' ? 'analyst' : 'original'
}

/** Which SMC layer switch controls an SMC drawing. */
export function smcLayer(p: Pattern): keyof Layers {
  return p.type.endsWith('order_block') ? 'ob' : p.type.endsWith('fvg') ? 'fvg' : p.type === 'premium_discount' ? 'pd'
    : p.type === 'smc_structure' ? 'bos' : 'sliq'
}
/** Is an SMC drawing on? Its layer, or (for the nearest block above / below price) the key-blocks layer; a per-drawing switch wins. */
export function smcOn(p: Pattern, layers: Layers, overrides: Record<string, boolean> = {}): boolean {
  return overrides[p.id] ?? (layers[smcLayer(p)] || (!!p.context.key_block && layers.obkey))
}
export function smcPatterns(all: Pattern[], layers: Layers, overrides: Record<string, boolean> = {}): Pattern[] {
  return all.filter(p => p.engine === 'smc' && smcOn(p, layers, overrides))
}

/** Which layer switch controls a level drawing by default. */
export function levelLayer(p: Pattern): keyof Layers | null {
  return p.type === 'fibonacci' ? 'fib' : p.type.startsWith('trendline') ? 'tl' : p.type === 'swing_structure' ? 'swing' : null
}
/** Level-type drawings (Levels engine): on by their layer, unless switched individually. */
export function levelPatterns(all: Pattern[], layers: Layers, overrides: Record<string, boolean> = {}): Pattern[] {
  return all.filter(p => {
    if (p.category !== 'level') return false
    const k = levelLayer(p)
    return overrides[p.id] ?? (k ? layers[k] : false)
  })
}

/** Zig-zag swing points: price has to move `mult` x ATR(14) against the running extreme to turn. Uses the closes for the
 *  line chart (so the zig-zag sits on the line) and the highs / lows for candles. The last point is the leg in progress. */
export function zigzagPoints(bars: Candles['bars'], onClose: boolean, mult = 2): { time: string; value: number }[] {
  const n = bars.length
  if (n < 20) return []
  const hi = bars.map(b => (onClose ? b.close : b.high)), lo = bars.map(b => (onClose ? b.close : b.low))
  const tr = bars.map((b, i) => { const pc = i ? bars[i - 1].close : b.close; return Math.max(b.high - b.low, Math.abs(b.high - pc), Math.abs(b.low - pc)) })
  let sum = 0
  const atr = tr.map((t, i) => { sum += t - (i >= 14 ? tr[i - 14] : 0); return sum / Math.min(i + 1, 14) })
  const out: { time: string; value: number }[] = []
  let dir = 0, h = 0, l = 0
  for (let i = 1; i < n; i++) {
    if (hi[i] > hi[h]) h = i
    if (lo[i] < lo[l]) l = i
    const th = mult * atr[i]
    if (dir === 0) {
      if (hi[h] - lo[i] >= th && h < i) { out.push({ time: bars[h].time, value: hi[h] }); dir = -1; l = i }
      else if (hi[i] - lo[l] >= th && l < i) { out.push({ time: bars[l].time, value: lo[l] }); dir = 1; h = i }
    } else if (dir === 1) {
      if (hi[h] - lo[i] >= th) { out.push({ time: bars[h].time, value: hi[h] }); dir = -1; l = i }
    } else if (hi[i] - lo[l] >= th) { out.push({ time: bars[l].time, value: lo[l] }); dir = 1; h = i }
  }
  if (dir === 1) out.push({ time: bars[h].time, value: hi[h] })
  else if (dir === -1) out.push({ time: bars[l].time, value: lo[l] })
  return out
}

interface Props {
  candles: Candles
  analysis: Analysis | null
  visible: Pattern[]
  layers: Layers
  highlightId: string | null
  onSelect: (id: string | null) => void
  quote: Quote | null
  focus: { id: string; nonce: number } | null
  planEngine?: 'original' | 'analyst' | 'smc' | 'both'
  levelOverrides?: Record<string, boolean>
  chartStyle?: ChartStyle
  /** which engines' drawings, zones and plans are shown */
  engineMask?: EngineMask
  scaleMode?: ScaleMode
  compare?: CompareLine[]
  /** your own drawings; `tool` = the drawing tool in use (null: select / move) */
  drawings?: Drawing[]
  tool?: DrawKind | null
  drawColor?: string
  selectedDrawing?: string | null
  onDrawings?: (next: Drawing[], select?: string | null) => void
  onSelectDrawing?: (id: string | null) => void
  /** drawings that have an alert (a bell is drawn beside them) */
  alertedDrawings?: Set<string>
  /** double-click on one of your drawings: open its settings */
  onEditDrawing?: (id: string) => void
  handleRef?: { current: ChartHandle | null }
  /** the event layer: marks from /api/stocks/{s}/events, the selected one (its impact window is shaded) */
  events?: EventMark[]
  selectedEvent?: string | null
  onSelectEvent?: (id: string | null) => void
  eventWindow?: number
  /** the breakout watcher's levels (dotted lines in the breakout colours: cyan above, magenta below) */
  watchLevels?: { price: number; dir: 'up' | 'down'; label: string }[]
}
const NO_EVENTS: EventMark[] = []
const NO_WATCH: { price: number; dir: 'up' | 'down'; label: string }[] = []
export { eventsShown }
const NO_DRAWINGS: Drawing[] = []
const NO_ALERTED = new Set<string>()
const fmtVol = (v: number) => (v >= 1e9 ? `${(v / 1e9).toFixed(2)}B` : v >= 1e6 ? `${(v / 1e6).toFixed(2)}M` : v >= 1e3 ? `${(v / 1e3).toFixed(1)}K` : String(Math.round(v)))
const NO_COMPARE: CompareLine[] = []

const NO_OVERRIDES: Record<string, boolean> = {}

const alpha = (hex: string, a: number) => {
  const n = parseInt(hex.slice(1), 16)
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`
}

export default function PriceChart({ candles, analysis, visible, layers, highlightId, onSelect, quote, focus, planEngine = 'both', levelOverrides = NO_OVERRIDES, chartStyle = 'candles', engineMask = ALL_ENGINES,
  scaleMode = 'normal', compare = NO_COMPARE, drawings = NO_DRAWINGS, tool = null, drawColor = '#ffa028', selectedDrawing = null, onDrawings, onSelectDrawing, alertedDrawings = NO_ALERTED, onEditDrawing, handleRef,
  events = NO_EVENTS, selectedEvent = null, onSelectEvent, eventWindow = 5, watchLevels = NO_WATCH }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const s = useRef<Record<string, ISeriesApi<any> | null>>({})
  const overlay = useRef<PatternOverlay | null>(null)
  const rsiOverlay = useRef<PatternOverlay | null>(null)
  const markers = useRef<ISeriesMarkersPluginApi<Time> | null>(null)
  const priceLines = useRef<IPriceLine[]>([])
  const viewKey = useRef('')
  const [palette, setPalette] = useState<Palette>(() => readPalette())
  const [hover, setHover] = useState<{ id: string; x: number; y: number } | null>(null)
  const [legend, setLegend] = useState<{ time: string; o: number; h: number; l: number; c: number; v: number | null; est: boolean } | null>(null)
  const onSelectRef = useRef(onSelect)
  onSelectRef.current = onSelect
  const onEventRef = useRef(onSelectEvent)
  onEventRef.current = onSelectEvent
  const evOv = useRef<EventsOverlay | null>(null)
  const [evHover, setEvHover] = useState<{ key: string; x: number; y: number } | null>(null)
  const draw = useRef<DrawingsOverlay | null>(null)
  const clicksRef = useRef(0)                                     // points placed so far of the drawing being drawn
  const onEditRef = useRef(onEditDrawing)
  onEditRef.current = onEditDrawing
  const compareSeries = useRef<Map<string, ISeriesApi<'Line'>>>(new Map())
  const [textAt, setTextAt] = useState<{ x: number; y: number; p: DrawPoint } | null>(null)
  const [text, setText] = useState('')
  // the latest props for the chart's own event handlers (subscribed once)
  const live = useRef({ tool, drawColor, drawings, selectedDrawing, onDrawings, onSelectDrawing, times: [] as string[], bars: candles.bars })

  const times = useMemo(() => candles.bars.map(b => b.time), [candles])
  const mapper = useMemo(() => new TimeMapper(times), [times])
  const barByTime = useMemo(() => new Map(candles.bars.map(b => [b.time, b])), [candles])
  const indexByTime = useMemo(() => new Map(candles.bars.map((b, i) => [b.time, i])), [candles])
  const patternById = useMemo(() => new Map((analysis?.patterns ?? []).map(p => [p.id, p])), [analysis])
  live.current = { tool, drawColor, drawings, selectedDrawing, onDrawings, onSelectDrawing, times, bars: candles.bars }
  const comparing = compare.length > 0
  const style: ChartStyle = comparing ? 'line' : chartStyle         // comparing: the stock is one near-white line among lines

  // ---- create chart once
  useEffect(() => {
    const el = box.current!
    const pal = readPalette()
    const chart = createChart(el, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: pal.bg }, textColor: pal.muted, fontSize: 11,
        fontFamily: CHART_FONT, panes: { separatorColor: '#2a2a2a' }, attributionLogo: false },
      grid: { vertLines: { color: pal.grid, style: LineStyle.Dotted }, horzLines: { color: pal.grid, style: LineStyle.Dotted } },
      crosshair: { mode: CrosshairMode.Normal,
        vertLine: { color: alpha(pal.accent, 0.5), labelBackgroundColor: pal.accent },
        horzLine: { color: alpha(pal.accent, 0.5), labelBackgroundColor: pal.accent } },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.08, bottom: 0.22 } },
      timeScale: { borderVisible: false, rightOffset: 12, barSpacing: 7, minBarSpacing: 2 },
      handleScroll: SCROLL_ON, handleScale: SCALE_ON,      // the mouse wheel is handled below, the TradingView way
    })
    chartRef.current = chart
    const candle = chart.addSeries(CandlestickSeries, {
      upColor: pal.bull, downColor: pal.bear, borderVisible: false, wickUpColor: pal.bull, wickDownColor: pal.bear,
      priceLineVisible: true, lastValueVisible: true,
    })
    const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: 'vol', lastValueVisible: false, priceLineVisible: false })
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } })
    const line = (color: string, width = 1, style: LineStyle = LineStyle.Solid) =>
      chart.addSeries(LineSeries, { color, lineWidth: width as 1, lineStyle: style, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false })
    s.current = {
      candle, volume,
      close: chart.addSeries(LineSeries, { color: pal.blue, lineWidth: 2, priceLineVisible: true, lastValueVisible: true, crosshairMarkerVisible: true, visible: false }),
      zigzag: chart.addSeries(LineSeries, { color: pal.accent, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, visible: false }),
      ema21: line(pal.ema21), ema50: line(pal.ema50), ema200: line(pal.ema200, 2),
      bb_up: line(alpha(pal.muted, 0.7), 1, LineStyle.Dashed), bb_mid: line(alpha(pal.muted, 0.5), 1, LineStyle.Dotted),
      bb_lo: line(alpha(pal.muted, 0.7), 1, LineStyle.Dashed),
    }
    const ov = new PatternOverlay({ pane: 'main', patterns: [], highlightId: null, hoverId: null, zones: null, pools: null, profile: null, plans: [], buyZones: null }, pal, new TimeMapper([]))
    candle.attachPrimitive(ov)
    overlay.current = ov
    const dv = new DrawingsOverlay(new TimeMapper([]))
    candle.attachPrimitive(dv)
    draw.current = dv
    const evo = new EventsOverlay(new TimeMapper([]), pal)
    candle.attachPrimitive(evo)
    evOv.current = evo
    markers.current = createSeriesMarkers(candle, [])

    // a point on the chart: the bar under the pointer (clamped to the data) and its price, snapped to that bar's OHLC
    const pointAt = (x: number, y: number): DrawPoint | null => {
      const L = live.current
      const lg = chart.timeScale().coordinateToLogical(x)
      const price = candle.coordinateToPrice(y)
      if (lg == null || price == null || !L.times.length) return null
      const n = L.times.length
      let i = Math.max(0, Math.min(n - 1 + 500, Math.round(lg)))
      let time = labelAt(L.times, i)
      if (time == null) { i = n - 1; time = L.times[i] }          // past the end of an intraday / weekly series: the last bar
      const bar = L.bars[i]
      return { time, price: tidy(snapPrice(price, bar, v => candle.priceToCoordinate(v), y)) }
    }

    chart.subscribeCrosshairMove(param => {
      const id = typeof param.hoveredObjectId === 'string' ? param.hoveredObjectId : null
      // a two-point drawing being placed follows the pointer
      const d = draw.current?.state.draft
      if (d && param.point) {
        const p = pointAt(param.point.x, param.point.y)
        if (p) draw.current?.set({ draft: clicksRef.current >= 2 ? { ...d, p3: p } : { ...d, p2: p } })
      }
      draw.current?.set({ hover: id?.startsWith('draw:') ? id.slice(5) : null })
      const ev = id?.startsWith('ev:') ? id.slice(3) : null
      evOv.current?.set({ hover: ev })
      setEvHover(ev && param.point ? { key: ev, x: param.point.x, y: param.point.y } : null)
      const pid = id && !id.startsWith('draw:') && !ev ? id : null
      setHover(pid && param.point ? { id: pid, x: param.point.x, y: param.point.y } : null)
      overlay.current?.set({ hoverId: pid })
      rsiOverlay.current?.set({ hoverId: pid })
      const t = param.time != null ? barLabel(param.time) : undefined
      if (t) {
        const d = param.seriesData.get(candle) as { open: number; high: number; low: number; close: number } | undefined
        const v = param.seriesData.get(volume) as { value: number } | undefined      // the volume bar under the pointer
        if (d) setLegend({ time: t, o: d.open, h: d.high, l: d.low, c: d.close, v: v?.value ?? null, est: false })
      } else setLegend(null)
    })
    let placedAt = 0                                                // when the last drawing point was placed
    chart.subscribeClick(param => {
      const L = live.current
      const id = typeof param.hoveredObjectId === 'string' ? param.hoveredObjectId : null
      if (L.tool) return                                            // drawing: handled on pointer up below
      // the click that finished a drawing (the tool is already off by now) must not also select a pattern under it,
      // which would scroll the chart to that pattern and move where the next drawing goes
      if (Date.now() - placedAt < 600) return
      if (id?.startsWith('draw:')) { L.onSelectDrawing?.(id.slice(5)); return }
      L.onSelectDrawing?.(null)
      if (id?.startsWith('ev:')) {                                  // an event pin: select it (its impact window is shaded)
        const g = evOv.current?.group(id.slice(3))
        onEventRef.current?.(g ? g.marks[0].id : null)
        return
      }
      onEventRef.current?.(null)
      onSelectRef.current(id)
    })

    // placing a drawing: from the pointer itself, because the chart drops a click that follows another within about
    // half a second (it takes the pair for a double-click), which would lose the second point of a quick trendline
    const place = (x: number, y: number) => {
      const L = live.current
      if (!L.tool) return
      placedAt = Date.now()
      const p = pointAt(x, y)
      if (!p) return
      const d = draw.current?.state.draft
      const need = POINTS[L.tool]
      if (d) {
        if (need === 3 && clicksRef.current === 1) {                           // the second of three points: now the third follows the pointer
          clicksRef.current = 2
          draw.current?.set({ draft: { ...d, p2: p, p3: p } })
          return
        }
        const done = clicksRef.current >= 2 ? { ...d, p3: p } : { ...d, p2: p }
        clicksRef.current = 0
        draw.current?.set({ draft: null })
        L.onDrawings?.([...L.drawings, done].slice(-MAX_DRAWINGS), d.id)
      } else if (L.tool === 'text') {
        setText(''); setTextAt({ x, y, p })
      } else if (L.tool === 'long' || L.tool === 'short') {        // one click: stop 5% away, target at 2R, drag them after
        const i = L.times.indexOf(p.time)
        const right = labelAt(L.times, (i < 0 ? L.times.length - 1 : i) + POSITION_BARS) ?? L.times[L.times.length - 1]
        const nd = newPosition(L.tool, p, right, L.drawColor)
        L.onDrawings?.([...L.drawings, nd].slice(-MAX_DRAWINGS), nd.id)
      } else if (need > 1) {
        clicksRef.current = 1
        draw.current?.set({ draft: { id: newId(), kind: L.tool, p1: p, p2: p, color: L.drawColor } })
      } else {
        const nd: Drawing = { id: newId(), kind: L.tool, p1: p, color: L.drawColor }
        L.onDrawings?.([...L.drawings, nd].slice(-MAX_DRAWINGS), nd.id)
      }
    }
    let press: { x: number; y: number } | null = null

    // drag a drawing (or one of its end points) to move it; the chart doesn't pan meanwhile
    let drag: { hit: Hit; orig: Drawing; from: DrawPoint; idx: number } | null = null
    const down = (e: PointerEvent) => {
      const L = live.current
      if (e.button !== 0) return
      if (L.tool) { press = { x: e.clientX, y: e.clientY }; return }
      const r = el.getBoundingClientRect()
      const x = e.clientX - r.left, y = e.clientY - r.top
      const h = draw.current?.hit(x, y)
      const d = h ? L.drawings.find(z => z.id === h.id) : null
      const p = pointAt(x, y)
      if (!h || !d || !p) return
      if (d.locked) { L.onSelectDrawing?.(d.id); return }           // locked: it can be selected (and edited), not moved
      drag = { hit: h, orig: d, from: p, idx: L.times.indexOf(p.time) }
      chart.applyOptions({ handleScroll: false, handleScale: false })
      dragging = true
      L.onSelectDrawing?.(d.id)
    }
    const moved = (e: PointerEvent): Drawing | null => {
      if (!drag) return null
      const L = live.current
      const r = el.getBoundingClientRect()
      const p = pointAt(e.clientX - r.left, e.clientY - r.top)
      if (!p) return null
      const { hit, orig, from, idx } = drag
      if (hit.part !== 'body') return movePoint(orig, hit.part, p)
      const at = (t: string) => { const k = L.times.indexOf(t); return k >= 0 ? k : t > L.times[L.times.length - 1] ? indexPast(L.times, t) : null }
      const di = (at(p.time) ?? idx) - idx
      return shifted(orig, di, p.price - from.price, at, i => labelAt(L.times, i))
    }
    const move = (e: PointerEvent) => {
      const nd = moved(e)
      if (nd) draw.current?.set({ drawings: live.current.drawings.map(z => z.id === nd.id ? nd : z) })
    }
    const up = (e: PointerEvent) => {
      if (press) {                                                  // a tap, not a pan: place the point
        const moved = Math.hypot(e.clientX - press.x, e.clientY - press.y) > 5
        press = null
        const r = el.getBoundingClientRect()
        if (!moved && e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) place(e.clientX - r.left, e.clientY - r.top)
        return
      }
      if (!drag) return
      const nd = moved(e)
      const L = live.current
      chart.applyOptions({ handleScroll: SCROLL_ON, handleScale: SCALE_ON })
      dragging = false
      if (nd && JSON.stringify(nd) !== JSON.stringify(drag.orig)) L.onDrawings?.(L.drawings.map(z => z.id === nd.id ? nd : z), nd.id)
      drag = null
    }
    // ---- the mouse wheel, as on TradingView: over the price axis it stretches / squeezes the prices, over the date axis
    // it stretches / squeezes the bars (from the right edge), over the chart it zooms in and out around the pointer; a
    // sideways wheel (or Shift + wheel) scrolls through time. Double-click the price axis to go back to auto-scale.
    let dragging = false
    const wheel = (e: WheelEvent) => {
      if (dragging) return
      const r = el.getBoundingClientRect()
      const x = e.clientX - r.left, y = e.clientY - r.top
      const ts = chart.timeScale()
      const axisW = chart.priceScale('right').width()
      const axisH = ts.height()
      // a mouse wheel notch is ~100 (pixels) or 1-3 (lines): treat both the same, and keep trackpads smooth
      const unit = e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 400 : 1
      const dy = e.deltaY * unit, dx = e.deltaX * unit
      e.preventDefault()
      e.stopPropagation()
      if (x > r.width - axisW && y < r.height - axisH) {             // the price axis of the pane under the pointer
        const pane = chart.panes().find(p => { const b = p.getHTMLElement()?.getBoundingClientRect(); return b && e.clientY >= b.top && e.clientY <= b.bottom })
        const ps = pane ? pane.priceScale('right') : chart.priceScale('right')
        const vr = ps.getVisibleRange()
        if (!vr || !(vr.to > vr.from)) return
        const k = Math.exp(dy * 0.0015)                              // wheel down: more prices fit (bars squeezed)
        const log = ps.options().mode === PriceScaleMode.Logarithmic && vr.from > 0
        const [a, b] = log ? [Math.log(vr.from), Math.log(vr.to)] : [vr.from, vr.to]
        const mid = (a + b) / 2, half = Math.max((b - a) / 2 * k, Math.abs(mid) * 1e-6 + 1e-9)
        const [na, nb] = [mid - half, mid + half]
        ps.setVisibleRange(log ? { from: Math.exp(na), to: Math.exp(nb) } : { from: na, to: nb })
        return
      }
      const lr = ts.getVisibleLogicalRange()
      if (!lr) return
      const n = live.current.times.length
      const width = lr.to - lr.from
      if (e.shiftKey || Math.abs(dx) > Math.abs(dy)) {                // scroll through time
        const step = (e.shiftKey ? dy : dx) / Math.max(1, r.width - axisW) * width
        ts.setVisibleLogicalRange({ from: (lr.from + step) as Logical, to: (lr.to + step) as Logical })
        return
      }
      const k = Math.exp(dy * 0.0015)                                // wheel down: zoom out (more bars)
      const nw = Math.min(Math.max(width * k, 8), Math.max(n * 1.5, 60))
      if (y >= r.height - axisH) {                                    // the date axis: keep the right edge where it is
        ts.setVisibleLogicalRange({ from: (lr.to - nw) as Logical, to: lr.to })
        return
      }
      const at = ts.coordinateToLogical(Math.min(x, r.width - axisW)) ?? lr.to  // the chart: zoom around the pointer
      const f = (at - lr.from) / width
      ts.setVisibleLogicalRange({ from: (at - nw * f) as Logical, to: (at + nw * (1 - f)) as Logical })
    }
    el.addEventListener('wheel', wheel, { passive: false, capture: true })
    const dbl = (e: MouseEvent) => {
      if (live.current.tool) return
      const r = el.getBoundingClientRect()
      const h = draw.current?.hit(e.clientX - r.left, e.clientY - r.top)
      if (h) { e.preventDefault(); e.stopPropagation(); live.current.onSelectDrawing?.(h.id); onEditRef.current?.(h.id) }
    }
    el.addEventListener('dblclick', dbl, true)
    el.addEventListener('pointerdown', down, true)
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    // the theme is dark-only; re-read the tokens once styles have settled
    const t = window.setTimeout(() => setPalette(readPalette()), 300)
    if (handleRef) handleRef.current = {
      screenshot: () => chart.takeScreenshot(true, false),         // with the top layer: your drawings and the pattern labels
      scrollTo: (p: DrawPoint) => {
        const i = draw.current?.logicalOf(p)
        const lr = chart.timeScale().getVisibleLogicalRange()
        if (i == null || !lr) return
        const w = lr.to - lr.from
        chart.timeScale().setVisibleLogicalRange({ from: (i - w / 2) as Logical, to: (i + w / 2) as Logical })
      },
    }
    return () => {
      window.clearTimeout(t)
      el.removeEventListener('wheel', wheel, { capture: true })
      el.removeEventListener('dblclick', dbl, true)
      el.removeEventListener('pointerdown', down, true)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      if (handleRef) handleRef.current = null
      chart.remove(); chartRef.current = null
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // ---- theme changes
  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    chart.applyOptions({ layout: { background: { type: ColorType.Solid, color: palette.bg }, textColor: palette.muted },
      grid: { vertLines: { color: palette.grid }, horzLines: { color: palette.grid } } })
    s.current.close?.applyOptions({ color: palette.blue })
    s.current.zigzag?.applyOptions({ color: palette.accent })
    overlay.current?.set({}, undefined, palette)
    rsiOverlay.current?.set({}, undefined, palette)
  }, [palette])

  // ---- data
  useEffect(() => {
    const cs = s.current
    if (!cs.candle) return
    const intraday = candles.bars.length > 0 && candles.bars[0].time.length > 10
    chartRef.current?.applyOptions({ timeScale: { timeVisible: intraday, secondsVisible: false } })
    cs.candle.setData(candles.bars.map(b => ({
      time: ct(b.time), open: b.open, high: b.high, low: b.low, close: b.close,
      ...(b.est && style === 'candles' ? { color: alpha(b.close >= b.open ? palette.bull : palette.bear, 0.55) } : {}),
    })))
    cs.close?.setData(candles.bars.map(b => ({ time: ct(b.time), value: b.close })))
    cs.volume!.setData(candles.bars.map(b => ({ time: ct(b.time), value: b.volume, color: alpha(b.close >= b.open ? palette.bull : palette.bear, 0.35) })))
    for (const k of ['ema21', 'ema50', 'ema200', 'bb_up', 'bb_mid', 'bb_lo'])
      cs[k]?.setData((candles.indicators[k] ?? []).map(p => ({ time: ct(p.time), value: p.value })))
    overlay.current?.set({}, mapper)
    rsiOverlay.current?.set({}, mapper)
    draw.current?.set({}, mapper)
    evOv.current?.set({}, mapper)
    // reset the view only for a new stock / timeframe, not when the same series refreshes during the session
    const key = `${candles.symbol}|${candles.timeframe}|${candles.adjusted}`
    if (viewKey.current !== key) {
      viewKey.current = key
      const n = candles.bars.length
      chartRef.current?.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 150) as Logical, to: (n + 8) as Logical })
    }
  }, [candles, mapper, palette, style])

  // ---- candles or a close-price line. The candle series stays (it carries the drawings, markers and plan lines):
  // in line mode it is drawn transparent and left out of the price-scale range
  useEffect(() => {
    const cs = s.current
    if (!cs.candle) return
    const line = style === 'line'
    const clear = 'rgba(0,0,0,0)'
    cs.candle.applyOptions({
      upColor: line ? clear : palette.bull, downColor: line ? clear : palette.bear, wickUpColor: line ? clear : palette.bull, wickDownColor: line ? clear : palette.bear,
      priceLineVisible: !line, lastValueVisible: !line,
      autoscaleInfoProvider: line ? () => null : (base: () => unknown) => base() as never,
    })
    cs.close?.applyOptions({ visible: line, color: comparing ? COMPARE_MAIN : palette.blue, title: comparing ? (candles.symbol.includes(':') ? candles.symbol.split(':')[1] : candles.symbol.split('.')[0]) : '' })
  }, [style, palette, comparing, candles.symbol])

  // ---- your drawings (the draft of a two-point drawing ends when the tool changes)
  useEffect(() => { draw.current?.set({ drawings, selected: selectedDrawing }) }, [drawings, selectedDrawing])
  useEffect(() => { draw.current?.set({ draft: null }); clicksRef.current = 0; setTextAt(null) }, [tool])
  useEffect(() => { draw.current?.set({ alerted: alertedDrawings }) }, [alertedDrawings])
  // the ruler's label needs the bars: change, %, bars, calendar days and the volume traded in between
  useEffect(() => {
    const vols = candles.bars.map(b => b.volume)
    draw.current?.set({
      tf: candles.timeframe,
      rangeText: (d: Drawing) => {
        const r = rangeStats(d, times, vols)
        const parts = [`${r.change > 0 ? '+' : ''}${r.change}${r.pct != null ? ` (${r.pct > 0 ? '+' : ''}${r.pct}%)` : ''}`]
        if (r.bars != null) parts.push(`${Math.abs(r.bars)} bars`)
        if (r.days != null && candles.timeframe !== '1W' && times[0]?.length === 10) parts.push(`${Math.abs(r.days)} days`)
        if (r.volume) parts.push(`vol ${fmtVol(r.volume)}`)
        return parts.join(' · ')
      },
    })
  }, [candles, times])

  // ---- price scale: normal, logarithmic or % (comparison lines force %: each line from its first visible bar)
  const pct = scaleMode === 'pct' || compare.length > 0
  useEffect(() => {
    chartRef.current?.priceScale('right').applyOptions({
      mode: pct ? PriceScaleMode.Percentage : scaleMode === 'log' ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal })
  }, [scaleMode, pct])

  // ---- comparison lines on the same % scale
  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    const have = compareSeries.current
    for (const [id, se] of have) if (!compare.some(c => c.id === id)) { chart.removeSeries(se); have.delete(id) }
    for (const c of compare) {
      let se = have.get(c.id)
      if (!se) {
        se = chart.addSeries(LineSeries, { color: c.color, lineWidth: 2, priceLineVisible: false, lastValueVisible: true, title: c.label, crosshairMarkerVisible: true })
        have.set(c.id, se)
      }
      se.applyOptions({ color: c.color, title: c.label, lineStyle: [LineStyle.Solid, LineStyle.Dashed, LineStyle.Dotted][c.dash] })
      se.setData(alignTo(times, c.points).map(p => ({ time: ct(p.time), value: p.value })))
    }
  }, [compare, times])

  // ---- zig-zag swings: the line chart's closes, or the candles' highs and lows
  useEffect(() => {
    const z = s.current.zigzag
    if (!z) return
    z.applyOptions({ visible: layers.zigzag })
    z.setData(layers.zigzag ? zigzagPoints(candles.bars, style === 'line').map(p => ({ time: ct(p.time), value: p.value })) : [])
  }, [layers.zigzag, candles, style])

  // ---- indicator layers & panes
  useEffect(() => {
    const chart = chartRef.current, cs = s.current
    if (!chart) return
    for (const k of ['ema21', 'ema50', 'ema200']) cs[k]?.applyOptions({ visible: layers.ema && !pct })
    for (const k of ['bb_up', 'bb_mid', 'bb_lo']) cs[k]?.applyOptions({ visible: layers.bb && !pct })
    cs.volume?.applyOptions({ visible: layers.volume })

    const pal = palette
    const removeSeries = (k: string) => { if (cs[k]) { chart.removeSeries(cs[k]!); cs[k] = null } }
    // RSI pane
    if (layers.rsi && !cs.rsi) {
      const rsi = chart.addSeries(LineSeries, { color: pal.rsi, lineWidth: 1, priceLineVisible: false, lastValueVisible: true }, 1)
      rsi.createPriceLine({ price: 70, color: alpha(pal.bear, 0.6), lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: false, title: '' })
      rsi.createPriceLine({ price: 30, color: alpha(pal.bull, 0.6), lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: false, title: '' })
      const ro = new PatternOverlay({ pane: 'rsi', patterns: [], highlightId: null, hoverId: null, zones: null, pools: null, profile: null, plans: [] }, pal, mapper)
      rsi.attachPrimitive(ro)
      rsiOverlay.current = ro
      cs.rsi = rsi
    } else if (!layers.rsi) { removeSeries('rsi'); rsiOverlay.current = null }
    // MACD pane
    if (layers.macd && !cs.macd) {
      const pane = layers.rsi ? 2 : 1
      cs.macd_hist = chart.addSeries(HistogramSeries, { priceLineVisible: false, lastValueVisible: false }, pane)
      cs.macd = chart.addSeries(LineSeries, { color: pal.macd, lineWidth: 1, priceLineVisible: false, lastValueVisible: false }, pane)
      cs.macd_signal = chart.addSeries(LineSeries, { color: pal.macdSignal, lineWidth: 1, priceLineVisible: false, lastValueVisible: false }, pane)
    } else if (!layers.macd) { removeSeries('macd'); removeSeries('macd_signal'); removeSeries('macd_hist') }
    const ind = candles.indicators
    cs.rsi?.setData((ind.rsi ?? []).map(p => ({ time: ct(p.time), value: p.value })))
    cs.macd?.setData((ind.macd ?? []).map(p => ({ time: ct(p.time), value: p.value })))
    cs.macd_signal?.setData((ind.macd_signal ?? []).map(p => ({ time: ct(p.time), value: p.value })))
    cs.macd_hist?.setData((ind.macd_hist ?? []).map(p => ({ time: ct(p.time), value: p.value, color: alpha(p.value >= 0 ? pal.bull : pal.bear, 0.5) })))
    const panes = chart.panes()
    for (let i = 1; i < panes.length; i++) panes[i].setHeight(110)
  }, [layers.ema, layers.bb, layers.volume, layers.rsi, layers.macd, candles, mapper, palette, pct])

  // ---- overlays, markers, plan price lines
  useEffect(() => {
    const lv = analysis?.levels
    const raw = candles.adjusted === false
    const eng = analysis ? engines(analysis) : null
    const close = eng?.orig.close ?? 0
    // with raw (unadjusted) prices the drawings, computed on adjusted prices, would not line up
    const plans: DrawnPlan[] = []
    if (!raw && layers.plan && eng) {
      const worth = (r: typeof eng.orig | null) => !!r?.plan && (r.plan.actionable || ['BUY', 'HOLD', 'TRIM'].includes(r.verdict))
      const on = (e: 'original' | 'analyst' | 'smc') => engineMask[e] && (planEngine === 'both' || planEngine === e)
      if (on('original') && worth(eng.orig)) plans.push({ plan: eng.orig.plan!, tag: 'C', color: palette.plan })
      if (on('analyst') && worth(eng.anly)) plans.push({ plan: eng.anly!.plan!, tag: 'L', color: palette.planAnly })
      if (on('smc') && worth(eng.smc)) plans.push({ plan: eng.smc!.plan!, tag: 'S', color: palette.planSmc })
    }
    const conf = lv?.confluence
    const zoneOn = (k: string) => levelOverrides[k] ?? layers.zones
    const buyZones = raw || !conf || !engineMask.analyst ? null : [
      ...(conf.zone1 && zoneOn('zone1') ? [{ label: 'Buy zone 1', low: conf.zone1.low, high: conf.zone1.high, sources: conf.zone1.sources, kind: 'buy' as const }] : []),
      ...(conf.zone2 && zoneOn('zone2') ? [{ label: 'Buy zone 2', low: conf.zone2.low, high: conf.zone2.high, sources: conf.zone2.sources, kind: 'buy' as const }] : []),
      ...conf.sell_zones.slice(0, 3).flatMap((z, i) => (levelOverrides[`sell${i}`] ?? layers.sellz)
        ? [{ label: `Sell zone ${i + 1}`, low: z.low, high: z.high, sources: z.sources, kind: 'sell' as const }] : []),
    ]
    const drawn = raw ? [] : [...new Map([...visible.filter(p => p.category !== 'level'), ...levelPatterns(analysis?.patterns ?? [], layers, levelOverrides),
      ...smcPatterns(analysis?.patterns ?? [], layers, levelOverrides),
      ...visible.filter(p => p.category === 'level' && p.id === highlightId)].map(p => [p.id, p])).values()]
      // an engine switched off hides its drawings (a pattern selected on purpose stays)
      .filter(p => engineMask[engineOf(p)] || p.id === highlightId)
    overlay.current?.set({
      patterns: drawn, highlightId,
      // draw only the 6 zones nearest to price (the full list is in the level ladder)
      zones: !raw && engineMask.original && layers.sr && lv ? [...lv.zones].sort((x, y) => Math.abs(x.price - close) - Math.abs(y.price - close)).slice(0, 6) : null,
      pools: !raw && engineMask.original && layers.pools ? lv?.pools ?? null : null,
      profile: !raw && engineMask.original && layers.vp ? lv?.volume_profile ?? null : null,
      anchored: !raw && engineMask.analyst && (levelOverrides.avp ?? layers.avp) ? lv?.anchored_profile ?? null : null,
      plans, buyZones,
      sessions: !raw && engineMask.smc && (levelOverrides.sess ?? layers.sess) ? sessionWindows(times, candles.timeframe) : null,
    })
    rsiOverlay.current?.set({ patterns: drawn.filter(p => p.lines.some(l => l.pane === 'rsi')), highlightId })

    // markers (snapped to existing bar times)
    const ms: SeriesMarker<Time>[] = []
    if (layers.events) for (const ev of candles.events ?? []) {
      const idx = mapper.toLogical(ev.time)
      if (idx == null || idx >= times.length) continue
      if (ev.kind === 'move') {              // a world stock's big move (GLB): the news tab lists the headlines around it
        const up = !ev.text.startsWith('-') && !ev.text.startsWith('−')
        ms.push({ time: ct(times[idx]), position: up ? 'belowBar' : 'aboveBar', shape: up ? 'arrowUp' : 'arrowDown', color: up ? palette.bull : palette.bear, text: ev.text })
        continue
      }
      ms.push({ time: ct(times[idx]), position: 'aboveBar', shape: 'square', color: palette.accent, text: ev.text + (ev.applied ? ' (adj.)' : '') })
    }
    for (const p of drawn) {
      for (const m of p.markers) {
        const idx = mapper.toLogical(m.time)
        if (idx == null || idx >= times.length) continue
        const col = p.direction === 'bullish' ? palette.bull : p.direction === 'bearish' ? palette.bear : palette.neutral
        ms.push({ time: ct(times[idx]), position: m.position, shape: m.shape, color: col, text: m.text, size: p.id === highlightId ? 1.6 : 1, id: p.id })
      }
    }
    ms.sort((a, b) => (typeof a.time === 'number' && typeof b.time === 'number' ? a.time - b.time : String(a.time).localeCompare(String(b.time))))
    markers.current?.setMarkers(ms)

    // plan price lines with axis labels; "C:" = Classic, "L:" = Levels, "S:" = SMC engine
    const candle = s.current.candle
    if (candle) {
      priceLines.current.forEach(pl => candle.removePriceLine(pl))
      priceLines.current = []
      const add = (price: number, color: string, title: string, style = LineStyle.Solid, width = 1) =>
        priceLines.current.push(candle.createPriceLine({ price, color, title, lineStyle: style, lineWidth: width as 1, axisLabelVisible: true }))
      for (const { plan, tag, color } of plans) {
        const style = tag === 'L' ? LineStyle.Dashed : tag === 'S' ? LineStyle.LargeDashed : LineStyle.Solid
        if (plan.trigger) add(plan.trigger, palette.warn, `${tag}: Trigger`, LineStyle.Dashed, 2)
        add(plan.ideal, color, `${tag}: Limit`, style, 2)
        if (plans.length === 1) add(plan.max_chase, palette.warn, `${tag}: Max chase`, LineStyle.Dotted)
        add(plan.stop, palette.bear, `${tag}: Stop ${plan.stop_net_pct.toFixed(1)}%`, style, 2)
        plan.targets.slice(0, plans.length > 1 ? 2 : 3).forEach(t => add(t.price, color, `${tag}: ${t.label} +${t.net_pct.toFixed(1)}%`, LineStyle.Dotted))
      }
      const rv = eng?.orig.position_review ?? eng?.anly?.position_review ?? eng?.smc?.position_review
      if (rv) {
        priceLines.current.push(candle.createPriceLine({ price: rv.entry, color: palette.accent, title: 'Entry', lineStyle: LineStyle.Solid, lineWidth: 1, axisLabelVisible: true }))
        if (rv.suggested_stop) priceLines.current.push(candle.createPriceLine({ price: rv.suggested_stop, color: palette.bear, title: 'Trail stop', lineStyle: LineStyle.Solid, lineWidth: 2, axisLabelVisible: true }))
      }
    }
  }, [visible, highlightId, layers, analysis, mapper, times, palette, candles, planEngine, levelOverrides, engineMask])

  // ---- the breakout watcher's levels: dotted lines with axis labels, in the breakout colours (used nowhere else)
  const watchLines = useRef<IPriceLine[]>([])
  useEffect(() => {
    const candle = s.current.candle
    if (!candle) return
    watchLines.current.forEach(pl => { try { candle.removePriceLine(pl) } catch { /* series replaced */ } })
    watchLines.current = []
    const css = getComputedStyle(document.documentElement)
    const col = (d: 'up' | 'down') => css.getPropertyValue(d === 'up' ? '--brk-up' : '--brk-down').trim() || (d === 'up' ? '#00e5ff' : '#ff2bd6')
    for (const w of watchLevels) {
      watchLines.current.push(candle.createPriceLine({ price: w.price, color: col(w.dir), title: w.label, lineStyle: LineStyle.SparseDotted,
                                                       lineWidth: 1, axisLabelVisible: true }))
    }
  }, [watchLevels, candles])

  // ---- live quote updates today's candle (daily) or the current intraday bucket
  const liveBar = useRef<{ time: string; open: number; high: number; low: number; close: number } | null>(null)
  useEffect(() => { liveBar.current = null }, [candles])
  useEffect(() => {
    if (!quote || !candles.bars.length) return
    const last = candles.bars[candles.bars.length - 1]
    if (candles.timeframe === '1D') {
      if (quote.time < last.time) return
      const bar = { time: quote.time, open: quote.open, high: quote.high, low: quote.low, close: quote.close }
      s.current.candle?.update(bar)
      s.current.close?.update({ time: quote.time, value: quote.close })
      if (quote.volume != null) s.current.volume?.update({ time: quote.time, value: quote.volume, color: alpha(quote.close >= quote.open ? palette.bull : palette.bear, 0.35) })
      return
    }
    const step = TF_MIN[candles.timeframe]
    if (!step || !quote.last_trade) return
    // the session bucket the last trade falls in (buckets start at the 09:30 open)
    const mins = +quote.last_trade.slice(0, 2) * 60 + +quote.last_trade.slice(3, 5)
    const rel = Math.max(0, Math.min(SESSION_CLOSE - SESSION_OPEN - 1, mins - SESSION_OPEN))
    const start = SESSION_OPEN + Math.floor(rel / step) * step
    const t = `${quote.time} ${String(Math.floor(start / 60)).padStart(2, '0')}:${String(start % 60).padStart(2, '0')}`
    if (t < last.time) return
    const base = liveBar.current?.time === t ? liveBar.current : t === last.time ? { ...last } : { time: t, open: quote.close, high: quote.close, low: quote.close, close: quote.close }
    const bar = { time: t, open: base.open, high: Math.max(base.high, quote.close), low: Math.min(base.low, quote.close), close: quote.close }
    liveBar.current = bar
    s.current.candle?.update({ ...bar, time: ct(t) })
    s.current.close?.update({ time: ct(t), value: bar.close })
  }, [quote, candles, palette])

  // ---- the event layer: what the switches let through, the selection, and room for the pin strip
  const shownEvents = useMemo(() => eventsShown(events, layers), [events, layers])
  useEffect(() => {
    evOv.current?.set({ marks: shownEvents, first: times[0] ?? null, selected: selectedEvent, window: eventWindow }, mapper, palette)
    chartRef.current?.priceScale('right').applyOptions({ scaleMargins: { top: 0.08, bottom: shownEvents.length ? 0.32 : 0.22 } })
  }, [shownEvents, selectedEvent, eventWindow, mapper, palette, times])

  // ---- zoom to a selected pattern (or event)
  useEffect(() => {
    if (!focus) return
    if (focus.id.startsWith('ev:')) {
      const m = events.find(e => e.id === focus.id)
      const a = m ? mapper.toLogical(m.realized?.session ?? m.time) : null
      if (a != null) chartRef.current?.timeScale().setVisibleLogicalRange({ from: (a - 45) as Logical, to: (a + 35) as Logical })
      return
    }
    const p = patternById.get(focus.id)
    if (!p) return
    const a = mapper.toLogical(p.start), b = mapper.toLogical(p.end)
    if (a == null || b == null) return
    const pad = Math.max(10, (b - a) * 0.4)
    chartRef.current?.timeScale().setVisibleLogicalRange({ from: (a - pad) as Logical, to: (b + pad + 6) as Logical })
  }, [focus, mapper, patternById, events])

  const hp = hover ? patternById.get(hover.id) : null
  const shown = legend ?? (candles.bars.length ? (() => { const b = candles.bars[candles.bars.length - 1]; return { time: b.time, o: b.open, h: b.high, l: b.low, c: b.close, v: b.volume, est: b.est } })() : null)
  const est = shown ? barByTime.get(shown.time)?.est : false
  const shownVol = shown ? shown.v ?? barByTime.get(shown.time)?.volume ?? null : null
  const prevClose = shown ? (() => { const i = indexByTime.get(shown.time); return i ? candles.bars[i - 1].close : null })() : null
  const chg = shown && prevClose ? (shown.c / prevClose - 1) * 100 : null

  return (
    <div className="relative h-full w-full">
      <div ref={box} className="absolute inset-0" />
      {shown && (
        <div className="pointer-events-none absolute left-2 top-1.5 z-10 flex flex-wrap gap-x-3 text-[11px] text-muted num">
          <span>{shown.time}</span>
          <span>O <b className="text-fg">{fmt(shown.o)}</b>{est ? '*' : ''}</span>
          <span>H <b className="text-fg">{fmt(shown.h)}</b></span>
          <span>L <b className="text-fg">{fmt(shown.l)}</b></span>
          <span>C <b className="text-fg">{fmt(shown.c)}</b></span>
          {chg != null && <b className={chg > 0 ? 'text-bull' : chg < 0 ? 'text-bear' : 'text-fg'}>{chg > 0 ? '+' : ''}{chg.toFixed(2)}%</b>}
          {shownVol != null && <span>Vol <b className="text-fg" title={shownVol.toLocaleString('en-US')}>{fmtBig(shownVol)}</b></span>}
          {est && <span title="CSE history doesn't include opening prices; open ≈ previous close">* open estimated</span>}
        </div>
      )}
      {textAt && (
        <form className="absolute z-30 flex gap-1" style={{ left: Math.min(textAt.x, (box.current?.clientWidth ?? 400) - 230), top: Math.max(0, textAt.y - 34) }}
              onSubmit={e => {
                e.preventDefault()
                const L = live.current
                if (text.trim()) {
                  const nd: Drawing = { id: newId(), kind: 'text', p1: textAt.p, text: text.trim().slice(0, 80), color: L.drawColor }
                  L.onDrawings?.([...L.drawings, nd].slice(-MAX_DRAWINGS), nd.id)
                }
                setTextAt(null)
              }}>
          <input autoFocus className="input w-48 !py-0.5 text-[12px]" value={text} maxLength={80} placeholder="Note on the chart, Enter to place"
                 aria-label="Text to place on the chart" onChange={e => setText(e.target.value)} onKeyDown={e => { if (e.key === 'Escape') setTextAt(null) }} />
          <button className="btn btn-primary !py-0">OK</button>
        </form>
      )}
      {tool && (
        <div className="pointer-events-none absolute bottom-2 left-2 z-10 bg-black/80 px-1.5 py-0.5 text-[11px] text-yellow">
          {tool === 'hline' ? 'Click a price for a horizontal line' : tool === 'trend' ? 'Click the start, then the end of the trendline'
            : tool === 'rect' ? 'Click one corner, then the opposite corner' : 'Click where the note goes'} · snaps to the bar's high / low / open / close · Esc to stop
        </div>
      )}
      {evHover && (() => {
        const g = evOv.current?.group(evHover.key)
        if (!g) return null
        const w = Math.min(340, (box.current?.clientWidth ?? 400) - 16)
        return (
          <div className="pointer-events-none absolute z-20 border border-amber/60 bg-black p-2 text-xs shadow-xl" style={{ width: w,
            left: Math.max(4, Math.min(evHover.x + 14, (box.current?.clientWidth ?? 600) - w - 8)), top: Math.max(4, Math.min(evHover.y - 10, (box.current?.clientHeight ?? 400) - 230)) }}>
            <EventPeek marks={g.marks} window={eventWindow} />
            <div className="mt-1 text-[10px] text-muted">Click for the impact window and details</div>
          </div>
        )
      })()}
      {hp && hover && (
        <div className="pointer-events-none absolute z-20 w-72 border border-amber/60 bg-black p-2.5 text-xs shadow-xl"
             style={{ left: Math.min(hover.x + 14, (box.current?.clientWidth ?? 600) - 300), top: Math.max(4, hover.y - 10) }}>
          <div className="mb-1 flex items-center justify-between gap-2">
            <b className={hp.direction === 'bullish' ? 'text-bull' : hp.direction === 'bearish' ? 'text-bear' : 'text-neutral'}>{hp.name}</b>
            <span className="chip bg-panel-2 text-muted">{hp.status} · {hp.priority.toFixed(0)}</span>
          </div>
          <div className="mb-1 text-muted num">
            {Object.entries(hp.levels).map(([k, v]) => <span key={k} className="mr-2">{k}: <b className="text-fg">{fmt(v)}</b></span>)}
          </div>
          <div className="leading-snug text-fg/90">{hp.explanation.length > 260 ? hp.explanation.slice(0, 260) + '…' : hp.explanation}</div>
          <div className="mt-1 text-[10px] text-muted">Click to select</div>
        </div>
      )}
    </div>
  )
}
