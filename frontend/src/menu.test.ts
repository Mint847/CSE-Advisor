import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ALL_ITEMS, FKEY_TO, GROUPS, PINNED, groupOf, itemOf, screenerTab } from './menu.ts'
import { GO } from './shortcuts.ts'

// every page with a route in App.tsx that belongs in the menu (stock, quote and account pages are reached otherwise)
const PAGES = ['/', '/positions', '/market', '/screener', '/journal', '/alerts', '/heatmap', '/global', '/news', '/calendar', '/lab',
  '/results', '/rates', '/eco', '/dividends', '/insiders', '/flows', '/work', '/brief', '/ask', '/drivers', '/fx', '/park', '/notes', '/settings']

test('every page is in the menu exactly once', () => {
  const paths = ALL_ITEMS.map(i => i.to.split('?')[0])
  assert.deepEqual([...paths].sort(), [...PAGES].sort())
  assert.equal(new Set(ALL_ITEMS.map(i => i.code)).size, ALL_ITEMS.length)
})

test('the F-keys keep their pages', () => {
  assert.deepEqual(FKEY_TO, { F2: '/', F3: '/positions', F4: '/market', F5: '/screener', F6: '/journal', F7: '/work', F8: '/settings', F9: '/alerts', F10: '/notes' })
})

test('every G-letter page is somewhere in the menu', () => {
  for (const g of GO) assert.ok(ALL_ITEMS.some(i => i.to.split('?')[0] === g.to.split('?')[0]), g.to)
})

test('the open page lights up its group; pinned pages and stock pages light none', () => {
  assert.equal(groupOf('/rates')?.id, 'economy')
  assert.equal(groupOf('/global/NASDAQ:NVDA')?.id, 'equity')        // a world stock belongs with GLB
  assert.equal(groupOf('/'), null)
  assert.equal(groupOf('/positions'), null)
  assert.equal(groupOf('/stock/JKH.N0000'), null)
  assert.equal(itemOf('/stock/JKH.N0000'), null)                    // "/" only matches the home page itself
  assert.equal(itemOf('/'), PINNED[0])
})

test('groups are not empty and pinned pages are not repeated in a group', () => {
  for (const g of GROUPS) assert.ok(g.items.length > 0, g.id)
  for (const p of PINNED) assert.ok(!GROUPS.some(g => g.items.some(i => i.to === p.to)), p.code)
})

test('the screener tab: EQS lands on the custom tab, anything else on candidates', () => {
  assert.equal(screenerTab('custom'), 'custom')
  assert.equal(screenerTab('eqs'), 'custom')
  assert.equal(screenerTab(null), 'candidates')
  assert.equal(screenerTab('rubbish'), 'candidates')
})
