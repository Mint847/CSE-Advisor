import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { EventMark } from '../api'
import { eventsShown, type EventSwitches } from './eventFilter.ts'

const mk = (id: string, family: EventMark['family'], basis: EventMark['link']['basis'], extra: Partial<EventMark> = {}): EventMark => ({
  id, family, kind: 'x', scope: basis === 'direct' ? 'company' : basis === 'market' ? 'market' : 'sector', at: '2026-11-20T07:30', timed: true,
  session: '2026-11-20', time: '2026-11-20', title: id, detail: '', url: null, source: '', importance: 3, tone: null, letter: 'R',
  link: { basis, text: '' }, realized: null, future: false, ...extra,
})
const ALL: EventSwitches = { ev_company: true, ev_rates: true, ev_macro: true, ev_policy: true, ev_future: true, ev_measured_only: true }
const marks = [
  mk('results', 'company', 'direct'),
  mk('hike-bank', 'rates', 'measured'),
  mk('hike-market', 'rates', 'market'),
  mk('us-fall', 'macro', 'market'),
  mk('levy', 'policy', 'rules'),
  mk('next-cbsl', 'future', 'industry', { future: true, route_family: 'rates' }),
]

test('by default, grey market-wide pins are left out', () => {
  assert.deepEqual(eventsShown(marks, ALL).map(m => m.id), ['results', 'hike-bank', 'levy', 'next-cbsl'])
})

test('with every market event on', () => {
  assert.equal(eventsShown(marks, { ...ALL, ev_measured_only: false }).length, marks.length)
})

test('a family switch hides its events, and future ones of that family', () => {
  assert.deepEqual(eventsShown(marks, { ...ALL, ev_rates: false }).map(m => m.id), ['results', 'levy'])
  assert.deepEqual(eventsShown(marks, { ...ALL, ev_future: false }).map(m => m.id), ['results', 'hike-bank', 'levy'])
})
