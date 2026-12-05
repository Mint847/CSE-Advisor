// Display logic for the Sectors tab (kept apart from the page so Node can test it).
import type { SectorSummary } from '../api'

export const SECTOR_KEY = 'cse_home_sector'

/** "BNK" chip text and the sign colour of its index move. */
export function chipText(s: SectorSummary): { code: string; name: string; count: string; move: string; tone: 'bull' | 'bear' | 'muted' } {
  const ch = s.index?.change_pct
  return {
    code: s.code, name: s.name, count: String(s.count),
    move: ch == null ? '–' : `${ch > 0 ? '+' : ''}${ch.toFixed(2)}%`,
    tone: ch == null || ch === 0 ? 'muted' : ch > 0 ? 'bull' : 'bear',
  }
}

/** Which sector to show: the address, else the remembered one, else the biggest by turnover today. */
export function pickSector(fromUrl: string | null, remembered: string | null, sectors: SectorSummary[]): string | null {
  const codes = new Set(sectors.map(s => s.code))
  for (const c of [fromUrl, remembered]) if (c && codes.has(c.toUpperCase())) return c.toUpperCase()
  const top = [...sectors].filter(s => s.code !== 'OTH').sort((a, b) => b.turnover - a.turnover)[0]
  return top?.code ?? sectors[0]?.code ?? null
}

const pct = (x: number | null | undefined, dp = 2) => x == null ? null : `${x > 0 ? '+' : ''}${x.toFixed(dp)}%`
const t = (sym: string) => sym.split('.')[0]

/** One line about the sector today, e.g. "Banks: 12 up, 4 down, 2 unchanged; median +0.45%; best COMB +2.10%, worst NTB −1.20%". */
export function summaryLine(s: SectorSummary): string {
  const parts = [`${s.up} up, ${s.down} down, ${s.flat} unchanged`]
  if (s.median_change != null) parts.push(`median ${pct(s.median_change)}`)
  if (s.best && s.worst && s.best.symbol !== s.worst.symbol) parts.push(`best ${t(s.best.symbol)} ${pct(s.best.change_pct)}, worst ${t(s.worst.symbol)} ${pct(s.worst.change_pct)}`)
  return `${s.name}: ${parts.join('; ')}`
}
