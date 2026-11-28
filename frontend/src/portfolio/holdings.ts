// Bringing in a portfolio you already hold: the broker only gives you the AVERAGE COST per share, not each buy.
// The app records one position per stock, so the average cost is the entry price. Two small rules live here:
// reading pasted lines ("JKH 500 185.50"), and turning an average cost that already includes the buying fee back
// into a plain share price (the app adds the fee itself). Tested in holdings.test.ts.

export interface Holding { symbol: string; quantity: number; avgCost: number; date: string | null; line: number }
export interface HoldingError { line: number; text: string; why: string }

const num = (s: string): number => Number(s.replace(/,/g, ''))
const ISO = /^\d{4}-\d{2}-\d{2}$/

/** One holding per line: SYMBOL  QUANTITY  AVERAGE-COST  [BUY-DATE yyyy-mm-dd]. Separated by spaces, commas, semicolons
 *  or tabs (a paste from a spreadsheet keeps its thousands commas). Blank lines and lines starting with # are skipped. */
export function parseHoldings(text: string): { rows: Holding[]; errors: HoldingError[] } {
  const rows: Holding[] = [], errors: HoldingError[] = []
  text.split(/\r?\n/).forEach((raw, i) => {
    const t = raw.trim()
    if (!t || t.startsWith('#')) return
    const parts = (t.includes('\t') ? t.split('\t') : t.split(/[\s,;]+/)).map(x => x.trim()).filter(Boolean)
    const bad = (why: string) => errors.push({ line: i + 1, text: t, why })
    if (parts.length < 3) return bad('needs a stock, a quantity and an average cost')
    const quantity = num(parts[1]), avgCost = num(parts[2]), date = parts[3] ?? null
    if (!/^[A-Za-z][A-Za-z0-9.\-]*$/.test(parts[0])) return bad('the first item should be the stock, e.g. JKH')
    if (!Number.isInteger(quantity) || quantity < 1) return bad('the quantity must be a whole number of shares')
    if (!Number.isFinite(avgCost) || avgCost <= 0) return bad('the average cost must be above 0')
    if (date != null && !ISO.test(date)) return bad('the buy date, if given, must look like 2025-03-14')
    rows.push({ symbol: parts[0].toUpperCase(), quantity, avgCost, date, line: i + 1 })
  })
  return { rows, errors }
}

/** The price to store. The app adds the buying fee on top of the entry price, so an average cost that already holds
 *  the fee is divided by (1 + fee) first; otherwise it is stored as typed. */
export function entryPrice(avgCost: number, feePctPerSide: number, includesFees: boolean): number {
  const v = includesFees ? avgCost / (1 + feePctPerSide / 100) : avgCost
  return Math.round(v * 10000) / 10000
}

/** The note kept on a position whose buy date isn't known, so the page can say what its dates mean. */
export function unknownDateNote(today: string): string {
  return `Existing holding entered at its average cost; buy date unknown, so dividends and performance count from ${today}.`
}
