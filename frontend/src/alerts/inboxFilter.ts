// Which notifications the inbox and the bell show (4 Dec 2026): Sri Lankan stocks, world (GLB) stocks or both, and
// optionally only what needs attention. Remembered in this browser; every inbox on the page (the bell's panel, the
// ALERTS page) follows the same choice. Pure apart from localStorage, so it can be tested with node.
import type { InboxMarket } from '../api'

export const MARKET_KEY = 'cse:inbox-market'
export const HIGH_KEY = 'cse:inbox-high'
export const FILTER_EVENT = 'cse:inbox-filter'
export const DEFAULT_MARKET: InboxMarket = 'lk'          // Sri Lanka first; world alerts are a tap away

export const MARKET_LABEL: Record<InboxMarket, string> = { lk: 'Sri Lanka', world: 'World', both: 'Both' }
export const MARKET_HINT: Record<InboxMarket, string> = {
  lk: 'CSE stocks, and Sri Lankan rates and news',
  world: 'World (GLB) stocks and IPOs',
  both: 'Everything',
}

export function parseMarket(v: string | null | undefined): InboxMarket {
  return v === 'world' || v === 'both' || v === 'lk' ? v : DEFAULT_MARKET
}

export function readFilter(store: Pick<Storage, 'getItem'> | null = safeStorage()): { market: InboxMarket; high: boolean } {
  try { return { market: parseMarket(store?.getItem(MARKET_KEY)), high: store?.getItem(HIGH_KEY) === '1' } }
  catch { return { market: DEFAULT_MARKET, high: false } }
}

export function writeFilter(next: { market?: InboxMarket; high?: boolean }, store: Pick<Storage, 'setItem'> | null = safeStorage()): void {
  try {
    if (next.market) store?.setItem(MARKET_KEY, next.market)
    if (next.high !== undefined) store?.setItem(HIGH_KEY, next.high ? '1' : '0')
  } catch { /* private window: the choice lasts for this page only */ }
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(FILTER_EVENT))
}

/** 'NASDAQ' from 'NASDAQ:NVDA', else null. */
export const exchangeOf = (symbol: string | null | undefined): string | null => symbol && symbol.includes(':') ? symbol.split(':')[0] : null

/** The empty-inbox sentence for this tab, market and filter. */
export function emptyText(tab: 'mine' | 'market' | 'breakouts' | 'all', market: InboxMarket, high: boolean): string {
  const where = market === 'lk' ? 'Sri Lankan ' : market === 'world' ? 'world ' : ''
  if (high) return `Nothing high priority ${market === 'both' ? '' : `for ${where.trim()} stocks `}here. Breakouts marked high priority, stops and targets hit, position reviews, verdict changes and your own price rules show here.`
  if (tab === 'breakouts') return market === 'world'
    ? 'No world breakouts yet. GLB stocks are checked every 5 minutes while their market is open.'
    : `No ${where}breakouts yet. During the session every watched stock is checked each minute: a heads-up near a level, a high-priority alert when it breaks with a volume spike, and the close's verdict.`
  if (tab === 'market') return 'No results for other companies yet. They arrive as statements are posted (checked every 5 minutes).'
  if (market === 'world') return 'No world alerts yet: big moves, major news and results for your GLB stocks, and IPOs, show here.'
  return 'Nothing yet. Alerts about your stocks (stops, signals, your price rules, results, announcements) appear here.'
}

function safeStorage(): Storage | null {
  try { return typeof localStorage === 'undefined' ? null : localStorage } catch { return null }
}
