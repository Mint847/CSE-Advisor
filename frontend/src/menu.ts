// The terminal's menu, grouped the Bloomberg way: a few pinned functions (the F-keys you use most), then one drop-down
// per area. Every page appears exactly once (menu.test.ts checks it). The F-keys, the G-letters (shortcuts.ts) and the
// command codes (CommandLine.tsx) keep working whatever group a page sits in.

export interface MenuItem { code: string; label: string; to: string; key?: string; text?: string }
export interface MenuGroup { id: string; label: string; items: MenuItem[] }

/** Always visible on the bar. */
export const PINNED: MenuItem[] = [
  { code: 'WL', label: 'Watchlist', to: '/', key: 'F2' },
  { code: 'PORT', label: 'Positions', to: '/positions', key: 'F3' },
  { code: 'MKT', label: 'Market', to: '/market', key: 'F4' },
  { code: 'WORK', label: 'Workspace', to: '/work', key: 'F7' },
  { code: 'ALRT', label: 'Alerts', to: '/alerts', key: 'F9' },
]

export const GROUPS: MenuGroup[] = [
  { id: 'equity', label: 'Equity', items: [
    { code: 'SCR', label: 'Screener', to: '/screener', key: 'F5', text: 'candidate ranking and your own screens' },
    { code: 'HMAP', label: 'Heatmap', to: '/heatmap', text: 'the market by sector' },
    { code: 'RES', label: 'Results', to: '/results', text: 'quarterly statements as they are posted' },
    { code: 'DVD', label: 'Dividends', to: '/dividends', text: 'XD and payment dates, yields' },
    { code: 'INSD', label: 'Insiders', to: '/insiders', text: 'director dealings, ownership changes' },
    { code: 'FLOW', label: 'Flows', to: '/flows', text: 'crossings and foreign buying' },
    { code: 'GLB', label: 'World stocks', to: '/global', text: 'NVIDIA, SK Hynix, big tech…' },
  ] },
  { id: 'economy', label: 'Economy', items: [
    { code: 'ECO', label: 'Economy (ECO)', to: '/eco', text: 'Sri Lanka in one page: tiles, releases, IMF, bonds' },
    { code: 'RATE', label: 'Rates', to: '/rates', text: 'policy rate, T-bills, bonds, inflation' },
    { code: 'DRV', label: 'Drivers', to: '/drivers', text: 'tea, tourists, cars, remittances…' },
    { code: 'FX', label: 'FX & commodities', to: '/fx', text: 'the rupee, oil, palm oil, rubber…' },
  ] },
  { id: 'news', label: 'News & events', items: [
    { code: 'NEWS', label: 'News', to: '/news', text: 'headlines and announcements' },
    { code: 'BRIEF', label: 'Morning brief', to: '/brief', text: '08:30 on weekdays' },
    { code: 'CAL', label: 'Calendar', to: '/calendar', text: 'results, XD, rate decisions' },
  ] },
  { id: 'portfolio', label: 'Portfolio', items: [
    { code: 'JRN', label: 'Journal', to: '/journal', key: 'F6', text: 'calls scored by what happened' },
    { code: 'NOTE', label: 'Notes', to: '/notes', key: 'F10', text: 'notes on all your stocks' },
    { code: 'PARK', label: 'Park money', to: '/park', text: 'T-bills, FDs, dividend shares after tax' },
  ] },
  { id: 'tools', label: 'Tools', items: [
    { code: 'QLAB', label: 'Quant Lab', to: '/lab', text: 'test a rule on past prices' },
    { code: 'ASK', label: 'Ask AI', to: '/ask', text: 'questions in plain English' },
    { code: 'SET', label: 'Settings', to: '/settings', key: 'F8', text: 'jobs, alerts delivery, data' },
  ] },
]

export const ALL_ITEMS: MenuItem[] = [...PINNED, ...GROUPS.flatMap(g => g.items)]

/** F-key -> page (F1 is help, handled by the app). */
export const FKEY_TO: Record<string, string> = Object.fromEntries(ALL_ITEMS.filter(i => i.key).map(i => [i.key!, i.to]))

const pathOf = (to: string) => to.split('?')[0]

/** The menu item a location belongs to: the longest matching path (so /stock/... and /quote/... belong to nothing). */
export function itemOf(pathname: string): MenuItem | null {
  let best: MenuItem | null = null
  for (const it of ALL_ITEMS) {
    const p = pathOf(it.to)
    const hit = p === '/' ? pathname === '/' : pathname === p || pathname.startsWith(p + '/')
    if (hit && (!best || p.length > pathOf(best.to).length)) best = it
  }
  return best
}

/** The group whose button lights up for a location (null on a pinned page or a stock page). */
export function groupOf(pathname: string): MenuGroup | null {
  const it = itemOf(pathname)
  return it ? GROUPS.find(g => g.items.includes(it)) ?? null : null
}

/** The screener page's tab from its ?tab= value (the old EQS page is the "custom" tab). */
export type ScreenerTab = 'candidates' | 'custom'
export const screenerTab = (v: string | null): ScreenerTab => (v === 'custom' || v === 'eqs' ? 'custom' : 'candidates')
