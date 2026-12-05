import assert from 'node:assert/strict'
import { test } from 'node:test'
import { cellShade, mosWords, rangeBar, rs, sourceText, verdictTone } from './intrinsicView.ts'

test('margin of safety words and tone', () => {
  assert.deepEqual(mosWords(45), { text: 'price 45% below the value: a wide margin of safety', tone: 'bull' })
  assert.equal(mosWords(12).tone, 'bull')
  assert.equal(mosWords(3).tone, undefined)
  assert.equal(mosWords(-5).text, 'price close to the value (−5%)')
  assert.equal(mosWords(-40).tone, 'bear')
  assert.equal(mosWords(null).text, 'no value')
})

test('the range bar always contains the price and keeps the order', () => {
  const b = rangeBar(200, 80, 100, 130)
  assert.ok(b.price != null && b.price > b.bull && b.price < 100)
  assert.ok(b.bear < b.base && b.base < b.bull && b.bear > 0)
  const c = rangeBar(null, 80, 100, 130)
  assert.equal(c.price, null)
  const flat = rangeBar(100, 100, 100, 100)
  assert.ok(Number.isFinite(flat.base))
})

test('rupee amounts', () => {
  assert.equal(rs(1_234_567_890), 'Rs 1.23 bn')
  assert.equal(rs(-45_600_000), '−Rs 45.6 mn')
  assert.equal(rs(null), '–')
})

test('verdict tones and sources', () => {
  assert.equal(verdictTone('positive'), 'bull')
  assert.equal(verdictTone('negative'), 'bear')
  assert.equal(verdictTone('not meaningful'), undefined)
  assert.equal(sourceText('derived', 'verified'), 'statement (YTD less the last) · checked')
  assert.equal(cellShade(150, 100), 1)
  assert.equal(cellShade(75, 100), -0.5)
})
