import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { InboxEvent } from '../api'
import { digest, digestText, folds, gradeOf, needsCheck, rankResults, sections } from './group.ts'

let n = 0
const ev = (kind: string, category: string, extra: Partial<InboxEvent> = {}): InboxEvent =>
  ({ id: ++n, symbol: 'X.N0000', kind, text: '', read: false, alert_id: null, at: '2026-11-12T10:00:00Z', category, mine: true, data: null, ...extra })

test('headings come in a fixed order, whatever order the alerts arrived in', () => {
  const xs = [ev('announcement', 'news'), ev('results', 'results'), ev('stop', 'positions'), ev('signal_change', 'signals'), ev('odd', 'nonsense')]
  assert.deepEqual(sections(xs).map(s => s.label), ['Positions', 'Signals', 'Results', 'News', 'Other'])
})

test('newest first under a heading; unread counted', () => {
  const a = ev('signal_change', 'signals'), b = ev('new_pattern', 'signals', { read: true })
  const [s] = sections([a, b])
  assert.deepEqual(s.events.map(e => e.id), [b.id, a.id])
  assert.equal(s.unread, 1)
})

test('results: your stocks first, then best signal, then newest', () => {
  const low = ev('results', 'results', { mine: false, data: { rank: 20, grade: 'IN LINE', needs_check: false } })
  const top = ev('results', 'results', { mine: false, data: { rank: 95, grade: 'STRONG BEAT', needs_check: false } })
  const mine = ev('results', 'results', { mine: true, data: { rank: 5, grade: 'MISS', needs_check: false } })
  assert.deepEqual(rankResults([low, top, mine]).map(e => e.id), [mine.id, top.id, low.id])
})

test('unconfirmed market results fold; your own never do; older entries are read from their text', () => {
  const market = ev('results', 'results', { mine: false, data: { needs_check: true } })
  const own = ev('results', 'results', { mine: true, data: { needs_check: true } })
  const oldText = ev('results', 'results', { mine: false, text: 'JUL-SEP 26 results out: figures need a check (EPS read as 1.38 but not confirmed).' })
  assert.equal(folds(market), true)
  assert.equal(folds(own), false)
  assert.equal(needsCheck(oldText), true)
  const [s] = sections([market, own, oldText])
  assert.deepEqual(s.folded.map(e => e.id).sort(), [market.id, oldText.id].sort())
  assert.deepEqual(s.events.map(e => e.id), [own.id])
})

test('the digest counts each grade, best first, and the unconfirmed ones', () => {
  const xs = [
    ev('results', 'results', { data: { grade: 'BEAT', needs_check: false } }),
    ev('results', 'results', { data: { grade: 'STRONG BEAT', needs_check: false } }),
    ev('results', 'results', { data: { grade: 'BEAT', needs_check: false } }),
    ev('results', 'results', { text: 'JUL-SEP 26 results: EPS 0.94 (YoY -4%), P/E 7.69 · IN LINE · CHEAP' }),       // an older entry: no data
    ev('results', 'results', { data: { grade: null, needs_check: false } }),
    ev('results', 'results', { data: { needs_check: true } }),
    ev('signal_change', 'signals'),
  ]
  const d = digest(xs)
  assert.deepEqual(d.grades, [{ grade: 'STRONG BEAT', n: 1 }, { grade: 'BEAT', n: 2 }, { grade: 'IN LINE', n: 1 }])
  assert.equal(digestText(d), '1 STRONG BEAT · 2 BEAT · 1 IN LINE · 1 not graded · 1 need a check')
  assert.equal(gradeOf(ev('results', 'results', { text: 'x · STRONG BEAT · CHEAP' })), 'STRONG BEAT')
})

test('world results, big moves and IPOs sit under their own heading, after Results; never folded', () => {
  const xs = [ev('ipo', 'world', { symbol: null }), ev('results', 'results'), ev('world_results', 'world', { symbol: 'NASDAQ:NVDA', data: { grade: 'BEAT' } }), ev('world_move', 'world')]
  const s = sections(xs)
  assert.deepEqual(s.map(x => x.label), ['Results', 'World & IPOs'])
  assert.equal(s[1].events.length, 3)
  assert.equal(s[1].folded.length, 0)
})

test('rate alerts get their own heading, before World & IPOs', () => {
  const s = sections([ev('ipo', 'world', { symbol: null }), ev('rates', 'rates', { symbol: null }), ev('results', 'results')])
  assert.deepEqual(s.map(x => x.label), ['Results', 'Rates & macro', 'World & IPOs'])
})
