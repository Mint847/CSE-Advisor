// How an economic figure reads, by its unit (kept apart from the components so it can be tested in Node).

/** '+4.2%' for a y/y change, '9.25%' for a rate, '55.1 US$ bn', '-986 US$ mn', '101.0' for an index, '-2.3% of GDP'. */
export function fmtEcon(v: number | null | undefined, unit: string): string {
  if (v == null || !Number.isFinite(v)) return '–'
  if (unit.startsWith('USD')) return `${v.toLocaleString('en-US', { maximumFractionDigits: Math.abs(v) >= 100 ? 0 : 1 })} ${unit.replace('USD ', 'US$ ')}`
  if (unit === 'index') return v.toFixed(1)
  if (unit.includes('y/y')) return `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`
  if (unit === '% of GDP') return `${v.toFixed(1)}% of GDP`
  return `${v.toFixed(2)}%`
}
