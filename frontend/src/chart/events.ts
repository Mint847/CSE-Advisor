// The event layer on the chart: one small lettered pin per event in a strip just above the volume bars (company events
// on the lowest row, events routed through a sector link above them, market-wide ones on top), the shaded impact window
// of the selected event with its move against the ASPI, and future items to the right of the last bar (dashed line,
// hollow pin, a shaded window for a results-due range). Pins that would overlap merge into one with a count.
import type {
  IChartApiBase, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesPrimitive, Logical,
  PrimitiveHoveredItem, SeriesAttachedParameter, Time,
} from 'lightweight-charts'
import type { EventMark } from '../api'
import { CHART_FONT, TimeMapper, type Palette } from './overlay'

type Target = Parameters<IPrimitivePaneRenderer['draw']>[0]

export interface EventsState {
  marks: EventMark[]
  first: string | null                 // the first bar's label: events before it are not drawn
  selected: string | null
  hover: string | null                 // a group key
  window: number                       // impact window in sessions (5 or 20)
}
export interface PinGroup { key: string; x: number; y: number; r: number; marks: EventMark[] }

const ROW: Record<EventMark['scope'], number> = { company: 0, sector: 1, market: 2 }
export const STRIP_TOP = 0.70          // the price scale's bottom margin leaves 0.70-0.82 of the pane free for the pins

/** Tone (or the expected direction) -> 'bull' | 'bear' | 'muted'. */
export function toneOf(m: EventMark): 'bull' | 'bear' | 'muted' {
  const t = m.tone ?? (m.expected?.dir === 'up' ? 0.5 : m.expected?.dir === 'down' ? -0.5 : null)
  return t == null || Math.abs(t) < 0.15 ? 'muted' : t > 0 ? 'bull' : 'bear'
}

export class EventsOverlay implements ISeriesPrimitive<Time> {
  private chart: IChartApiBase<Time> | null = null
  private requestUpdate: (() => void) | null = null
  private views: IPrimitivePaneView[]
  groups: PinGroup[] = []
  state: EventsState = { marks: [], first: null, selected: null, hover: null, window: 5 }
  mapper: TimeMapper
  palette: Palette

  constructor(mapper: TimeMapper, palette: Palette) {
    this.mapper = mapper
    this.palette = palette
    const bottom: IPrimitivePaneRenderer = { draw: (t: Target) => this.drawBands(t) }
    const top: IPrimitivePaneRenderer = { draw: (t: Target) => this.drawPins(t) }
    this.views = [{ renderer: () => bottom, zOrder: () => 'bottom' }, { renderer: () => top, zOrder: () => 'top' }]
  }
  attached(p: SeriesAttachedParameter<Time>) { this.chart = p.chart; this.requestUpdate = p.requestUpdate }
  detached() { this.chart = null; this.requestUpdate = null }
  paneViews() { return this.views }
  set(partial: Partial<EventsState>, mapper?: TimeMapper, palette?: Palette) {
    this.state = { ...this.state, ...partial }
    if (mapper) this.mapper = mapper
    if (palette) this.palette = palette
    this.requestUpdate?.()
  }
  group(key: string | null): PinGroup | null { return key ? this.groups.find(g => g.key === key) ?? null : null }

  private x(time: string, offset = 0): number | null {
    const i = this.mapper.toLogical(time)
    if (i == null || !this.chart) return null
    return this.chart.timeScale().logicalToCoordinate((i + offset) as Logical)
  }
  private visible(m: EventMark) { return !this.state.first || m.future || m.time >= this.state.first }

  hitTest(x: number, y: number): PrimitiveHoveredItem | null {
    for (const g of this.groups) {
      if (Math.abs(x - g.x) <= g.r + 2 && Math.abs(y - g.y) <= g.r + 2) return { externalId: `ev:${g.key}`, zOrder: 'top', cursorStyle: 'pointer' }
    }
    return null
  }

  /** Behind the candles: future windows (results due) and the selected event's impact window. */
  private drawBands(target: Target) {
    const p = this.palette
    target.useMediaCoordinateSpace(({ context: c, mediaSize: { height: H } }) => {
      c.save()
      c.font = `10px ${CHART_FONT}`
      for (const m of this.state.marks) {
        if (!m.window || !m.future) continue
        const x1 = this.x(m.window.from, -0.5), x2 = this.x(m.window.to, 0.5)
        if (x1 == null || x2 == null || x2 <= x1) continue
        c.fillStyle = hexA(p.muted, 0.08)
        c.fillRect(x1, 0, x2 - x1, H)
        c.fillStyle = p.muted
        c.fillText(m.kind === 'results_due' ? 'results due' : m.title, x1 + 3, 12)
      }
      const sel = this.state.marks.find(m => m.id === this.state.selected)
      if (sel && !sel.future) {
        const t = sel.realized?.session ?? sel.time
        const x1 = this.x(t, -0.5), x2 = this.x(t, this.state.window - 0.5)
        if (x1 != null && x2 != null && x2 > x1) {
          c.fillStyle = hexA(p.accent, 0.10)
          c.fillRect(x1, 0, x2 - x1, H)
          c.strokeStyle = hexA(p.accent, 0.6)
          c.setLineDash([3, 3])
          c.beginPath(); c.moveTo(x1, 0); c.lineTo(x1, H); c.moveTo(x2, 0); c.lineTo(x2, H); c.stroke()
          c.setLineDash([])
          const xr = this.state.window === 20 ? sel.realized?.x20 : sel.realized?.x5
          const so = sel.realized?.so_far
          const txt = xr != null ? `${xr >= 0 ? '+' : ''}${xr.toFixed(1)}% vs ASPI in ${this.state.window} sessions`
            : so?.x != null ? `so far ${so.x >= 0 ? '+' : ''}${so.x.toFixed(1)}% vs ASPI (${so.sessions} session${so.sessions === 1 ? '' : 's'})` : 'not enough sessions yet'
          c.font = `bold 11px ${CHART_FONT}`
          const w = c.measureText(txt).width
          c.fillStyle = 'rgba(0,0,0,0.75)'
          c.fillRect(x1 + 2, 4, w + 8, 16)
          c.fillStyle = xr != null ? (xr >= 0 ? p.bull : p.bear) : p.accent
          c.fillText(txt, x1 + 6, 16)
        }
      }
      c.restore()
    })
  }

  /** In front: future dashed lines and the pins. */
  private drawPins(target: Target) {
    const p = this.palette
    const groups: PinGroup[] = []
    target.useMediaCoordinateSpace(({ context: c, mediaSize: { height: H, width: W } }) => {
      c.save()
      const base = H * 0.815
      // place, then merge pins that would overlap in the same row (the most important one shows, with a count)
      const placed: { m: EventMark; x: number; row: number; r: number }[] = []
      for (const m of this.state.marks) {
        if (!this.visible(m)) continue
        const x = this.x(m.time)
        if (x == null || x < -10 || x > W + 10) continue
        placed.push({ m, x, row: ROW[m.scope] ?? 2, r: 5 + Math.min(3, Math.max(0, m.importance - 2)) })
      }
      placed.sort((a, b) => a.row - b.row || a.x - b.x)
      for (const q of placed) {
        const last = groups[groups.length - 1]
        const y = base - q.row * 17
        if (last && last.y === y && q.x - last.x < last.r + q.r + 2) {
          last.marks.push(q.m)
          last.r = Math.max(last.r, q.r)
          continue
        }
        groups.push({ key: q.m.id, x: q.x, y, r: q.r, marks: [q.m] })
      }
      for (const g of groups) {
        g.marks.sort((a, b) => b.importance - a.importance)
        const m = g.marks[0]
        const sel = g.marks.some(z => z.id === this.state.selected), hov = g.key === this.state.hover
        if (m.future || sel || hov) {                               // a thin guide up through the price
          c.strokeStyle = hexA(m.future ? p.muted : p.accent, sel ? 0.8 : 0.45)
          c.setLineDash(m.future ? [4, 4] : [2, 3])
          c.beginPath(); c.moveTo(g.x, 0); c.lineTo(g.x, g.y - g.r); c.stroke()
          c.setLineDash([])
        }
        const tone = toneOf(m)
        const col = tone === 'bull' ? p.bull : tone === 'bear' ? p.bear : p.muted
        const hollow = m.future || m.stage === 'proposed'
        c.beginPath(); c.arc(g.x, g.y, g.r, 0, Math.PI * 2)
        c.fillStyle = hollow ? p.bg : hexA(col, 0.9)
        c.fill()
        c.lineWidth = sel || hov ? 2 : 1.25
        c.strokeStyle = sel ? p.accent : hollow ? col : hexA(p.bg, 0.9)
        if (m.scope !== 'company') c.setLineDash([2, 2])
        if (m.scope !== 'company' && !sel) c.strokeStyle = hollow ? col : p.text
        c.stroke()
        c.setLineDash([])
        c.font = `bold ${g.r >= 7 ? 10 : 9}px ${CHART_FONT}`
        c.textAlign = 'center'; c.textBaseline = 'middle'
        c.fillStyle = hollow ? col : '#000'
        c.fillText(m.future ? '?' : m.letter, g.x, g.y + 0.5)
        if (g.marks.length > 1) {                                   // count chip
          const t = String(g.marks.length)
          c.font = `bold 8px ${CHART_FONT}`
          const w = Math.max(9, c.measureText(t).width + 4)
          c.fillStyle = p.accent
          c.fillRect(g.x + g.r - 3, g.y - g.r - 5, w, 9)
          c.fillStyle = '#000'
          c.fillText(t, g.x + g.r - 3 + w / 2, g.y - g.r - 0.5)
        }
        c.textAlign = 'start'; c.textBaseline = 'alphabetic'
      }
      c.restore()
    })
    this.groups = groups
  }
}

function hexA(color: string, a: number): string {
  if (!color.startsWith('#')) return color
  const h = color.length === 4 ? color.slice(1).split('').map(x => x + x).join('') : color.slice(1, 7)
  const n = parseInt(h, 16)
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`
}
