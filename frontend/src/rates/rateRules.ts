// Small pure rules behind the RATES outlook sections: where the bill-pricing marker sits on its gauge, how the
// rate-sensitive stocks table sorts, and the words for a rate beta. Tested in rateRules.test.ts.
import type { RateSensRow } from '../api'

/** The marker's position (0-100%) on a gauge from -span to +span basis points; clamped at the ends. */
export function gaugePos(excessBp: number | null | undefined, span = 100): number | null {
  if (excessBp == null || !Number.isFinite(excessBp)) return null
  return Math.min(100, Math.max(0, ((excessBp + span) / (2 * span)) * 100))
}

export type SensKey = 'default' | 'symbol' | 'beta' | 't' | 'de' | 'hike' | 'cut'

const val = (r: RateSensRow, k: SensKey): number | string | null => {
  switch (k) {
    case 'symbol': return r.symbol
    case 'beta': return r.beta
    case 't': return r.t == null ? null : Math.abs(r.t)
    case 'de': return r.debt_to_equity
    case 'hike': return r.after?.hike.median ?? null
    case 'cut': return r.after?.cut.median ?? null
    default: return null
  }
}

/** 'default': clear links first, most hurt by rising rates first (the server's order). Missing values always last. */
export function sortSens(rows: RateSensRow[], key: SensKey, asc: boolean): RateSensRow[] {
  if (key === 'default') {
    return [...rows].sort((a, b) => Number(b.clear) - Number(a.clear) || (a.beta ?? 9) - (b.beta ?? 9))
  }
  return [...rows].sort((a, b) => {
    const x = val(a, key), y = val(b, key)
    if (x == null && y == null) return 0
    if (x == null) return 1
    if (y == null) return -1
    const c = typeof x === 'string' ? x.localeCompare(String(y)) : x - (y as number)
    return asc ? c : -c
  })
}

/** "-1.6% ± 0.5" per 1 pp (the beta is a fraction per percentage point). */
export function betaText(r: Pick<RateSensRow, 'beta' | 'se'>): string {
  if (r.beta == null) return '–'
  const b = r.beta * 100
  return `${b >= 0 ? '+' : ''}${b.toFixed(1)}%${r.se != null ? ` ± ${(r.se * 100).toFixed(1)}` : ''}`
}

/** How many of `n` stocks would show a "clear" link (|t| ≥ 2, about 5% each) by chance alone. */
export const byChance = (n: number) => Math.round(n * 0.05)
