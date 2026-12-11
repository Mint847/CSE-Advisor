import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fmtEcon } from './format.ts'

test('each unit reads its own way', () => {
  assert.equal(fmtEcon(4.2, '% y/y'), '+4.2%')
  assert.equal(fmtEcon(-4.88, '% y/y'), '-4.9%')
  assert.equal(fmtEcon(9.25, '%'), '9.25%')
  assert.equal(fmtEcon(55.124, 'USD bn'), '55.1 US$ bn')
  assert.equal(fmtEcon(-985.7, 'USD mn'), '-986 US$ mn')
  assert.equal(fmtEcon(101, 'index'), '101.0')
  assert.equal(fmtEcon(-2.3, '% of GDP'), '-2.3% of GDP')
  assert.equal(fmtEcon(null, '%'), '–')
  assert.equal(fmtEcon(Number.NaN, '%'), '–')
})
