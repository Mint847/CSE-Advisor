import assert from 'node:assert/strict'
import { test } from 'node:test'
import { entryPrice, parseHoldings, unknownDateNote } from './holdings.ts'

test('reads spaces, commas and tabs', () => {
  const { rows, errors } = parseHoldings('JKH 500 185.5\nCOMB.N0000, 1200, 98.25\nSAMP\t1,000\t60.10\t2024-05-02\n')
  assert.equal(errors.length, 0)
  assert.deepEqual(rows.map(r => [r.symbol, r.quantity, r.avgCost, r.date]), [['JKH', 500, 185.5, null], ['COMB.N0000', 1200, 98.25, null], ['SAMP', 1000, 60.1, '2024-05-02']])
})

test('skips blank lines and comments, reports the bad ones by line', () => {
  const { rows, errors } = parseHoldings('# my broker\n\nJKH 5.5 100\nHAYC 100\nDIAL 100 -3\nSIRA 10 20 yesterday')
  assert.equal(rows.length, 0)
  assert.deepEqual(errors.map(e => e.line), [3, 4, 5, 6])
})

test('a fee-inclusive average cost is turned back into the share price', () => {
  assert.equal(entryPrice(100, 1.12, false), 100)
  assert.equal(entryPrice(101.12, 1.12, true), 100)
  assert.equal(entryPrice(185.5, 0, true), 185.5)
})

test('the unknown-date note names the date', () => {
  assert.match(unknownDateNote('2026-11-25'), /2026-11-25/)
})
