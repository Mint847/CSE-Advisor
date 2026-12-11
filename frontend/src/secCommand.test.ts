import { test } from 'node:test'
import assert from 'node:assert/strict'
import { parseSec, secCode, secHref, secPageCommand, type SecCatalog } from './secCommand.ts'

test('stored series codes link to their instrument page', () => {
  assert.equal(secHref('brent'), '/sec/BRENT')
  assert.equal(secHref('palm'), '/sec/CPO')
  assert.equal(secHref('wb_tea_col'), '/sec/TEA')
  assert.equal(secHref('usdinr'), null)                 // only a building block of INR/LKR
  assert.equal(secHref('tourists'), null)
})

const cat: SecCatalog = {
  codes: ['ASPI', 'SL20', 'USDLKR', 'BRENT', 'GOLD', 'TEA'],
  aliases: { ASI: 'ASPI', OIL: 'BRENT', USD: 'USDLKR', NOPE: 'MISSING' },
  yellow: { INDEX: 'Index', CURNCY: 'Curncy', COMDTY: 'Comdty' },
  classOf: { ASPI: 'Index', SL20: 'Index', USDLKR: 'Curncy', BRENT: 'Comdty', GOLD: 'Comdty', TEA: 'Comdty' },
}
const none = () => false

test('codes and aliases', () => {
  assert.equal(secCode('aspi', cat), 'ASPI')
  assert.equal(secCode('^USDLKR', cat), 'USDLKR')
  assert.equal(secCode('OIL', cat), 'BRENT')
  assert.equal(secCode('OIL', cat, false), null)
  assert.equal(secCode('NOPE', cat), null)            // an alias to a code that is not followed
  assert.equal(secCode('JKH', cat), null)
})

test('a code on its own, with a function, with a timeframe', () => {
  assert.equal(parseSec(['ASPI'], cat, none)?.path, '/sec/ASPI')
  assert.equal(parseSec(['USDLKR', 'GP'], cat, none)?.path, '/sec/USDLKR')
  assert.equal(parseSec(['BRENT', 'DES'], cat, none)?.path, '/sec/BRENT')
  assert.equal(parseSec(['GOLD', 'CN'], cat, none)?.path, '/sec/GOLD?tab=news')
  assert.equal(parseSec(['ASPI', '1W'], cat, none)?.path, '/sec/ASPI?tf=1W')
  assert.equal(parseSec(['ASPI', '15M', 'GP'], cat, none)?.path, '/sec/ASPI?tf=15m')
  assert.equal(parseSec(['ASPI', '1D'], cat, none)?.path, '/sec/ASPI')
})

test('a stock-only function is not an instrument command', () => {
  assert.equal(parseSec(['ASPI', 'SMC'], cat, none), null)
  assert.equal(parseSec(['ASPI', 'LIQ'], cat, none), null)
})

test('the yellow key: instrument wins, and the class must match', () => {
  const tea = (t: string) => t === 'TEA'                // suppose a tracked CSE ticker reads TEA
  assert.equal(parseSec(['TEA'], cat, tea), null)       // the stock wins
  assert.equal(parseSec(['TEA', 'COMDTY'], cat, tea)?.path, '/sec/TEA')
  assert.equal(parseSec(['TEA', 'COMDTY', 'CN'], cat, tea)?.path, '/sec/TEA?tab=news')
  assert.equal(parseSec(['USDLKR', 'CURNCY', 'GP'], cat, none)?.path, '/sec/USDLKR')
  assert.equal(parseSec(['USDLKR', 'INDEX'], cat, none), null)   // wrong class
  assert.equal(parseSec(['JKH', 'INDEX'], cat, none), null)
})

test('aliases only when asked (after the world list)', () => {
  assert.equal(parseSec(['OIL'], cat, none, false), null)
  assert.equal(parseSec(['OIL', 'GP'], cat, none, true)?.path, '/sec/BRENT')
  assert.equal(parseSec(['OIL', 'COMDTY'], cat, none, false)?.path, '/sec/BRENT')   // the yellow key makes it explicit
})

test('functions and timeframes on an open instrument page', () => {
  assert.equal(secPageCommand('ASPI', 'CN', ''), '/sec/ASPI?tab=news')
  assert.equal(secPageCommand('ASPI', 'DES', '?tab=news&tf=1W'), '/sec/ASPI?tf=1W')
  assert.equal(secPageCommand('ASPI', '1W', '?tab=news'), '/sec/ASPI?tab=news&tf=1W')
  assert.equal(secPageCommand('ASPI', '1D', '?tf=1W'), '/sec/ASPI')
  assert.equal(secPageCommand('ASPI', 'SMC', ''), null)
})
