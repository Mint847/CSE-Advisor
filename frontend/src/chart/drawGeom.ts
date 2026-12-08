// Your own drawings: the data shape and the pure geometry (snapping, shapes, hit-testing, moving, Fibonacci, channels,
// pitchforks, the ruler and the long/short position box, saved drawing sets). No chart imports, so the unit tests run
// under plain Node; drawings.ts holds the chart primitive that paints them.
//
// 7 Dec 2026: TradingView-style tools (ray, extended line, horizontal ray, vertical line, arrow, Fib retracement and
// extension, parallel channel, pitchfork, price/date range, long and short position), per-drawing settings (width,
// dash, extend, price tag, label, timeframes, hide, lock, name) and named sets of drawings per stock.

export type DrawKind =
  | 'hline' | 'hray' | 'vline' | 'trend' | 'ray' | 'xline' | 'arrow'
  | 'rect' | 'text'
  | 'fib' | 'fibext'
  | 'channel' | 'pitchfork'
  | 'range' | 'long' | 'short'
export interface DrawPoint { time: string; price: number }
export type DrawDash = 'solid' | 'dash' | 'dot'
export type DrawTfs = 'all' | 'daily' | 'intraday'
export interface DrawStyle {
  width?: 1 | 2 | 3
  dash?: DrawDash
  extendL?: boolean
  extendR?: boolean
  showPrice?: boolean        // a price tag at the right edge (lines)
  label?: string             // text written along the line
}
export interface Drawing {
  id: string
  kind: DrawKind
  p1: DrawPoint
  p2?: DrawPoint
  p3?: DrawPoint
  text?: string
  color: string
  style?: DrawStyle
  tfs?: DrawTfs              // which timeframes it shows on (default all)
  hidden?: boolean
  locked?: boolean           // can be selected but not moved
  name?: string
  levels?: number[]          // Fibonacci levels shown (default FIB_LEVELS / FIBEXT_LEVELS)
}

/** How many clicks place each tool. Long / short take one: the stop and target start 5% / 2R away and are dragged. */
export const POINTS: Record<DrawKind, 1 | 2 | 3> = {
  hline: 1, hray: 1, vline: 1, text: 1, long: 1, short: 1,
  trend: 2, ray: 2, xline: 2, arrow: 2, rect: 2, fib: 2, range: 2,
  fibext: 3, channel: 3, pitchfork: 3,
}
export const KIND_LABEL: Record<DrawKind, string> = {
  hline: 'Horizontal line', hray: 'Horizontal ray', vline: 'Vertical line', trend: 'Trendline', ray: 'Ray', xline: 'Extended line',
  arrow: 'Arrow', rect: 'Box', text: 'Note', fib: 'Fib retracement', fibext: 'Fib extension', channel: 'Parallel channel',
  pitchfork: 'Pitchfork', range: 'Price & date range', long: 'Long position', short: 'Short position',
}
export const KIND_ICON: Record<DrawKind, string> = {
  hline: '─', hray: '├', vline: '│', trend: '╱', ray: '↗', xline: '⟋', arrow: '➚', rect: '▭', text: 'T',
  fib: 'Ƒ', fibext: 'Ƒ+', channel: '⫽', pitchfork: 'Ψ', range: '⇕', long: '▲', short: '▼',
}
/** Tools whose drawing is a line that can be extended left / right and carry a label. */
export const LINE_KINDS: DrawKind[] = ['trend', 'ray', 'xline', 'arrow', 'channel']
export const DRAW_COLORS = ['#ffa028', '#5aa9ff', '#4af6c3', '#ff433d', '#f0f0f0']   // amber, blue, cyan, red, white
export const MAX_DRAWINGS = 200
export const MAX_SETS = 10
export const FIB_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1]
export const FIBEXT_LEVELS = [0, 0.382, 0.618, 1, 1.272, 1.618, 2.618]
export const FIB_CHOICES = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.272, 1.414, 1.618, 2, 2.618, 3.618, 4.236]
export const POSITION_STOP_PCT = 5            // a new long / short: stop 5% away, target at 2R
export const POSITION_RR = 2
export const POSITION_BARS = 20               // and the box 20 bars wide

let seq = 0
export const newId = () => `d${Date.now().toString(36)}${(seq++).toString(36)}`

// ---------------------------------------------------------------- pure geometry (tested)
export interface Px { x: number; y: number }
export interface Box { x1: number; y1: number; x2: number; y2: number }

/** Distance from point p to the segment a-b, in pixels. */
export function segDist(p: Px, a: Px, b: Px): number {
  const dx = b.x - a.x, dy = b.y - a.y
  const len2 = dx * dx + dy * dy
  const t = len2 ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / len2)) : 0
  return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy))
}

/** "Magnet": the bar's open, high, low or close nearest the pointer, if it is within `px` pixels; else the pointer's price. */
export function snapPrice(price: number, bar: { open: number; high: number; low: number; close: number } | undefined,
  toY: (p: number) => number | null, y: number, px = 8): number {
  if (!bar) return price
  let best = price, bestD = px
  for (const v of [bar.open, bar.high, bar.low, bar.close]) {
    const yy = toY(v)
    if (yy == null) continue
    const d = Math.abs(yy - y)
    if (d <= bestD) { best = v; bestD = d }
  }
  return best
}

/** Round a price to a sensible number of decimals for its size (no 21.534781 on a chart). */
export function tidy(price: number): number {
  const a = Math.abs(price)
  const nd = a >= 1000 ? 1 : a >= 10 ? 2 : a >= 1 ? 3 : 4
  return Math.round(price * 10 ** nd) / 10 ** nd
}

/** Does the line extend past its first / second point? (A ray always to the right, an extended line both ways.) */
export function extendsOf(d: Drawing): { l: boolean; r: boolean } {
  return { l: d.kind === 'xline' || !!d.style?.extendL, r: d.kind === 'ray' || d.kind === 'xline' || !!d.style?.extendR }
}

/** The segment a-b, stretched to the edges of a w x h pane on the sides that extend (vertical lines span the height). */
export function extendSeg(a: Px, b: Px, l: boolean, r: boolean, w: number, h: number): [Px, Px] {
  if (!l && !r) return [a, b]
  const dx = b.x - a.x, dy = b.y - a.y
  if (!dx && !dy) return [a, b]
  let t0 = -Infinity, t1 = Infinity
  for (const [p, d, hi] of [[a.x, dx, w], [a.y, dy, h]] as const) {
    if (!d) continue
    const u = (0 - p) / d, v = (hi - p) / d
    t0 = Math.max(t0, Math.min(u, v)); t1 = Math.min(t1, Math.max(u, v))
  }
  const s = l && Number.isFinite(t0) ? Math.min(0, t0) : 0
  const e = r && Number.isFinite(t1) ? Math.max(1, t1) : 1
  return [{ x: a.x + dx * s, y: a.y + dy * s }, { x: a.x + dx * e, y: a.y + dy * e }]
}

/** The price of each Fibonacci level. Retracement: 0 at the second point, 1 at the first (as TradingView draws it).
 *  Extension: 0 at the third point, 1 one full first move (p1 -> p2) beyond it. */
export function fibPrices(d: Drawing): { level: number; price: number }[] {
  const { p1, p2, p3 } = d
  if (!p2) return []
  const levels = d.levels ?? (d.kind === 'fibext' ? FIBEXT_LEVELS : FIB_LEVELS)
  if (d.kind === 'fibext') {
    if (!p3) return []
    return levels.map(level => ({ level, price: tidy(p3.price + (p2.price - p1.price) * level) }))
  }
  return levels.map(level => ({ level, price: tidy(p2.price + (p1.price - p2.price) * level) }))
}

/** The y of the line a-b at x (a vertical line: a.y). */
const yOn = (a: Px, b: Px, x: number) => (b.x === a.x ? a.y : a.y + (b.y - a.y) * (x - a.x) / (b.x - a.x))

/** A parallel channel: the line a-b, its parallel through c, and the dotted midline. */
export function channelLines(a: Px, b: Px, c: Px): { main: [Px, Px]; par: [Px, Px]; mid: [Px, Px] } {
  const dy = c.y - yOn(a, b, c.x)
  const sh = (p: Px, k: number): Px => ({ x: p.x, y: p.y + dy * k })
  return { main: [a, b], par: [sh(a, 1), sh(b, 1)], mid: [sh(a, 0.5), sh(b, 0.5)] }
}

/** Andrews pitchfork: the median from the pivot a through the middle of b-c, and the two tines through b and c parallel to it. */
export function pitchforkLines(a: Px, b: Px, c: Px): { median: [Px, Px]; upper: [Px, Px]; lower: [Px, Px] } {
  const m = { x: (b.x + c.x) / 2, y: (b.y + c.y) / 2 }
  const v = { x: m.x - a.x, y: m.y - a.y }
  return { median: [a, m], upper: [b, { x: b.x + v.x, y: b.y + v.y }], lower: [c, { x: c.x + v.x, y: c.y + v.y }] }
}

export interface RangeStats { change: number; pct: number | null; bars: number | null; days: number | null; volume: number | null }
/** The ruler: price change, %, bars and calendar days between its two points, and the volume traded in between. */
export function rangeStats(d: Drawing, times: string[], volumes?: (number | null | undefined)[]): RangeStats {
  const p2 = d.p2 ?? d.p1
  const change = tidy(p2.price - d.p1.price)
  const pct = d.p1.price ? Math.round((p2.price - d.p1.price) / Math.abs(d.p1.price) * 10000) / 100 : null
  const i = times.indexOf(d.p1.time), j = times.indexOf(p2.time)
  const bars = i >= 0 && j >= 0 ? j - i : null
  const t1 = Date.parse(d.p1.time.slice(0, 10)), t2 = Date.parse(p2.time.slice(0, 10))
  const days = Number.isFinite(t1) && Number.isFinite(t2) ? Math.round((t2 - t1) / 86400000) : null
  let volume: number | null = null
  if (volumes && i >= 0 && j >= 0) {
    volume = 0
    for (let k = Math.min(i, j); k <= Math.max(i, j); k++) volume += volumes[k] ?? 0
  }
  return { change, pct, bars, days, volume }
}

export interface PositionStats { entry: number; stop: number; target: number; risk: number; reward: number; rr: number | null; stopPct: number; targetPct: number; valid: boolean }
/** A long / short position box: p1 = entry, p2 = stop, p3 = target. Valid when the stop and target sit on the right sides. */
export function positionStats(d: Drawing): PositionStats {
  const entry = d.p1.price, stop = d.p2?.price ?? entry, target = d.p3?.price ?? entry
  const risk = Math.abs(entry - stop), reward = Math.abs(target - entry)
  const pct = (v: number) => (entry ? Math.round((v - entry) / Math.abs(entry) * 10000) / 100 : 0)
  const valid = d.kind === 'short' ? stop > entry && target < entry : stop < entry && target > entry
  return { entry, stop, target, risk: tidy(risk), reward: tidy(reward), rr: risk ? Math.round(reward / risk * 100) / 100 : null,
    stopPct: pct(stop), targetPct: pct(target), valid }
}

/** A new long / short at `p`: stop POSITION_STOP_PCT away, target at POSITION_RR times the risk, box `rightTime` wide. */
export function newPosition(kind: 'long' | 'short', p: DrawPoint, rightTime: string, color: string): Drawing {
  const sgn = kind === 'long' ? 1 : -1
  const risk = p.price * POSITION_STOP_PCT / 100
  return { id: newId(), kind, p1: p, color,
    p2: { time: rightTime, price: tidy(p.price - sgn * risk) }, p3: { time: rightTime, price: tidy(p.price + sgn * risk * POSITION_RR) } }
}

/** Does a drawing show on this timeframe? ('daily' = 1D and 1W; 'intraday' = the minute and hour bars.) */
export function visibleIn(d: Drawing, tf: string): boolean {
  if (d.hidden) return false
  const daily = tf === '1D' || tf === '1W'
  return !d.tfs || d.tfs === 'all' || (d.tfs === 'daily' ? daily : !daily)
}

// ---------------------------------------------------------------- shapes and hit-testing
export interface Shape { segs: [Px, Px][]; boxes: Box[]; handles: Px[] }
export interface Placed { d: Drawing; a: Px; b: Px | null; c?: Px | null; w: number; shape?: Shape }   // pixel positions (w = text width)

const norm = (a: Px, b: Px): Box => ({ x1: Math.min(a.x, b.x), y1: Math.min(a.y, b.y), x2: Math.max(a.x, b.x), y2: Math.max(a.y, b.y) })

/** Where a drawing's lines and filled boxes are on a w x h pane (`toY` turns a price into a y, for the Fibonacci levels). */
export function shapeOf(d: Drawing, a: Px, b: Px | null, c: Px | null, w: number, h: number, toY?: (price: number) => number | null): Shape {
  const segs: [Px, Px][] = [], boxes: Box[] = [], handles: Px[] = []
  const ext = extendsOf(d)
  switch (d.kind) {
    case 'hline': segs.push([{ x: 0, y: a.y }, { x: w, y: a.y }]); break
    case 'hray': segs.push([a, { x: w, y: a.y }]); handles.push(a); break
    case 'vline': segs.push([{ x: a.x, y: 0 }, { x: a.x, y: h }]); break
    case 'text': break
    case 'trend': case 'ray': case 'xline': case 'arrow':
      if (b) { segs.push(extendSeg(a, b, ext.l, ext.r, w, h)); handles.push(a, b) }
      break
    case 'rect': case 'range':
      if (b) { boxes.push(norm(a, b)); handles.push(a, b) }
      break
    case 'fib': case 'fibext': {
      if (!b) break
      handles.push(a, b)
      if (d.kind === 'fibext') { if (!c) break; handles.push(c); segs.push([a, b], [b, c]) } else segs.push([a, b])
      const x1 = d.kind === 'fibext' ? c!.x : Math.min(a.x, b.x)
      const x2 = ext.r ? w : d.kind === 'fibext' ? c!.x + Math.max(40, Math.abs(b.x - a.x)) : Math.max(a.x, b.x)
      const x0 = ext.l ? 0 : x1
      for (const f of fibPrices(d)) {
        const y = toY?.(f.price)
        if (y != null) segs.push([{ x: x0, y }, { x: x2, y }])
      }
      break
    }
    case 'channel': {
      if (!b) break
      handles.push(a, b)
      if (!c) { segs.push(extendSeg(a, b, ext.l, ext.r, w, h)); break }
      handles.push(c)
      const ch = channelLines(a, b, c)
      for (const s of [ch.main, ch.par, ch.mid]) segs.push(extendSeg(s[0], s[1], ext.l, ext.r, w, h))
      break
    }
    case 'pitchfork': {
      if (!b) break
      handles.push(a, b)
      if (!c) { segs.push([a, b]); break }
      handles.push(c)
      const pf = pitchforkLines(a, b, c)
      for (const s of [pf.median, pf.upper, pf.lower]) segs.push(extendSeg(s[0], s[1], false, true, w, h))
      segs.push([b, c])
      break
    }
    case 'long': case 'short': {
      const right = Math.max(b?.x ?? a.x, c?.x ?? a.x, a.x + 60)
      if (c) boxes.push(norm({ x: a.x, y: a.y }, { x: right, y: c.y }))      // target zone
      if (b) boxes.push(norm({ x: a.x, y: a.y }, { x: right, y: b.y }))      // stop zone
      handles.push(a)
      if (b) handles.push({ x: right, y: b.y })
      if (c) handles.push({ x: right, y: c.y })
      break
    }
  }
  return { segs, boxes, handles }
}

export interface Hit { id: string; part: 'body' | 'p1' | 'p2' | 'p3' }

/** Which drawing (and which part of it) is under the pointer. Handles win over bodies; the newest drawing wins. */
export function hitTest(placed: Placed[], p: Px, tol = 6): Hit | null {
  const shapes = placed.map(pl => pl.shape ?? shapeOf(pl.d, pl.a, pl.b, pl.c ?? null, 1e5, 1e5))
  for (let i = placed.length - 1; i >= 0; i--) {
    const hs = shapes[i].handles
    const parts: Hit['part'][] = ['p1', 'p2', 'p3']
    for (let k = hs.length - 1; k >= 0; k--)
      if (Math.hypot(p.x - hs[k].x, p.y - hs[k].y) <= tol + 2) return { id: placed[i].d.id, part: parts[k] }
  }
  for (let i = placed.length - 1; i >= 0; i--) {
    const { d, a, w } = placed[i]
    const sh = shapes[i]
    if (d.kind === 'text') {
      if (p.x >= a.x - 4 && p.x <= a.x + w + 4 && p.y >= a.y - 16 && p.y <= a.y + 4) return { id: d.id, part: 'body' }
      continue
    }
    if (sh.segs.some(([u, v]) => segDist(p, u, v) <= tol)) return { id: d.id, part: 'body' }
    if (sh.boxes.some(bx => p.x >= bx.x1 - tol && p.x <= bx.x2 + tol && p.y >= bx.y1 - tol && p.y <= bx.y2 + tol)) return { id: d.id, part: 'body' }
  }
  return null
}

/** Move a whole drawing by a number of bars and a price difference (bar labels come from `labelAt`). */
export function shifted(d: Drawing, dBars: number, dPrice: number, indexOf: (t: string) => number | null, labelAt: (i: number) => string | null): Drawing {
  const mv = (p: DrawPoint): DrawPoint => {
    const i = indexOf(p.time)
    const t = i == null ? null : labelAt(i + dBars)
    return { time: t ?? p.time, price: tidy(p.price + dPrice) }
  }
  return { ...d, p1: mv(d.p1), p2: d.p2 ? mv(d.p2) : undefined, p3: d.p3 ? mv(d.p3) : undefined }
}

/** Drag one handle. A position box's stop and target share the box's right edge; its entry moves the whole box sideways. */
export function movePoint(d: Drawing, part: 'p1' | 'p2' | 'p3', p: DrawPoint): Drawing {
  if (d.kind === 'long' || d.kind === 'short') {
    if (part === 'p1') return { ...d, p1: p }
    const other = part === 'p2' ? 'p3' : 'p2'
    return { ...d, [part]: p, [other]: d[other] ? { ...d[other]!, time: p.time } : undefined }
  }
  return { ...d, [part]: p }
}

// ---------------------------------------------------------------- bar labels past the last bar
const DAY = 86400000
/** Label of bar `i`: inside the data its own label; past the end of a daily series the weekdays that follow (so rays,
 *  Fib extensions and position boxes can reach into the future); otherwise null. */
export function labelAt(times: string[], i: number): string | null {
  if (i < 0) return null
  if (i < times.length) return times[i]
  const n = times.length
  if (n < 2 || times[n - 1].length !== 10) return null
  const last = Date.parse(times[n - 1]), prev = Date.parse(times[n - 2])
  if (!Number.isFinite(last) || !Number.isFinite(prev) || (last - prev) / DAY > 4) return null   // daily bars only (not weekly)
  let t = last, k = i - (n - 1)
  while (k > 0) {
    t += DAY
    const wd = new Date(t).getUTCDay()
    if (wd !== 0 && wd !== 6) k--
  }
  return new Date(t).toISOString().slice(0, 10)
}

/** The bar index of a daily label past the last bar (the weekdays in between), the inverse of labelAt. */
export function indexPast(times: string[], t: string): number | null {
  const n = times.length
  if (!n || times[n - 1].length !== 10) return null
  let d = Date.parse(times[n - 1])
  const end = Date.parse(t.slice(0, 10))
  if (!Number.isFinite(d) || !Number.isFinite(end)) return null
  let k = 0
  while (d < end && k < 5000) {
    d += DAY
    const wd = new Date(d).getUTCDay()
    if (wd !== 0 && wd !== 6) k++
  }
  return n - 1 + k
}

// ---------------------------------------------------------------- named sets (UserPref draw:<symbol>)
export interface DrawSet { id: string; name: string; drawings: Drawing[] }
export interface DrawState { v: 2; active: string; mineOnly: boolean; sets: DrawSet[] }

/** The saved value, whatever its age: a plain list (before 7 Dec 2026) becomes one set called "Main". */
export function readDrawState(v: unknown): DrawState {
  const main = (drawings: Drawing[]): DrawState => ({ v: 2, active: 'main', mineOnly: false, sets: [{ id: 'main', name: 'Main', drawings }] })
  if (Array.isArray(v)) return main(v.filter(x => x && typeof x === 'object' && 'kind' in x) as Drawing[])
  if (v && typeof v === 'object' && Array.isArray((v as DrawState).sets) && (v as DrawState).sets.length) {
    const s = v as DrawState
    const sets = s.sets.filter(x => x && typeof x.id === 'string').map(x => ({ id: x.id, name: String(x.name || 'Set'), drawings: Array.isArray(x.drawings) ? x.drawings : [] }))
    if (sets.length) return { v: 2, active: sets.some(x => x.id === s.active) ? s.active : sets[0].id, mineOnly: !!s.mineOnly, sets: sets.slice(0, MAX_SETS) }
  }
  return main([])
}

// ---------------------------------------------------------------- alerts on a drawing (checked by the server: alerts.py kind "drawing")
export interface AlertCond { id: string; label: string }
/** What can be watched on each kind of drawing (none for notes, vertical lines and the ruler). */
export function alertConds(kind: DrawKind): AlertCond[] {
  switch (kind) {
    case 'hline': case 'hray': case 'trend': case 'ray': case 'xline': case 'arrow': case 'fib': case 'fibext':
      return [{ id: 'cross', label: 'Price crosses it (either way)' }, { id: 'cross_up', label: 'Price crosses up through it' },
        { id: 'cross_down', label: 'Price crosses down through it' }]
    case 'rect': case 'channel': case 'pitchfork':
      return [{ id: 'exit', label: 'Price leaves it (either side)' }, { id: 'break_up', label: 'Price breaks above it' },
        { id: 'break_down', label: 'Price breaks below it' }]
    case 'long': case 'short':
      return [{ id: 'either', label: 'Price reaches the target or the stop' }, { id: 'target', label: 'Price reaches the target' },
        { id: 'stop', label: 'Price reaches the stop' }]
    default: return []
  }
}

/** A short description of where a drawing is (for the list): its price, or its range of prices. */
export function keyPrice(d: Drawing): string {
  switch (d.kind) {
    case 'vline': return 'at a date'
    case 'long': case 'short': return `${d.p1.price} · stop ${d.p2?.price ?? '-'} · target ${d.p3?.price ?? '-'}`
    case 'hline': case 'hray': case 'text': return String(d.p1.price)
    default: return d.p2 ? `${d.p1.price} → ${d.p2.price}` : String(d.p1.price)
  }
}
