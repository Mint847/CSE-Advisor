import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { WorldSession } from '../api'
import { hms, nextOpen, phaseOf } from './marketPhase.ts'

const at = (iso: string) => new Date(iso).getTime()
const base = (x: Partial<WorldSession>): WorldSession => ({
  market: 'X', label: 'X', zone: 'UTC', status: 'closed', local_time: '', day: '', open_at: null, close_at: null, breaks: [],
  next_open_at: null, last_close_at: null, early_close: null, holidays_known: true, segments: [], ...x,
})
// Fri 20 Nov 2026 New York session: 14:30-21:00 UTC, pre from 09:00, after hours to 01:00
const US = base({ market: 'US', status: 'open', open_at: '2026-11-20T14:30:00Z', close_at: '2026-11-20T21:00:00Z', pre_at: '2026-11-20T09:00:00Z',
  post_until: '2026-11-21T01:00:00Z', next_open_at: '2026-11-23T14:30:00Z', last_close_at: '2026-11-19T21:00:00Z' })
// Tokyo: 00:00-06:30 UTC with lunch 02:30-03:30
const TSE = base({ market: 'TSE', status: 'open', open_at: '2026-11-20T00:00:00Z', close_at: '2026-11-20T06:30:00Z',
  breaks: [['2026-11-20T02:30:00Z', '2026-11-20T03:30:00Z']], next_open_at: '2026-11-23T00:00:00Z' })

test('hms pads and rolls into days, never negative', () => {
  assert.equal(hms(0), '00:00:00')
  assert.equal(hms(3_723_000), '01:02:03')
  assert.equal(hms(86_400_000 + 61_000), '1d 00:01:01')
  assert.equal(hms(-5000), '00:00:00')
})

test('an open market counts down to the close, second by second', () => {
  const p = phaseOf(US, at('2026-11-20T20:59:59Z'))
  assert.equal(p.phase, 'open')
  assert.equal(hms(p.left), '00:00:01')
  assert.ok(p.progress > 0.99 && p.progress < 1)
})

test('at the close the timer stops at zero and after hours begins', () => {
  const p = phaseOf(US, at('2026-11-20T21:00:00Z'))
  assert.equal(p.phase, 'post')
  assert.equal(p.left, 0)
  assert.equal(phaseOf(US, at('2026-11-21T02:00:00Z')).phase, 'closed')
  assert.equal(nextOpen(US, at('2026-11-21T02:00:00Z')), at('2026-11-23T14:30:00Z'))
})

test('pre-market before the open, and the next open is today', () => {
  const now = at('2026-11-20T12:00:00Z')
  assert.equal(phaseOf(US, now).phase, 'pre')
  assert.equal(nextOpen(US, now), at('2026-11-20T14:30:00Z'))
})

test('lunch pauses the countdown: trading time left excludes the break', () => {
  const lunch = phaseOf(TSE, at('2026-11-20T03:00:00Z'))
  assert.equal(lunch.phase, 'lunch')
  assert.equal(hms(lunch.left), '03:00:00')                    // 03:30-06:30 still to trade
  assert.equal(lunch.resumes, at('2026-11-20T03:30:00Z'))
  const morning = phaseOf(TSE, at('2026-11-20T01:00:00Z'))
  assert.equal(hms(morning.left), '04:30:00')                  // 01:00-02:30 + 03:30-06:30
  assert.equal(hms(morning.elapsed), '01:00:00')
})

test('a holiday shows no countdown', () => {
  const p = phaseOf({ ...US, status: 'holiday' }, at('2026-11-20T15:00:00Z'))
  assert.equal(p.phase, 'holiday')
  assert.equal(p.left, 0)
})
