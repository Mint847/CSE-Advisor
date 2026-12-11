import assert from 'node:assert/strict'
import { test } from 'node:test'
import { addCell, addRow, even, normalize, normTicker, pick, preset, removeCell, setLink, setTicker, setWidget, symbolOf } from './layout.ts'

test('even sizes add up to 100', () => {
  assert.deepEqual(even(3), [33.33, 33.33, 33.34])
  assert.deepEqual(even(1), [100])
  assert.equal(even(4).reduce((a, b) => a + b, 0), 100)
})

test('tickers are normalised', () => {
  assert.equal(normTicker('jkh'), 'JKH.N0000')
  assert.equal(normTicker('comb.x'), 'COMB.X0000')
  assert.equal(normTicker('SAMP.N0000'), 'SAMP.N0000')
  assert.equal(normTicker('^usdlkr'), '^USDLKR')          // an index, currency or commodity (chart widget)
})

test('a linked panel follows its group; a pick moves the group', () => {
  let l = preset('Trading')
  const wl = l.rows[0].cells[0], chart = l.rows[0].cells[1]
  assert.equal(symbolOf(l, chart), 'JKH.N0000')
  l = pick(l, wl, 'DIAL.N0000')
  assert.equal(symbolOf(l, chart), 'DIAL.N0000')
  l = setLink(l, chart.id, null)                              // unlinked: keeps the ticker it had
  const chart2 = l.rows[0].cells[1]
  l = pick(l, wl, 'HNB.N0000')
  assert.equal(symbolOf(l, chart2), 'DIAL.N0000')
  l = setLink(l, chart.id, 'B')
  assert.equal(symbolOf(l, l.rows[0].cells[1]), 'COMB.N0000')
  assert.equal(setTicker(l, 'B', 'samp').tickers.B, 'SAMP.N0000')
})

test('adding and removing panels and rows keeps sizes valid', () => {
  let l = preset('Macro')
  l = addCell(l, 0, 'news', 'x1')
  assert.equal(l.rows[0].cells.length, 3)
  assert.deepEqual(l.rows[0].sizes, even(3))
  l = addRow(l, 'quote', 'r9')
  assert.equal(l.rows.length, 3)
  assert.deepEqual(l.rowSizes, even(3))
  l = removeCell(l, 'r9a')                                    // the row empties and goes
  assert.equal(l.rows.length, 2)
  assert.deepEqual(l.rowSizes, even(2))
  l = setWidget(l, 'x1', 'ask')
  assert.equal(l.rows[0].cells[2].w, 'ask')
  let one = { ...l, rows: [{ ...l.rows[0], cells: [l.rows[0].cells[0]], sizes: [100] }], rowSizes: [100] }
  one = removeCell(one, one.rows[0].cells[0].id)              // never removes the last panel
  assert.equal(one.rows[0].cells.length, 1)
})

test('a saved workspace is repaired, presets always present', () => {
  const s = normalize({ active: 'Mine', layouts: { Mine: { rows: [{ id: 'a', cells: [{ id: 'c', w: 'chart', link: 'A' }, { id: 'd', w: 'bogus' }], sizes: [10, 20, 70] }], rowSizes: [1, 2], tickers: { A: 'X.N0000' } } } })
  assert.equal(s.active, 'Mine')
  assert.deepEqual(Object.keys(s.layouts).sort(), ['Macro', 'Mine', 'Research', 'Trading'])
  const m = s.layouts.Mine
  assert.deepEqual(m.rows[0].cells.map(c => c.w), ['chart'])
  assert.deepEqual(m.rows[0].sizes, [100])
  assert.deepEqual(m.rowSizes, [100])
  assert.equal(m.tickers.B, 'COMB.N0000')
  assert.equal(normalize(null).active, 'Trading')
  assert.equal(normalize({ active: 'Gone', layouts: {} }).active, 'Trading')
})
