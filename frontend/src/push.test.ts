import assert from 'node:assert/strict'
import { test } from 'node:test'
import { keyBytes } from './pushKey.ts'

test('the server key decodes to a 65-byte uncompressed point', () => {
  // an 87-character base64url key (no padding), as the server sends it
  const key = 'B' + 'A'.repeat(86)
  const b = keyBytes(key)
  assert.equal(b.length, 65)
  assert.equal(b[0], 0x04)
})

test('base64url characters are handled', () => {
  assert.deepEqual([...keyBytes('-_8')], [0xfb, 0xff])
})
