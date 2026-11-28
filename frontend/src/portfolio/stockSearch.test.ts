import assert from 'node:assert/strict'
import { test } from 'node:test'
import { searchStocks, short } from './stockSearch.ts'

const mine = [{ symbol: 'JKH.N0000', name: 'JOHN KEELLS HOLDINGS PLC' }, { symbol: 'DOCK.N0000', name: 'COLOMBO DOCKYARD PLC' }]
const all = [...mine, { symbol: 'COMB.N0000', name: 'COMMERCIAL BANK OF CEYLON PLC' }, { symbol: 'COMB.X0000', name: 'COMMERCIAL BANK OF CEYLON PLC' },
  { symbol: 'KHL.N0000', name: 'JOHN KEELLS HOTELS PLC' }, { symbol: 'CTC.N0000', name: 'CEYLON TOBACCO COMPANY PLC' }]

test('short tickers', () => {
  assert.equal(short('JKH.N0000'), 'JKH')
  assert.equal(short('COMB.X0000'), 'COMB.X')
})

test('empty query lists your stocks only', () => {
  assert.deepEqual(searchStocks('', mine, all).map(h => h.symbol), ['JKH.N0000', 'DOCK.N0000'])
})

test('a ticker, a name word, or part of a name', () => {
  assert.equal(searchStocks('comb', mine, all)[0].symbol, 'COMB.N0000')
  assert.deepEqual(searchStocks('comb.x', mine, all).map(h => h.symbol), ['COMB.X0000'])
  assert.deepEqual(searchStocks('keells', mine, all).map(h => h.symbol), ['JKH.N0000', 'KHL.N0000'])      // yours first
  assert.deepEqual(searchStocks('dockyard', mine, all).map(h => h.symbol), ['DOCK.N0000'])
  assert.equal(searchStocks('tobac', mine, all)[0].symbol, 'CTC.N0000')
  assert.equal(searchStocks('zzz', mine, all).length, 0)
})

test('marks which are yours', () => {
  const r = searchStocks('ceylon', mine, all)
  assert.ok(r.every(h => !h.mine) && r.length === 3)
})
