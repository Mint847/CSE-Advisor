// Display logic for the fiscal-year sections of the Fundamentals page (kept apart from the components so Node can test it).
import type { FiscalGrid, FiscalMetric, FiscalProgress, FiscalRecords } from '../api'

export type Tone = 'bull' | 'bear' | 'warn' | undefined

export const METRIC_NAME: Record<FiscalMetric, string> = { net_income: 'Net profit', revenue: 'Revenue', eps: 'EPS' }

/** An amount the way the sentences put it: 7.80 bn, 912.4 mn; EPS keeps 2 decimals. */
export function money(v: number | null | undefined, metric: FiscalMetric): string {
  if (v == null || !Number.isFinite(v)) return '–'
  if (metric === 'eps') return v.toFixed(2)
  const a = Math.abs(v), s = v < 0 ? '−' : ''
  if (a >= 1e9) return `${s}${(a / 1e9).toFixed(2)} bn`
  if (a >= 1e6) return `${s}${(a / 1e6).toFixed(1)} mn`
  if (a >= 1e3) return `${s}${(a / 1e3).toFixed(1)} k`
  return `${s}${a.toFixed(0)}`
}

/** A change (a fraction) as a signed percentage: +14.3%, −8.5%. */
export function pct(g: number | null | undefined, dp = 1): string {
  if (g == null || !Number.isFinite(g)) return '–'
  const v = g * 100
  if (v >= 1000) return `${(1 + g).toFixed(1)}×`                         // over ten times last year: say so
  if (Math.abs(v) >= 1000) return `−${Math.abs(v).toFixed(0)}%`
  return `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(dp)}%`
}

/** How strongly a grid cell is tinted by its change on the same quarter a year before. The % is always printed in the
 *  cell as well, so the colour is never the only cue. Small changes (under 5%) stay neutral. */
export function cellTone(change: number | null | undefined): { tone: 'up' | 'down' | null; strength: 0 | 1 | 2 | 3 } {
  if (change == null || !Number.isFinite(change)) return { tone: null, strength: 0 }
  const a = Math.abs(change)
  const strength = a < 0.05 ? 0 : a < 0.2 ? 1 : a < 0.5 ? 2 : 3
  return { tone: strength === 0 ? null : change > 0 ? 'up' : 'down', strength }
}

const MIX = [0, 14, 24, 36]
/** The cell's background (a tint of the bull or bear colour over the panel). */
export function cellBg(change: number | null | undefined): string | undefined {
  const { tone, strength } = cellTone(change)
  if (!tone) return undefined
  return `color-mix(in srgb, var(${tone === 'up' ? '--bull' : '--bear'}) ${MIX[strength]}%, transparent)`
}

/** The status line above the stat tiles. */
export function statusWords(p: FiscalProgress | null | undefined): { text: string; tone: Tone } {
  if (!p || !p.status) return { text: p ? `${p.fy} so far` : 'No year to compare', tone: undefined }
  if (p.status === 'beaten') return { text: `Already above all of ${p.last_fy}`, tone: 'bull' }
  if (p.status === 'ahead') return { text: `Ahead of ${p.last_fy}'s pace`, tone: 'bull' }
  if (p.status === 'behind') return { text: `Behind ${p.last_fy}'s pace`, tone: 'bear' }
  return { text: `${p.fy} complete`, tone: (p.change ?? 0) >= 0 ? 'bull' : 'bear' }
}

export interface Segment { q: number; label: string; value: number; left: number; width: number }
export interface CompareBars { cur: Segment[]; last: Segment[]; mark: number | null; scale: number; lastTotal: number | null }

/** The year so far against last year, as two stacked bars on one scale: this year's quarters, last year's four quarters,
 *  and a mark at last year's total (the audited annual figure when there is one, so the mark can sit past the end of the
 *  stacked quarters). Only drawn when every quarter is positive (a loss can't be stacked). */
export function compareBars(g: FiscalGrid, p: FiscalProgress | null | undefined): CompareBars | null {
  if (!p || !p.last_fy || g.years.length < 2) return null
  const cur = g.years[0], prev = g.years[1]
  if (prev.fy !== p.last_fy) return null
  const curCells = cur.quarters.map((c, i) => c ? { q: i + 1, value: c.value } : null).filter(Boolean) as { q: number; value: number }[]
  const lastCells = prev.quarters.map((c, i) => c ? { q: i + 1, value: c.value } : null).filter(Boolean) as { q: number; value: number }[]
  if (!curCells.length || !lastCells.length || [...curCells, ...lastCells].some(c => !(c.value > 0))) return null
  const curSum = curCells.reduce((a, c) => a + c.value, 0), lastSum = lastCells.reduce((a, c) => a + c.value, 0)
  const scale = Math.max(curSum, lastSum, prev.total ?? 0)
  const lay = (cells: { q: number; value: number }[]) => {
    let at = 0
    return cells.map(c => { const s = { q: c.q, label: `Q${c.q}`, value: c.value, left: (at / scale) * 100, width: (c.value / scale) * 100 }; at += c.value; return s })
  }
  return { cur: lay(curCells), last: lay(lastCells), mark: prev.total != null && prev.total > 0 ? (prev.total / scale) * 100 : null, scale, lastTotal: prev.total }
}

/** The small line under a full-year total taken from the annual report when the quarters add up to something 1% or more
 *  different, e.g. "qtrs 16.75 bn (−1.8%)"; null when the total is the quarters' own sum or they agree. */
export function quartersNote(y: { total_source: string | null; q_sum: number | null; annual_gap: number | null }, metric: FiscalMetric): string | null {
  if (y.total_source !== 'annual' || y.q_sum == null || y.annual_gap == null || Math.abs(y.annual_gap) < 0.01) return null
  return `qtrs ${money(y.q_sum, metric)} (${pct(y.annual_gap)})`
}

/** The record in the grid's shown years: the cell to outline (its period), or null with fewer than 5 quarters. */
export function recordPeriod(g: FiscalGrid): string | null {
  const cells = g.years.flatMap(y => y.quarters).filter(Boolean) as { period: string; value: number }[]
  if (cells.length < 5) return null
  return cells.reduce((b, c) => (c.value > b.value ? c : b)).period
}

/** The streak in words. */
export function streakText(r: FiscalRecords): { text: string; tone: Tone } {
  if (r.streak_up > 0) return { text: `${r.streak_up} quarter${r.streak_up > 1 ? 's' : ''} in a row up on the year before`, tone: r.streak_up >= 3 ? 'bull' : undefined }
  if (r.streak_down > 0) return { text: `${r.streak_down} quarter${r.streak_down > 1 ? 's' : ''} in a row down on the year before`, tone: r.streak_down >= 3 ? 'bear' : undefined }
  return { text: 'Latest quarter flat on the year before', tone: undefined }
}

/** "11th of 30": the latest quarter's rank in the company's history. */
export function ordinal(n: number): string {
  const t = n % 100
  if (t >= 11 && t <= 13) return `${n}th`
  return `${n}${({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10] ?? 'th'}`
}
