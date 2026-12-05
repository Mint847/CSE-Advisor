import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mergeOrder, moveTo, swap } from './sectionOrder.ts'

const D = ['earnings', 'insiders', 'market', 'intrinsic', 'cashflow', 'score', 'ratios']

test('no saved order: the default order', () => {
  assert.deepEqual(mergeOrder(undefined, D), D)
})

test('a saved order is kept; unknown and repeated ids are dropped', () => {
  assert.deepEqual(mergeOrder(['ratios', 'gone', 'earnings', 'ratios', 'insiders', 'market', 'intrinsic', 'cashflow', 'score'], D),
    ['ratios', 'earnings', 'insiders', 'market', 'intrinsic', 'cashflow', 'score'])
})

test('a section added to the page later goes after the one it follows by default', () => {
  // saved before 'intrinsic' existed, with cash flows moved to the top
  assert.deepEqual(mergeOrder(['cashflow', 'earnings', 'insiders', 'market', 'score', 'ratios'], D),
    ['cashflow', 'earnings', 'insiders', 'market', 'intrinsic', 'score', 'ratios'])
  assert.deepEqual(mergeOrder(['market'], ['earnings', 'market']), ['earnings', 'market'])     // first by default: at the top
})

test('dragging down drops after the target, dragging up before it', () => {
  assert.deepEqual(moveTo(['a', 'b', 'c', 'd'], 'a', 'c'), ['b', 'c', 'a', 'd'])
  assert.deepEqual(moveTo(['a', 'b', 'c', 'd'], 'd', 'b'), ['a', 'd', 'b', 'c'])
  assert.deepEqual(moveTo(['a', 'b'], 'a', 'a'), ['a', 'b'])
  assert.deepEqual(moveTo(['a', 'b'], 'x', 'a'), ['a', 'b'])
})

test('up / down swaps with the neighbour shown, leaving hidden sections in place', () => {
  // 'ratios' hidden on this stock sits between 'score' and 'figures'
  assert.deepEqual(swap(['score', 'ratios', 'figures'], 'figures', 'score'), ['figures', 'ratios', 'score'])
})
