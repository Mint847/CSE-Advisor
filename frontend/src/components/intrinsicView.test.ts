import assert from 'node:assert/strict'
import { test } from 'node:test'
import { cellShade, labelPos, mosWords, niceTicks, rangeBar, rangeScale, rs, sourceText, verdictTone, zoneOf, ZONES } from './intrinsicView.ts'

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

test('the price zone matches the backend rule at each boundary', () => {
  assert.equal(zoneOf(20, 29, 42, 62), 'below')
  assert.equal(zoneOf(29, 29, 42, 62), 'lower half')          // at bear: no longer below it
  assert.equal(zoneOf(42, 29, 42, 62), 'upper half')          // at base: the upper half starts
  assert.equal(zoneOf(62, 29, 42, 62), 'upper half')          // at bull: still inside
  assert.equal(zoneOf(62.01, 29, 42, 62), 'above')
  assert.equal(zoneOf(null, 29, 42, 62), null)
  assert.equal(zoneOf(10, 10, 10, 10), 'upper half')          // flat bear = base = bull
  assert.deepEqual(ZONES.map(z => z.key), ['below', 'lower half', 'upper half', 'above'])
})

test('round axis ticks', () => {
  assert.deepEqual(niceTicks(0, 100, 5), [0, 20, 40, 60, 80, 100])
  assert.deepEqual(niceTicks(13.2, 67.9, 5), [20, 30, 40, 50, 60])
  assert.deepEqual(niceTicks(5, 5), [5])
  const t = niceTicks(0.012, 0.087)
  assert.ok(t.length >= 3 && t.every((x, i) => i === 0 || x > t[i - 1]))
})

test('the range chart scale holds the blended rows and the price, and clips a far cross-check', () => {
  const rows = [
    { bear: 34.3, base: 54.2, bull: 84.7, scale: true },
    { bear: 16.0, base: 18.6, bull: 21.5, scale: true },
    { bear: 600, base: 612, bull: 630, scale: false },        // a NAV 10x the price
  ]
  const s = rangeScale(rows, 50)
  assert.ok(s.lo < 16 && s.hi > 84.7 && s.hi < 600)
  assert.equal(s.clip(612), 1)
  assert.equal(s.clip(50), 0)
  assert.equal(s.at(612), 100)
  assert.ok(s.at(50) > 0 && s.at(50) < 100)
  assert.ok(s.ticks.every(x => x >= s.lo && x <= s.hi))
  const far = rangeScale(rows, 200)                            // the price always fits
  assert.ok(far.hi > 200 && far.clip(200) === 0)
  const flat = rangeScale([{ bear: 10, base: 10, bull: 10, scale: true }], 10)
  assert.ok(flat.hi > flat.lo && flat.at(10) > 0 && flat.at(10) < 100)
  const none = rangeScale([{ bear: null, base: 5, bull: null, scale: false }], null)
  assert.ok(none.hi > none.lo)
})

test('labels pin to the edge near the ends', () => {
  assert.deepEqual(labelPos(3), { left: '0' })
  assert.deepEqual(labelPos(97), { right: '0' })
  assert.deepEqual(labelPos(50), { left: '50%', transform: 'translateX(-50%)' })
})
