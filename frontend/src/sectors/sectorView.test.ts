import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { SectorSummary } from '../api'
import { chipText, pickSector, summaryLine } from './sectorView.ts'

const sec = (code: string, extra: Partial<SectorSummary> = {}): SectorSummary => ({
  code, name: code === 'BNK' ? 'Banks' : code, count: 18, index: { value: 1000, change_pct: 0.84, date: '2026-11-28' }, up: 12, down: 4, flat: 2,
  median_change: 0.45, turnover: 100, market_cap: null, median_pe: 5, median_iv_mos: 10, best: { symbol: 'COMB.N0000', change_pct: 2.1 },
  worst: { symbol: 'NTB.N0000', change_pct: -1.2 }, tracked: 3, ...extra,
})

test('chip text and tone', () => {
  assert.deepEqual(chipText(sec('BNK')), { code: 'BNK', name: 'Banks', count: '18', move: '+0.84%', tone: 'bull' })
  assert.equal(chipText(sec('DF', { index: { value: 1, change_pct: -0.21, date: null } })).tone, 'bear')
  assert.equal(chipText(sec('DF', { index: null })).move, '–')
})

test('which sector is shown', () => {
  const all = [sec('BNK', { turnover: 50 }), sec('CG', { turnover: 900 }), sec('OTH', { turnover: 5000 })]
  assert.equal(pickSector('bnk', null, all), 'BNK')                    // the address wins, any case
  assert.equal(pickSector(null, 'CG', all), 'CG')                      // then the remembered one
  assert.equal(pickSector('XYZ', null, all), 'CG')                     // unknown: the busiest real sector, never "unclassified"
  assert.equal(pickSector(null, null, []), null)
})

test('summary line', () => {
  assert.equal(summaryLine(sec('BNK')), 'Banks: 12 up, 4 down, 2 unchanged; median +0.45%; best COMB +2.10%, worst NTB -1.20%')
})
