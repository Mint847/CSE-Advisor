import { test } from 'node:test'
import assert from 'node:assert/strict'
import { DEFAULT_MARKET, HIGH_KEY, MARKET_KEY, emptyText, exchangeOf, parseMarket, readFilter, writeFilter } from './inboxFilter.ts'

const store = () => { const m = new Map<string, string>(); return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v) }, m } }

test('Sri Lanka first; anything unknown falls back to it', () => {
  assert.equal(DEFAULT_MARKET, 'lk')
  assert.equal(parseMarket(null), 'lk')
  assert.equal(parseMarket('mars'), 'lk')
  assert.equal(parseMarket('world'), 'world')
})

test('the choice is remembered', () => {
  const s = store()
  assert.deepEqual(readFilter(s), { market: 'lk', high: false })
  writeFilter({ market: 'both', high: true }, s)
  assert.equal(s.m.get(MARKET_KEY), 'both')
  assert.equal(s.m.get(HIGH_KEY), '1')
  assert.deepEqual(readFilter(s), { market: 'both', high: true })
})

test('a blocked storage never breaks the inbox', () => {
  const bad = { getItem: () => { throw new Error('blocked') } }
  assert.deepEqual(readFilter(bad), { market: 'lk', high: false })
})

test('the exchange of a world symbol', () => {
  assert.equal(exchangeOf('NASDAQ:NVDA'), 'NASDAQ')
  assert.equal(exchangeOf('JKH.N0000'), null)
  assert.equal(exchangeOf(null), null)
})

test('empty-inbox sentences say which market and filter', () => {
  assert.match(emptyText('breakouts', 'lk', false), /No Sri Lankan breakouts yet/)
  assert.match(emptyText('breakouts', 'world', false), /No world breakouts yet/)
  assert.match(emptyText('all', 'lk', true), /Nothing high priority for Sri Lankan stocks/)
})
