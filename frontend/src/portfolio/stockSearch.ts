// Matching for the stock search box: a ticker (JKH, COMB.X), a full symbol (JKH.N0000) or part of a company name
// (keells, "dockyard"). Your own stocks come first, then the rest of the CSE. Tested in stockSearch.test.ts.

export interface StockName { symbol: string; name: string }
export interface Hit extends StockName { mine: boolean }

/** JKH.N0000 -> JKH, COMB.X0000 -> COMB.X (the same rule as api.ticker, kept here so this file has no imports). */
export const short = (symbol: string): string => {
  const [root, cls = ''] = symbol.split('.')
  return cls.startsWith('N') ? root : cls ? `${root}.${cls[0]}` : root
}

function score(s: StockName, q: string): number {
  const t = short(s.symbol).toUpperCase(), sym = s.symbol.toUpperCase(), name = s.name.toUpperCase()
  if (t === q || sym === q) return 0
  if (t.startsWith(q)) return 1
  if (name.startsWith(q)) return 2
  if (name.split(/[\s&.,()-]+/).some(w => w.startsWith(q))) return 3
  if (name.replace(/\s+/g, '').includes(q.replace(/\s+/g, ''))) return 4
  return -1
}

/** Up to `limit` matches: yours first, then the others; within each, the best match first, then by ticker. */
export function searchStocks(query: string, mine: StockName[], all: StockName[], limit = 30): Hit[] {
  const q = query.trim().toUpperCase()
  const own = new Set(mine.map(m => m.symbol))
  const pool: Hit[] = [...mine.map(m => ({ ...m, mine: true })), ...all.filter(a => !own.has(a.symbol)).map(a => ({ ...a, mine: false }))]
  if (!q) return pool.filter(h => h.mine).slice(0, limit)
  return pool.map(h => ({ h, s: score(h, q) })).filter(x => x.s >= 0)
    .sort((a, b) => Number(b.h.mine) - Number(a.h.mine) || a.s - b.s || short(a.h.symbol).localeCompare(short(b.h.symbol)))
    .slice(0, limit).map(x => x.h)
}
