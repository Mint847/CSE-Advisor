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
