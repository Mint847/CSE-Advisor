// Your own drawings on the chart: lines, rays, channels, pitchforks, Fibonacci, boxes, notes, the price/date ruler and
// long/short position boxes. They are kept per stock (UserPref `draw:<symbol>`, in named sets) with each point as a bar
// label + price, so the same drawing lands on the right bar in every timeframe (a daily point snaps to that day's first
// intraday bar and vice versa).
import type {
  IChartApiBase, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesApi, ISeriesPrimitive, Logical,
  PrimitiveHoveredItem, SeriesAttachedParameter, SeriesType, Time,
} from 'lightweight-charts'
import { CHART_FONT, TimeMapper, readPalette } from './overlay'

import {
  channelLines, fibPrices, positionStats, shapeOf, visibleIn, hitTest,
  type Drawing, type DrawPoint, type Hit, type Placed, type Px,
} from './drawGeom'
export * from './drawGeom'

type Target = Parameters<IPrimitivePaneRenderer['draw']>[0]
type Ctx = CanvasRenderingContext2D

const DASH: Record<string, number[]> = { solid: [], dash: [6, 4], dot: [2, 3] }
const pct = (v: number) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(2)}%`

function alpha(hex: string, a: number) {
  const h = hex.replace('#', '')
  if (h.length !== 6) return hex
  const n = parseInt(h, 16)
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`
}

/** A filled tag with dark text (price tags, the ruler and the position box labels). */
function tag(c: Ctx, text: string, x: number, y: number, bg: string, align: 'left' | 'right' | 'center' = 'left') {
  const w = c.measureText(text).width + 8
  const x0 = align === 'left' ? x : align === 'right' ? x - w : x - w / 2
  c.fillStyle = bg
  c.fillRect(x0, y - 8, w, 16)
  c.fillStyle = '#000'
  c.fillText(text, x0 + 4, y + 4)
}

// ---------------------------------------------------------------- the chart primitive
interface State {
  drawings: Drawing[]; draft: Drawing | null; selected: string | null; hover: string | null
  tf: string                                          // the chart's timeframe (a drawing can be daily-only or intraday-only)
  rangeText: ((d: Drawing) => string) | null          // the ruler's label (bars, days and volume need the chart's bars)
  alerted: Set<string>                                // drawings with an alert (a small bell beside them)
}

export class DrawingsOverlay implements ISeriesPrimitive<Time> {
  private chart: IChartApiBase<Time> | null = null
  private series: ISeriesApi<SeriesType, Time> | null = null
  private requestUpdate: (() => void) | null = null
  private views: IPrimitivePaneView[]
  private colors = { up: '#26a69a', down: '#ef5350' }
  placed: Placed[] = []
  state: State = { drawings: [], draft: null, selected: null, hover: null, tf: '1D', rangeText: null, alerted: new Set() }
  mapper: TimeMapper

  constructor(mapper: TimeMapper) {
    this.mapper = mapper
    const renderer: IPrimitivePaneRenderer = { draw: (t: Target) => this.draw(t) }
    this.views = [{ renderer: () => renderer, zOrder: () => 'top' }]
    try { const p = readPalette(); this.colors = { up: p.bull, down: p.bear } } catch { /* no document (tests) */ }
  }
  attached(p: SeriesAttachedParameter<Time>) { this.chart = p.chart; this.series = p.series; this.requestUpdate = p.requestUpdate }
  detached() { this.chart = null; this.series = null; this.requestUpdate = null }
  paneViews() { return this.views }
  set(partial: Partial<State>, mapper?: TimeMapper) {
    this.state = { ...this.state, ...partial }
    if (mapper) this.mapper = mapper
    this.requestUpdate?.()
  }
  /** Pixel position of a point (null when it can't be placed, e.g. no bars yet). */
  toPx(p: DrawPoint): Px | null {
    const i = this.mapper.toLogical(p.time)
    if (i == null || !this.chart || !this.series) return null
    const x = this.chart.timeScale().logicalToCoordinate(i as Logical)
    const y = this.series.priceToCoordinate(p.price)
    return x == null || y == null ? null : { x, y }
  }
  /** Bar index (logical) of a point's time: to scroll the chart to a drawing. */
  logicalOf(p: DrawPoint): number | null { return this.mapper.toLogical(p.time) }
  hit(x: number, y: number): Hit | null { return hitTest(this.placed, { x, y }) }
  hitTest(x: number, y: number): PrimitiveHoveredItem | null {
    const h = this.hit(x, y)
    if (!h) return null
    const d = this.state.drawings.find(z => z.id === h.id)
    return { externalId: `draw:${h.id}`, zOrder: 'top', cursorStyle: d?.locked ? 'pointer' : h.part === 'body' ? 'move' : 'grab' }
  }

  private draw(target: Target) {
    const { tf } = this.state
    const list = [...this.state.drawings.filter(d => visibleIn(d, tf)), ...(this.state.draft ? [this.state.draft] : [])]
    const placed: Placed[] = []
    target.useMediaCoordinateSpace(({ context: c, mediaSize }) => {
      const W = mediaSize.width, H = mediaSize.height
      const toY = (p: number) => this.series?.priceToCoordinate(p) ?? null
      c.save()
      c.font = `11px ${CHART_FONT}`
      for (const d of list) {
        const a = this.toPx(d.p1)
        if (!a) continue
        const b = d.p2 ? this.toPx(d.p2) : null
        const cc = d.p3 ? this.toPx(d.p3) : null
        const sel = d.id === this.state.selected, hov = d.id === this.state.hover
        const w = d.kind === 'text' ? c.measureText(d.text ?? '').width : 0
        const shape = shapeOf(d, a, b, cc, W, H, toY)
        placed.push({ d, a, b, c: cc, w, shape })
        const base = d.style?.width ?? 1
        c.strokeStyle = d.color
        c.fillStyle = d.color
        c.lineWidth = base + (sel || hov ? 0.75 : 0.25)
        c.setLineDash(d === this.state.draft ? [4, 3] : DASH[d.style?.dash ?? 'solid'])
        const stroke = (u: Px, v: Px) => { c.beginPath(); c.moveTo(u.x, u.y); c.lineTo(v.x, v.y); c.stroke() }

        switch (d.kind) {
          case 'hline': case 'hray': {
            for (const [u, v] of shape.segs) stroke(u, v)
            if (d.kind === 'hline' || d.style?.showPrice) { c.setLineDash([]); tag(c, String(d.p1.price), W - 2, a.y, d.color, 'right') }
            break
          }
          case 'vline': {
            for (const [u, v] of shape.segs) stroke(u, v)
            c.setLineDash([]); tag(c, d.p1.time.slice(0, 16), a.x, H - 10, d.color, 'center')
            break
          }
          case 'trend': case 'ray': case 'xline': case 'arrow': {
            for (const [u, v] of shape.segs) stroke(u, v)
            if (d.kind === 'arrow' && b) {                              // the head at the second point
              const ang = Math.atan2(b.y - a.y, b.x - a.x), L = 10 + base * 2
              c.setLineDash([])
              c.beginPath(); c.moveTo(b.x, b.y)
              c.lineTo(b.x - L * Math.cos(ang - 0.4), b.y - L * Math.sin(ang - 0.4))
              c.lineTo(b.x - L * Math.cos(ang + 0.4), b.y - L * Math.sin(ang + 0.4))
              c.closePath(); c.fill()
            }
            if (d.style?.showPrice && b) {
              c.setLineDash([])
              tag(c, String(d.p1.price), a.x + 6, a.y - 12, d.color)
              tag(c, String(d.p2!.price), b.x + 6, b.y - 12, d.color)
            }
            break
          }
          case 'rect': {
            if (!b) break
            const bx = shape.boxes[0]
            c.globalAlpha = 0.12; c.fillRect(bx.x1, bx.y1, bx.x2 - bx.x1, bx.y2 - bx.y1); c.globalAlpha = 1
            c.strokeRect(bx.x1, bx.y1, bx.x2 - bx.x1, bx.y2 - bx.y1)
            break
          }
          case 'text': {
            c.globalAlpha = 0.85
            c.fillStyle = '#000'
            c.fillRect(a.x - 3, a.y - 14, w + 6, 17)
            c.globalAlpha = 1
            c.fillStyle = d.color
            c.fillText(d.text ?? '', a.x, a.y)
            if (sel) c.strokeRect(a.x - 3, a.y - 14, w + 6, 17)
            break
          }
          case 'fib': case 'fibext': {
            if (!b) break
            const lv = fibPrices(d)
            const lines = shape.segs.slice(d.kind === 'fibext' ? 2 : 1)
            // light bands between levels, then the level lines with "61.8% (41.25)"
            const ys = lv.map(f => toY(f.price))
            for (let i = 1; i < lines.length; i++) {
              const [u0] = lines[i - 1], [u1, v1] = lines[i]
              c.globalAlpha = 0.05 + (i % 2) * 0.03
              c.fillRect(u1.x, Math.min(u0.y, u1.y), v1.x - u1.x, Math.abs(u1.y - u0.y))
            }
            c.globalAlpha = 1
            c.setLineDash([])
            for (const [u, v] of lines) stroke(u, v)
            let k = 0
            for (let i = 0; i < lv.length; i++) {
              if (ys[i] == null) continue
              const [u] = lines[k++] ?? []
              if (!u) continue
              c.fillStyle = d.color
              c.fillText(`${+(lv[i].level * 100).toFixed(1)}% (${lv[i].price})`, u.x + 2, (ys[i] as number) - 3)
            }
            c.setLineDash([4, 4]); c.globalAlpha = 0.6                  // the move itself
            for (const [u, v] of shape.segs.slice(0, d.kind === 'fibext' ? 2 : 1)) stroke(u, v)
            c.globalAlpha = 1
            break
          }
          case 'channel': {
            if (b && cc) {                                               // fill between the line and its parallel
              const ch = channelLines(a, b, cc)
              c.globalAlpha = 0.08
              c.beginPath(); c.moveTo(ch.main[0].x, ch.main[0].y); c.lineTo(ch.main[1].x, ch.main[1].y)
              c.lineTo(ch.par[1].x, ch.par[1].y); c.lineTo(ch.par[0].x, ch.par[0].y); c.closePath(); c.fill()
              c.globalAlpha = 1
            }
            shape.segs.forEach(([u, v], i) => {
              c.setLineDash(i === 2 ? [2, 3] : DASH[d.style?.dash ?? 'solid'])
              stroke(u, v)
            })
            break
          }
          case 'pitchfork': {
            shape.segs.forEach(([u, v], i) => {
              c.globalAlpha = i === 3 ? 0.5 : 1
              stroke(u, v)
            })
            c.globalAlpha = 1
            break
          }
          case 'range': {
            if (!b) break
            const bx = shape.boxes[0]
            const up = (d.p2?.price ?? 0) >= d.p1.price
            const col = up ? this.colors.up : this.colors.down
            c.fillStyle = alpha(col, 0.15); c.fillRect(bx.x1, bx.y1, bx.x2 - bx.x1, bx.y2 - bx.y1)
            c.strokeStyle = col; c.setLineDash([])
            const mx = (bx.x1 + bx.x2) / 2
            stroke({ x: mx, y: a.y }, { x: mx, y: b.y })
            stroke({ x: a.x, y: (bx.y1 + bx.y2) / 2 }, { x: b.x, y: (bx.y1 + bx.y2) / 2 })
            const txt = this.state.rangeText?.(d) ?? ''
            if (txt) tag(c, txt, mx, up ? bx.y1 - 12 : bx.y2 + 12, col, 'center')
            break
          }
          case 'long': case 'short': {
            const ps = positionStats(d)
            const [t, s] = [shape.boxes[0], shape.boxes[1]]
            c.setLineDash([])
            if (t) { c.fillStyle = alpha(this.colors.up, 0.18); c.fillRect(t.x1, t.y1, t.x2 - t.x1, t.y2 - t.y1) }
            if (s) { c.fillStyle = alpha(this.colors.down, 0.18); c.fillRect(s.x1, s.y1, s.x2 - s.x1, s.y2 - s.y1) }
            const right = t ? t.x2 : a.x + 60
            c.strokeStyle = d.color; stroke(a, { x: right, y: a.y })
            const mid = (a.x + right) / 2
            if (cc && t) tag(c, `Target ${ps.target} (${pct(ps.targetPct)})`, mid, d.kind === 'long' ? t.y1 - 10 : t.y2 + 10, this.colors.up, 'center')
            if (b && s) tag(c, `Stop ${ps.stop} (${pct(ps.stopPct)})`, mid, d.kind === 'long' ? s.y2 + 10 : s.y1 - 10, this.colors.down, 'center')
            const head = `${d.kind === 'long' ? 'Long' : 'Short'} ${ps.entry} · R:R ${ps.rr ?? '–'}${ps.valid ? '' : ' (check sides)'}`
            const room = right + 4 + c.measureText(head).width + 8 < W - 60          // else it goes left of the entry (keeps clear of the price axis labels)
            tag(c, head, room ? right + 4 : a.x - 4, a.y, d.color, room ? 'left' : 'right')
            break
          }
        }
        // a label written along the line, and a bell when it has an alert
        if (d.style?.label && shape.segs.length) {
          const [u, v] = shape.segs[d.kind === 'fib' || d.kind === 'fibext' ? 0 : 0]
          c.setLineDash([]); c.fillStyle = d.color
          c.fillText(d.style.label, (u.x + v.x) / 2 + 4, (u.y + v.y) / 2 - 6)
        }
        if (this.state.alerted.has(d.id)) { c.fillStyle = d.color; c.fillText('🔔', a.x + 4, a.y - 6) }
        if (sel) {                                   // handles to drag the points
          c.setLineDash([])
          for (const p of shape.handles) {
            c.fillStyle = '#000'; c.fillRect(p.x - 4, p.y - 4, 8, 8)
            c.strokeStyle = d.locked ? '#888888' : d.color; c.strokeRect(p.x - 4, p.y - 4, 8, 8)
          }
        }
      }
      c.restore()
    })
    this.placed = placed.filter(p => p.d !== this.state.draft)
  }
}
