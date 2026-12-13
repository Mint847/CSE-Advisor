import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { FiscalGrid, FiscalProgress, FiscalRecords } from '../api'
import { cellBg, cellTone, compareBars, money, ordinal, pct, quartersNote, recordPeriod, statusWords, streakText } from './fiscalView.ts'

const extra = { q_sum: null, annual: null, total_source: null, annual_gap: null }
const cell = (period: string, value: number, change: number | null = null) =>
  ({ period, label: period, value, change, source: 'tv', derived: false, unconfirmed: false })

// DIST: H1 of FY26/27 against FY25/26 (net profit)
const dist: FiscalGrid = {
  metric: 'net_income', label: 'net profit', q_months: ['APR-JUN', 'JUL-SEP', 'OCT-DEC', 'JAN-MAR'], all_years: 2,
  years: [
    { fy: 'FY26/27', y_end: 2027, complete: false, total: null, change: null, ...extra,
      quarters: [cell('2026-06-30', 3.964e9, -0.067), cell('2026-09-30', 3.835e9, -0.103), null, null] },
    { fy: 'FY25/26', y_end: 2026, complete: true, total: 16.75e9, change: 0.143, ...extra,
      quarters: [cell('2025-06-30', 4.25e9), cell('2025-09-30', 4.276e9), cell('2025-12-31', 4.287e9), cell('2026-03-31', 3.938e9)] },
  ],
}
const distP = { fy: 'FY26/27', last_fy: 'FY25/26', status: 'behind', change: -0.085 } as FiscalProgress

test('amounts and changes in words', () => {
  assert.equal(money(7.7997e9, 'net_income'), '7.80 bn')
  assert.equal(money(-912.44e6, 'revenue'), '−912.4 mn')
  assert.equal(money(0.8338, 'eps'), '0.83')
  assert.equal(money(null, 'eps'), '–')
  assert.equal(pct(-0.0852), '−8.5%')
  assert.equal(pct(0.143), '+14.3%')
  assert.equal(pct(0), '0.0%')
  assert.equal(pct(14.2), '15.2×')
  assert.equal(pct(null), '–')
})

test('cell tones: neutral under 5%, stronger with size, never a tint without a change', () => {
  assert.deepEqual(cellTone(0.03), { tone: null, strength: 0 })
  assert.deepEqual(cellTone(-0.1), { tone: 'down', strength: 1 })
  assert.deepEqual(cellTone(0.3), { tone: 'up', strength: 2 })
  assert.deepEqual(cellTone(1.5), { tone: 'up', strength: 3 })
  assert.deepEqual(cellTone(null), { tone: null, strength: 0 })
  assert.equal(cellBg(0.01), undefined)
  assert.match(cellBg(-0.6)!, /--bear\) 36%/)
})

test('status words follow the year so far', () => {
  assert.deepEqual(statusWords(distP), { text: "Behind FY25/26's pace", tone: 'bear' })
  assert.equal(statusWords({ ...distP, status: 'beaten' }).text, 'Already above all of FY25/26')
  assert.equal(statusWords({ ...distP, status: 'complete', change: 0.2 }).tone, 'bull')
  assert.equal(statusWords(null).text, 'No year to compare')
})

test('the comparison bars share one scale and mark last year', () => {
  const b = compareBars(dist, distP)!
  assert.equal(b.cur.length, 2)
  assert.equal(b.last.length, 4)
  assert.ok(Math.abs(b.mark! - 100) < 0.5)                 // last year is the longer bar here
  assert.equal(b.cur[1].left, b.cur[0].width)
  const curEnd = b.cur[1].left + b.cur[1].width
  assert.ok(Math.abs(curEnd - (7.799e9 / b.scale) * 100) < 0.01)
  // a loss quarter can't be stacked
  const loss = structuredClone(dist); loss.years[1].quarters[3]!.value = -1e8
  assert.equal(compareBars(loss, distP), null)
  assert.equal(compareBars(dist, { ...distP, last_fy: null }), null)
})

test('record cell and wording', () => {
  assert.equal(recordPeriod(dist), '2025-12-31')
  assert.equal(recordPeriod({ ...dist, years: [dist.years[0]] }), null)
  const r = { streak_up: 0, streak_down: 2 } as FiscalRecords
  assert.equal(streakText(r).text, '2 quarters in a row down on the year before')
  assert.equal(streakText({ ...r, streak_up: 4, streak_down: 0 }).tone, 'bull')
  assert.deepEqual([1, 2, 3, 4, 11, 12, 13, 21, 22, 30].map(ordinal), ['1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st', '22nd', '30th'])
})

test('an audited total past the stacked quarters, and the quarters note', () => {
  const g = structuredClone(dist)
  Object.assign(g.years[1], { total: 17.066e9, q_sum: 16.751e9, annual: 17.066e9, total_source: 'annual', annual_gap: 16.751 / 17.066 - 1 })
  const b = compareBars(g, distP)!
  assert.equal(b.scale, 17.066e9)
  assert.ok(Math.abs(b.mark! - 100) < 1e-9)
  const end = b.last[3].left + b.last[3].width
  assert.ok(end < 99 && end > 97)                            // the quarters stop short of the audited total
  assert.equal(b.lastTotal, 17.066e9)
  assert.equal(quartersNote(g.years[1], 'net_income'), 'qtrs 16.75 bn (−1.8%)')
  assert.equal(quartersNote({ ...g.years[1], annual_gap: 0.004 }, 'net_income'), null)
  assert.equal(quartersNote(dist.years[1], 'net_income'), null)
})
