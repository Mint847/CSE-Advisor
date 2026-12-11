// Display logic for the Intrinsic value and Cash flows cards (kept apart from the components so Node can test it).
import type { FlowVerdict } from '../api'

export type Tone = 'bull' | 'bear' | 'warn' | undefined

/** Margin of safety in words: how far the price sits below (or above) the base value. */
export function mosWords(mos: number | null | undefined): { text: string; tone: Tone } {
  if (mos == null || !Number.isFinite(mos)) return { text: 'no value', tone: undefined }
  const a = Math.abs(mos)
  if (mos >= 30) return { text: `price ${a.toFixed(0)}% below the value: a wide margin of safety`, tone: 'bull' }
  if (mos >= 10) return { text: `price ${a.toFixed(0)}% below the value`, tone: 'bull' }
  if (mos > -10) return { text: `price close to the value (${mos >= 0 ? '+' : '−'}${a.toFixed(0)}%)`, tone: undefined }
  if (mos > -30) return { text: `price ${a.toFixed(0)}% above the value`, tone: 'bear' }
  return { text: `price ${a.toFixed(0)}% above the value: little margin of safety`, tone: 'bear' }
}

/** Where things sit on the bear-to-bull bar, as percentages of its width (the bar stretches to include the price). */
export function rangeBar(price: number | null | undefined, bear: number, base: number, bull: number): { lo: number; hi: number; bear: number; base: number; bull: number; price: number | null } {
  const pts = [bear, base, bull, ...(price != null && Number.isFinite(price) ? [price] : [])]
  let lo = Math.min(...pts), hi = Math.max(...pts)
  const pad = (hi - lo) * 0.08 || Math.abs(hi) * 0.05 || 1
  lo -= pad; hi += pad
  const at = (v: number) => ((v - lo) / (hi - lo)) * 100
  return { lo, hi, bear: at(bear), base: at(base), bull: at(bull), price: price != null && Number.isFinite(price) ? at(price) : null }
}

/** The four price zones on the gauge, left to right. The fills were checked with the dataviz validator on #161616: the two
 *  middle tints differ in lightness as well as hue (colour-blind ΔE 6.1, normal 20.7), and every zone also carries its
 *  name, so red / green is never the only cue. Text on the bright outer zones is black, on the dark inner ones white. */
export type Zone = 'below' | 'lower half' | 'upper half' | 'above'
export const ZONES: { key: Zone; name: string; words: string; fill: string; ink: string }[] = [
  { key: 'below', name: 'below bear', words: 'cheap even in the bear case', fill: '#26d07c', ink: '#000000' },
  { key: 'lower half', name: 'bear – base', words: 'below the base value', fill: '#1c5d3d', ink: '#f0f0f0' },
  { key: 'upper half', name: 'base – bull', words: 'the market already expects more than the base case', fill: '#962f2b', ink: '#f0f0f0' },
  { key: 'above', name: 'above bull', words: 'the price needs more than even the bull case', fill: '#ff433d', ink: '#000000' },
]

/** Which zone the price sits in: the same rule as the backend's `verdict`. */
export function zoneOf(price: number | null | undefined, bear: number, base: number, bull: number): Zone | null {
  if (price == null || !Number.isFinite(price)) return null
  return price < bear ? 'below' : price < base ? 'lower half' : price <= bull ? 'upper half' : 'above'
}

/** Up to about `n` round axis values between lo and hi (steps of 1, 2 or 5 × 10^k). */
export function niceTicks(lo: number, hi: number, n = 5): number[] {
  if (!(hi > lo)) return [lo]
  const raw = (hi - lo) / n
  const p = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map(m => m * p).reduce((a, b) => Math.abs((hi - lo) / b - n) < Math.abs((hi - lo) / a - n) ? b : a)
  const out: number[] = []
  for (let t = Math.ceil(lo / step) * step; t <= hi + step * 1e-9; t += step) out.push(Number(t.toFixed(10)))
  return out
}

export interface RangeRow { bear: number | null; base: number | null; bull: number | null; scale: boolean }

/** The shared scale of the per-model range chart. Rows with `scale` (the blended models, the blend) and the price set it;
 *  a cross-check value far outside is clipped at the edge rather than squashing every other row. */
export function rangeScale(rows: RangeRow[], price: number | null | undefined) {
  const vals = (rs: RangeRow[]) => rs.flatMap(r => [r.bear, r.base, r.bull]).filter((x): x is number => x != null && Number.isFinite(x))
  let pts = vals(rows.filter(r => r.scale))
  if (!pts.length) pts = vals(rows)
  if (price != null && Number.isFinite(price)) pts.push(price)
  if (!pts.length) pts = [0, 1]
  let lo = Math.min(...pts), hi = Math.max(...pts)
  const pad = (hi - lo) * 0.08 || Math.abs(hi) * 0.05 || 1
  lo -= pad; hi += pad
  const at = (v: number) => Math.max(0, Math.min(100, ((v - lo) / (hi - lo)) * 100))
  const clip = (v: number | null): -1 | 0 | 1 => v == null ? 0 : v < lo ? -1 : v > hi ? 1 : 0
  return { lo, hi, at, clip, ticks: niceTicks(lo, hi, 5).filter(t => t >= lo && t <= hi) }
}

/** Where to pin a label at x% so it stays inside its box: centred, or pinned to an edge near the ends. */
export function labelPos(x: number, edge = 20): { left?: string; right?: string; transform?: string } {
  if (x < edge) return { left: '0' }
  if (x > 100 - edge) return { right: '0' }
  return { left: `${x}%`, transform: 'translateX(-50%)' }
}

export function verdictTone(v: FlowVerdict): Tone {
  if (v === 'positive') return 'bull'
  if (v === 'negative') return 'bear'
  if (v === 'watch') return 'warn'
  return undefined
}

export function verdictLabel(v: FlowVerdict): string {
  return v === 'normal for this industry' ? 'normal here' : v
}

/** A signed rupee amount, short: Rs 1.23 bn / −Rs 45.6 mn. */
export function rs(x: number | null | undefined): string {
  if (x == null || !Number.isFinite(x)) return '–'
  const a = Math.abs(x), sign = x < 0 ? '−' : ''
  if (a >= 1e9) return `${sign}Rs ${(a / 1e9).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} bn`
  if (a >= 1e6) return `${sign}Rs ${(a / 1e6).toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} mn`
  return `${sign}Rs ${a.toLocaleString('en-US', { maximumFractionDigits: 0 })}`
}

/** Sensitivity cell shade: how far a value is from the price, for the grid's background (−1 … 1). */
export function cellShade(v: number | null, price: number | null | undefined): number {
  if (v == null || price == null || !price) return 0
  return Math.max(-1, Math.min(1, (v / price - 1) / 0.5))
}

const STATUS: Record<string, string> = { verified: 'checked', unverified: 'not checked', mismatch: 'differs from TradingView' }
const SOURCE: Record<string, string> = { pdf: 'statement', derived: 'statement (YTD less the last)', tv: 'TradingView', manual: 'typed in' }
export function sourceText(source: string, status: string): string {
  return `${SOURCE[source] ?? source} · ${STATUS[status] ?? status}`
}
