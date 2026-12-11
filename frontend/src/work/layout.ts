// WORK (F7): the workspace's layout. Rows of panels; each panel shows one widget. A panel linked to group A or B follows
// that group's ticker (picking a stock in a linked watchlist / positions / dividends panel moves the whole group); an
// unlinked panel keeps its own. Saved per account (UserPref "workspace"). Pure functions, tested in layout.test.ts.

export type Widget = 'chart' | 'quote' | 'news' | 'watchlist' | 'positions' | 'timers' | 'rates' | 'dividends' | 'insiders' | 'peers' | 'ask'
export type Link = 'A' | 'B' | null
export interface Cell { id: string; w: Widget; link: Link; sym?: string }
export interface Row { id: string; cells: Cell[]; sizes: number[] }
export interface Layout { name: string; rows: Row[]; rowSizes: number[]; tickers: { A: string; B: string } }
export interface Saved { active: string; layouts: Record<string, Layout> }

/** label; follows a ticker?; can pick a ticker (sets its group's)? */
export const WIDGETS: Record<Widget, { label: string; ticker: boolean; picks: boolean }> = {
  chart: { label: 'Chart', ticker: true, picks: false },
  quote: { label: 'Quote & key stats', ticker: true, picks: false },
  news: { label: 'News & announcements', ticker: true, picks: false },
  insiders: { label: 'Director dealings', ticker: true, picks: false },
  peers: { label: 'Peers (RV)', ticker: true, picks: false },
  watchlist: { label: 'Watchlist', ticker: false, picks: true },
  positions: { label: 'Positions', ticker: false, picks: true },
  dividends: { label: 'Dividends coming up', ticker: false, picks: true },
  timers: { label: 'Market timers', ticker: false, picks: false },
  rates: { label: 'Sri Lanka rates', ticker: false, picks: false },
  ask: { label: 'Ask AI', ticker: false, picks: false },
}
export const WIDGET_IDS = Object.keys(WIDGETS) as Widget[]

let seq = 0
export const newId = (p: string) => `${p}${Date.now().toString(36)}${(seq++).toString(36)}`

export function even(n: number): number[] {
  if (n <= 0) return []
  const base = Math.floor((100 / n) * 100) / 100
  return Array.from({ length: n }, (_, i) => (i === n - 1 ? Math.round((100 - base * (n - 1)) * 100) / 100 : base))
}

const cell = (id: string, w: Widget, link: Link = 'A'): Cell => ({ id, w, link })
const row = (id: string, cells: Cell[], sizes?: number[]): Row => ({ id, cells, sizes: sizes ?? even(cells.length) })

export const PRESETS: Layout[] = [
  { name: 'Trading', tickers: { A: 'JKH.N0000', B: 'COMB.N0000' }, rowSizes: [62, 38], rows: [
    row('t1', [cell('t1a', 'watchlist'), cell('t1b', 'chart'), cell('t1c', 'quote')], [22, 50, 28]),
    row('t2', [cell('t2a', 'positions'), cell('t2b', 'news'), cell('t2c', 'timers', null)], [34, 36, 30]),
  ] },
  { name: 'Research', tickers: { A: 'JKH.N0000', B: 'COMB.N0000' }, rowSizes: [55, 45], rows: [
    row('r1', [cell('r1a', 'chart'), cell('r1b', 'peers')], [50, 50]),
    row('r2', [cell('r2a', 'insiders'), cell('r2b', 'news'), cell('r2c', 'ask', null)], [33, 33, 34]),
  ] },
  { name: 'Macro', tickers: { A: 'JKH.N0000', B: 'COMB.N0000' }, rowSizes: [50, 50], rows: [
    row('m1', [cell('m1a', 'timers', null), cell('m1b', 'rates', null)], [55, 45]),
    row('m2', [cell('m2a', 'dividends'), cell('m2b', 'chart')], [45, 55]),
  ] },
]

const clone = (l: Layout): Layout => JSON.parse(JSON.stringify(l))
const mapCells = (l: Layout, f: (c: Cell) => Cell): Layout => ({ ...l, rows: l.rows.map(r => ({ ...r, cells: r.cells.map(f) })) })

export function addCell(l: Layout, rowIdx: number, w: Widget, id = newId('c')): Layout {
  const rows = l.rows.map((r, i) => i !== rowIdx || r.cells.length >= 4 ? r : row(r.id, [...r.cells, cell(id, w)]))
  return { ...l, rows }
}

export function addRow(l: Layout, w: Widget = 'news', id = newId('r')): Layout {
  if (l.rows.length >= 4) return l
  return { ...l, rows: [...l.rows, row(id, [cell(id + 'a', w)])], rowSizes: even(l.rows.length + 1) }
}

/** Remove a panel; an emptied row goes too; the rest share its space evenly. Never removes the last panel. */
export function removeCell(l: Layout, cellId: string): Layout {
  if (l.rows.reduce((n, r) => n + r.cells.length, 0) <= 1) return l
  const rows = l.rows.map(r => r.cells.some(c => c.id === cellId) ? row(r.id, r.cells.filter(c => c.id !== cellId)) : r).filter(r => r.cells.length)
  return { ...l, rows, rowSizes: rows.length === l.rows.length ? l.rowSizes : even(rows.length) }
}

export function setWidget(l: Layout, cellId: string, w: Widget): Layout {
  return mapCells(l, c => c.id === cellId ? { ...c, w } : c)
}

export function setLink(l: Layout, cellId: string, link: Link): Layout {
  return mapCells(l, c => c.id === cellId ? { ...c, link, sym: link ? c.sym : (c.sym ?? l.tickers.A) } : c)
}

/** The ticker a panel shows: its group's, or its own when unlinked. */
export function symbolOf(l: Layout, c: Cell): string {
  return c.link ? l.tickers[c.link] : (c.sym ?? l.tickers.A)
}

/** A pick in a panel: moves its group's ticker, or (unlinked) its own. */
export function pick(l: Layout, from: Cell, symbol: string): Layout {
  if (from.link) return { ...l, tickers: { ...l.tickers, [from.link]: symbol } }
  return mapCells(l, c => c.id === from.id ? { ...c, sym: symbol } : c)
}

export function setTicker(l: Layout, link: 'A' | 'B', symbol: string): Layout {
  return { ...l, tickers: { ...l.tickers, [link]: normTicker(symbol) } }
}

/** 'jkh' -> 'JKH.N0000'; 'comb.x' -> 'COMB.X0000'; a full symbol is kept; '^aspi' (an index, currency or commodity) -> '^ASPI'. */
export function normTicker(s: string): string {
  const t = s.trim().toUpperCase()
  if (/^[A-Z0-9&]+\.[A-Z]\d{4}$/.test(t)) return t
  if (/^\^[A-Z0-9]+$/.test(t)) return t
  const m = t.match(/^([A-Z0-9&]+)(?:\.([A-Z]))?$/)
  return m ? `${m[1]}.${m[2] ?? 'N'}0000` : t
}

export function setRowSizes(l: Layout, sizes: number[]): Layout {
  return sizes.length === l.rows.length ? { ...l, rowSizes: sizes } : l
}

export function setCellSizes(l: Layout, rowId: string, sizes: number[]): Layout {
  return { ...l, rows: l.rows.map(r => r.id === rowId && sizes.length === r.cells.length ? { ...r, sizes } : r) }
}

const isWidget = (w: unknown): w is Widget => typeof w === 'string' && w in WIDGETS

/** Whatever was saved (or nothing) -> a valid workspace: unknown widgets dropped, sizes repaired, presets always there. */
export function normalize(raw: unknown): Saved {
  const out: Saved = { active: 'Trading', layouts: Object.fromEntries(PRESETS.map(p => [p.name, clone(p)])) }
  const r = raw as Partial<Saved> | null
  if (!r || typeof r !== 'object' || !r.layouts || typeof r.layouts !== 'object') return out
  for (const [name, lay] of Object.entries(r.layouts)) {
    const L = lay as Partial<Layout>
    if (!L || !Array.isArray(L.rows)) continue
    const rows = L.rows.slice(0, 4).map((rw, i) => {
      const cells = (Array.isArray(rw?.cells) ? rw.cells : []).filter(c => c && isWidget(c.w)).slice(0, 4)
        .map((c, j) => ({ id: String(c.id ?? `n${i}${j}`), w: c.w, link: c.link === 'A' || c.link === 'B' ? c.link : null, ...(c.sym ? { sym: String(c.sym) } : {}) }))
      const sizes = Array.isArray(rw?.sizes) && rw.sizes.length === cells.length && rw.sizes.every(x => typeof x === 'number' && x > 0) ? rw.sizes : even(cells.length)
      return { id: String(rw?.id ?? `n${i}`), cells, sizes }
    }).filter(rw => rw.cells.length)
    if (!rows.length) continue
    const rowSizes = Array.isArray(L.rowSizes) && L.rowSizes.length === rows.length ? L.rowSizes : even(rows.length)
    const t = L.tickers ?? { A: 'JKH.N0000', B: 'COMB.N0000' }
    out.layouts[name.slice(0, 40)] = { name: name.slice(0, 40), rows, rowSizes, tickers: { A: String(t.A || 'JKH.N0000'), B: String(t.B || 'COMB.N0000') } }
  }
  if (typeof r.active === 'string' && out.layouts[r.active]) out.active = r.active
  return out
}

/** Back to the preset of that name (or the first). */
export function preset(name: string): Layout {
  return clone(PRESETS.find(p => p.name === name) ?? PRESETS[0])
}
