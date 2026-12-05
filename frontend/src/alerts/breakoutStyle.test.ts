import assert from 'node:assert/strict'
import { test } from 'node:test'
import { brkLook, rvolText } from './breakoutStyle.ts'

test('breakout and breakdown have their own colours and words', () => {
  const up = brkLook('break', 'up', 'bull_flag', 'high')
  const dn = brkLook('break', 'down', 'support', 'high')
  assert.equal(up.word, 'BREAKOUT'); assert.equal(up.icon, '⚡▲'); assert.equal(up.color, 'var(--brk-up)'); assert.ok(up.loud)
  assert.equal(dn.word, 'BREAKDOWN'); assert.equal(dn.color, 'var(--brk-down)')
})

test('structure breaks say BoS / CHoCH', () => {
  assert.equal(brkLook('break', 'up', 'bos').word, 'BoS UP')
  assert.equal(brkLook('break', 'down', 'choch').word, 'CHoCH DOWN')
  assert.equal(brkLook('break_novol', 'up', 'bos', 'normal').word, 'BoS UP · no volume')
  assert.equal(brkLook('confirmed', 'up', 'choch').word, 'CONFIRMED CHoCH')
})

test('heads-up and fake-outs', () => {
  assert.equal(brkLook('setup', 'up').word, 'SETUP')
  assert.equal(brkLook('setup', 'up').color, 'var(--brk-setup)')
  assert.equal(brkLook('fakeout', 'up', null, 'high').word, 'FAKE-OUT')
  assert.equal(brkLook('weak', 'up', 'bos', 'high').word, 'WEAK CLOSE · not a BoS')
  assert.equal(brkLook('weak', 'down', 'bos', 'high').loud, false)
  assert.equal(brkLook('failed', 'down').color, 'var(--brk-fake)')
  assert.equal(rvolText(3.44), '3.4× vol'); assert.equal(rvolText(null), '')
})
