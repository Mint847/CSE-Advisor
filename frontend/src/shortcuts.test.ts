import assert from 'node:assert/strict'
import { test } from 'node:test'
import { GO, SEQUENCE_MS, step } from './shortcuts.ts'

test('every letter is used once', () => {
  assert.equal(new Set(GO.map(g => g.letter)).size, GO.length)
  assert.equal(new Set(GO.map(g => g.to)).size, GO.length)
})

test('g then a letter goes to its page', () => {
  const a = step({ armedAt: null }, 'g', 1000, true)
  assert.equal(a.action.type, 'armed')
  const b = step(a.state, 'p', 1400, true)
  assert.deepEqual(b.action, { type: 'go', to: '/positions' })
  assert.equal(b.state.armedAt, null)
})

test('g g is the World page and a capital G works too', () => {
  const a = step({ armedAt: null }, 'G', 0, true)
  assert.equal(a.action.type, 'armed')
  assert.deepEqual(step(a.state, 'g', 10, true).action, { type: 'go', to: '/global' })
})

test('too slow, an unknown key or a modifier drops the sequence', () => {
  const armed = step({ armedAt: null }, 'g', 0, true).state
  assert.equal(step(armed, 'p', SEQUENCE_MS + 1, true).action.type, 'none')       // expired: a plain p is just a p
  assert.equal(step(armed, 'Enter', 100, true).action.type, 'cancel')
  assert.equal(step(armed, 'p', 100, false).action.type, 'cancel')
})

test('a letter on its own does nothing, and typing never starts one', () => {
  assert.equal(step({ armedAt: null }, 'p', 0, true).action.type, 'none')
  assert.equal(step({ armedAt: null }, 'g', 0, false).action.type, 'none')
})
