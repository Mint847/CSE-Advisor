import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { RateSensRow } from '../api'
import { betaText, byChance, gaugePos, sortSens } from './rateRules.ts'

const row = (symbol: string, beta: number | null, clear: boolean, x: Partial<RateSensRow> = {}): RateSensRow => ({
  symbol, why: 'bank', name: null, sector: null, industry: null, debt_to_equity: null, beta, se: 0.005, t: beta == null ? null : beta / 0.005,
  n: 100, r2: null, clear, words: '', after: null, ...x,
})

test('the gauge marker sits on a -100..+100 bp scale and clamps', () => {
  assert.equal(gaugePos(0), 50)
  assert.equal(gaugePos(40), 70)
  assert.equal(gaugePos(-250), 0)
  assert.equal(gaugePos(250), 100)
  assert.equal(gaugePos(null), null)
})

test('default order: clear links first, most hurt first; missing values sort last', () => {
  const rows = [row('A', -0.005, false), row('B', -0.016, true), row('C', null, false), row('D', -0.01, true)]
  assert.deepEqual(sortSens(rows, 'default', true).map(r => r.symbol), ['B', 'D', 'A', 'C'])
  assert.deepEqual(sortSens(rows, 'beta', true).map(r => r.symbol), ['B', 'D', 'A', 'C'])
  assert.deepEqual(sortSens(rows, 'beta', false).map(r => r.symbol), ['A', 'D', 'B', 'C'])
  assert.deepEqual(sortSens(rows, 'symbol', true).map(r => r.symbol), ['A', 'B', 'C', 'D'])
})

test('beta text and the chance count', () => {
  assert.equal(betaText({ beta: -0.0159, se: 0.005 }), '-1.6% ± 0.5')
  assert.equal(betaText({ beta: 0.002, se: null }), '+0.2%')
  assert.equal(betaText({ beta: null, se: null }), '–')
  assert.equal(byChance(60), 3)
})
