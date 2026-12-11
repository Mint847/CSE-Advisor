import assert from 'node:assert/strict'
import { test } from 'node:test'
import { clean, push, stepHistory } from './cmdHistory.ts'

test('a command is cleaned: upper case, single spaces, no <GO>', () => {
  assert.equal(clean('  jkh   des <go> '), 'JKH DES')
  assert.equal(clean('wl GO'), 'WL')
  assert.equal(clean('ask how is my portfolio doing?'), 'ASK how is my portfolio doing?')   // a question keeps its wording
})

test('newest first, a repeat moves to the front, the list is capped', () => {
  let h: string[] = []
  h = push(h, 'jkh gp'); h = push(h, 'wl'); h = push(h, 'JKH GP <GO>')
  assert.deepEqual(h, ['JKH GP', 'WL'])
  assert.deepEqual(push(h, '   '), h)                                        // nothing typed: unchanged
  let big: string[] = []
  for (let i = 0; i < 60; i++) big = push(big, `C${i}`, 50)
  assert.equal(big.length, 50)
  assert.equal(big[0], 'C59')
})

test('up recalls older commands and stops at the oldest; down comes back to an empty line', () => {
  const h = ['C', 'B', 'A']
  let r = stepHistory(h, -1, 1); assert.deepEqual(r, { idx: 0, text: 'C' })
  r = stepHistory(h, r.idx, 1); r = stepHistory(h, r.idx, 1); r = stepHistory(h, r.idx, 1)
  assert.deepEqual(r, { idx: 2, text: 'A' })
  r = stepHistory(h, r.idx, -1); assert.equal(r.text, 'B')
  r = stepHistory(h, 0, -1); assert.deepEqual(r, { idx: -1, text: '' })
  assert.deepEqual(stepHistory([], -1, 1), { idx: -1, text: '' })
})
