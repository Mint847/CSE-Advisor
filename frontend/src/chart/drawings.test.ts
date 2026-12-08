import assert from 'node:assert/strict'
import { test } from 'node:test'
import { hitTest, segDist, shifted, snapPrice, tidy, type Drawing, type Placed } from './drawGeom.ts'

test('distance to a segment', () => {
  assert.equal(segDist({ x: 5, y: 3 }, { x: 0, y: 0 }, { x: 10, y: 0 }), 3)
  assert.equal(segDist({ x: 15, y: 0 }, { x: 0, y: 0 }, { x: 10, y: 0 }), 5)          // past the end: to the end point
  assert.equal(segDist({ x: 3, y: 4 }, { x: 0, y: 0 }, { x: 0, y: 0 }), 5)            // a zero-length segment
})

test('the magnet snaps to the nearest OHLC within reach, else keeps the pointer price', () => {
  const bar = { open: 10, high: 12, low: 9, close: 11 }
  const toY = (p: number) => 200 - p * 10                                               // 10 px per unit
  assert.equal(snapPrice(11.95, bar, toY, toY(11.95)), 12)
  assert.equal(snapPrice(10.4, bar, toY, toY(10.4)), 10)                                // 4 px from the open, 6 from the close
  assert.equal(snapPrice(10.5, bar, toY, toY(10.5), 4), 10.5)                           // a tight magnet: nothing close enough
  assert.equal(snapPrice(10.5, undefined, toY, 0), 10.5)
})

test('prices are rounded for their size', () => {
  assert.equal(tidy(21.534781), 21.53)
  assert.equal(tidy(1136000.4), 1136000.4)
  assert.equal(tidy(0.123456), 0.1235)
  assert.equal(tidy(5.12345), 5.123)
})

const D = (id: string, kind: Drawing['kind']): Drawing => ({ id, kind, p1: { time: 't', price: 1 }, color: '#fff' })

test('hit testing: handles first, then bodies, newest on top', () => {
  const placed: Placed[] = [
    { d: D('h', 'hline'), a: { x: 0, y: 50 }, b: null, w: 0 },
    { d: D('t', 'trend'), a: { x: 10, y: 10 }, b: { x: 110, y: 110 }, w: 0 },
    { d: D('r', 'rect'), a: { x: 200, y: 20 }, b: { x: 260, y: 80 }, w: 0 },
    { d: D('x', 'text'), a: { x: 300, y: 100 }, b: null, w: 40 },
  ]
  assert.deepEqual(hitTest(placed, { x: 400, y: 52 }), { id: 'h', part: 'body' })     // anywhere along a horizontal line
  assert.deepEqual(hitTest(placed, { x: 60, y: 62 }), { id: 't', part: 'body' })
  assert.deepEqual(hitTest(placed, { x: 109, y: 111 }), { id: 't', part: 'p2' })
  assert.deepEqual(hitTest(placed, { x: 11, y: 9 }), { id: 't', part: 'p1' })
  assert.deepEqual(hitTest(placed, { x: 230, y: 50 }), { id: 'r', part: 'body' })      // inside a rectangle
  assert.deepEqual(hitTest(placed, { x: 320, y: 95 }), { id: 'x', part: 'body' })
  assert.equal(hitTest(placed, { x: 160, y: 300 }), null)
})

test('moving a drawing shifts both points by bars and price', () => {
  const labels = ['a', 'b', 'c', 'd', 'e']
  const d: Drawing = { id: '1', kind: 'trend', p1: { time: 'a', price: 10 }, p2: { time: 'c', price: 12 }, color: '#fff' }
  const m = shifted(d, 2, 0.5, t => labels.indexOf(t), i => labels[i] ?? null)
  assert.deepEqual([m.p1, m.p2], [{ time: 'c', price: 10.5 }, { time: 'e', price: 12.5 }])
  const off = shifted(d, 9, 0, t => labels.indexOf(t), i => labels[i] ?? null)          // past the last bar: the time stays
  assert.equal(off.p2!.time, 'c')
})

// ---------------------------------------------------------------- 7 Dec 2026: the TradingView-style tools
import {
  alertConds, channelLines, extendSeg, fibPrices, indexPast, labelAt, movePoint, newPosition, pitchforkLines, positionStats,
  rangeStats, readDrawState, shapeOf, visibleIn,
} from './drawGeom.ts'

const P = (time: string, price: number) => ({ time, price })

test('Fib retracement: 0 at the second point, 1 at the first; extension: 0 at the pullback, 1 a full move beyond', () => {
  const fib: Drawing = { id: 'f', kind: 'fib', p1: P('a', 10), p2: P('b', 20), color: '#fff' }
  const lv = Object.fromEntries(fibPrices(fib).map(x => [x.level, x.price]))
  assert.equal(lv[0], 20); assert.equal(lv[1], 10); assert.equal(lv[0.5], 15); assert.equal(lv[0.618], 13.82)
  const ext: Drawing = { id: 'e', kind: 'fibext', p1: P('a', 10), p2: P('b', 20), p3: P('c', 15), color: '#fff', levels: [0, 1, 1.618] }
  assert.deepEqual(fibPrices(ext).map(x => x.price), [15, 25, 31.18])
  assert.deepEqual(fibPrices({ ...ext, p3: undefined }), [])
})

test('lines extend to the pane edges only on the sides asked', () => {
  const a = { x: 10, y: 50 }, b = { x: 20, y: 40 }
  assert.deepEqual(extendSeg(a, b, false, false, 100, 100), [a, b])
  const [u, v] = extendSeg(a, b, false, true, 100, 100)
  assert.deepEqual(u, a); assert.deepEqual(v, { x: 60, y: 0 })                       // up and to the right, to the top edge
  const [s, e] = extendSeg(a, b, true, true, 100, 100)
  assert.deepEqual([s, e], [{ x: 0, y: 60 }, { x: 60, y: 0 }])
  const [h1, h2] = extendSeg({ x: 10, y: 5 }, { x: 20, y: 5 }, true, true, 100, 100)  // flat: the whole width
  assert.deepEqual([h1.x, h2.x], [0, 100])
})

test('channel: the parallel goes through the third point, the midline halfway', () => {
  const ch = channelLines({ x: 0, y: 100 }, { x: 100, y: 50 }, { x: 50, y: 95 })    // the line is at y 75 at x 50
  assert.deepEqual(ch.par, [{ x: 0, y: 120 }, { x: 100, y: 70 }])
  assert.deepEqual(ch.mid, [{ x: 0, y: 110 }, { x: 100, y: 60 }])
})

test('pitchfork: the median runs from the pivot through the middle of the other two', () => {
  const pf = pitchforkLines({ x: 0, y: 100 }, { x: 50, y: 40 }, { x: 50, y: 80 })
  assert.deepEqual(pf.median, [{ x: 0, y: 100 }, { x: 50, y: 60 }])
  assert.deepEqual(pf.upper, [{ x: 50, y: 40 }, { x: 100, y: 0 }])
  assert.deepEqual(pf.lower, [{ x: 50, y: 80 }, { x: 100, y: 40 }])
})

test('the ruler: change, %, bars, calendar days and volume', () => {
  const times = ['2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04', '2026-12-07']
  const r = rangeStats({ id: 'r', kind: 'range', p1: P('2026-12-02', 40), p2: P('2026-12-07', 44), color: '#fff' }, times, [1, 2, 3, 4, 5])
  assert.deepEqual(r, { change: 4, pct: 10, bars: 3, days: 5, volume: 14 })
  const down = rangeStats({ id: 'r', kind: 'range', p1: P('2026-12-07', 44), p2: P('2026-12-02', 40), color: '#fff' }, times)
  assert.equal(down.pct, -9.09); assert.equal(down.bars, -3); assert.equal(down.volume, null)
})

test('a long / short position: 5% stop, 2R target, risk-reward and the right sides', () => {
  const l = newPosition('long', P('2026-12-04', 100), '2027-01-01', '#fff')
  assert.equal(l.p2!.price, 95); assert.equal(l.p3!.price, 110)
  const s = positionStats(l)
  assert.deepEqual([s.risk, s.reward, s.rr, s.stopPct, s.targetPct, s.valid], [5, 10, 2, -5, 10, true])
  const sh = positionStats(newPosition('short', P('2026-12-04', 100), 'x', '#fff'))
  assert.deepEqual([sh.stop, sh.target, sh.valid], [105, 90, true])
  assert.equal(positionStats({ ...l, p2: P('x', 105) }).valid, false)                 // a long with its stop above the entry
  const moved = movePoint(l, 'p2', P('2027-02-01', 97))                              // the stop and target share the right edge
  assert.equal(moved.p3!.time, '2027-02-01'); assert.equal(moved.p2!.price, 97); assert.equal(moved.p3!.price, 110)
})

test('hit testing reaches every tool and its third handle', () => {
  const W = 1000, H = 1000
  const ch: Drawing = { id: 'c', kind: 'channel', p1: P('a', 1), p2: P('b', 1), p3: P('c', 1), color: '#fff' }
  const a = { x: 0, y: 100 }, b = { x: 100, y: 50 }, c = { x: 50, y: 95 }
  const placed: Placed[] = [{ d: ch, a, b, c, w: 0, shape: shapeOf(ch, a, b, c, W, H) }]
  assert.deepEqual(hitTest(placed, { x: 51, y: 96 }), { id: 'c', part: 'p3' })
  assert.deepEqual(hitTest(placed, { x: 80, y: 80 }), { id: 'c', part: 'body' })       // on the parallel (y 80 at x 80)
  const v: Drawing = { id: 'v', kind: 'vline', p1: P('a', 1), color: '#fff' }
  assert.deepEqual(hitTest([{ d: v, a: { x: 300, y: 10 }, b: null, w: 0, shape: shapeOf(v, { x: 300, y: 10 }, null, null, W, H) }], { x: 302, y: 700 }), { id: 'v', part: 'body' })
  const fib: Drawing = { id: 'f', kind: 'fib', p1: P('a', 10), p2: P('b', 20), color: '#fff' }
  const fa = { x: 100, y: 200 }, fb = { x: 300, y: 100 }
  const sh = shapeOf(fib, fa, fb, null, W, H, p => 300 - p * 10)                    // 10 px per unit
  assert.deepEqual(hitTest([{ d: fib, a: fa, b: fb, w: 0, shape: sh }], { x: 200, y: 151 }), { id: 'f', part: 'body' })  // the 50% line (15)
  const lg = newPosition('long', P('a', 100), 'b', '#fff')
  const la = { x: 100, y: 500 }, lb = { x: 300, y: 550 }, lc = { x: 300, y: 400 }
  assert.deepEqual(hitTest([{ d: lg, a: la, b: lb, c: lc, w: 0, shape: shapeOf(lg, la, lb, lc, W, H) }], { x: 300, y: 401 }), { id: lg.id, part: 'p3' })
})

test('moving a three-point drawing moves its third point too', () => {
  const labels = ['a', 'b', 'c', 'd', 'e', 'f']
  const d: Drawing = { id: '1', kind: 'pitchfork', p1: P('a', 10), p2: P('b', 12), p3: P('c', 8), color: '#fff' }
  const m = shifted(d, 1, 1, t => labels.indexOf(t), i => labels[i] ?? null)
  assert.deepEqual(m.p3, { time: 'd', price: 9 })
})

test('labels past the last daily bar skip weekends; weekly and intraday series do not project', () => {
  const daily = ['2026-12-03', '2026-12-04']                                           // Thursday, Friday
  assert.equal(labelAt(daily, 1), '2026-12-04')
  assert.equal(labelAt(daily, 2), '2026-12-07')                                       // the Monday after
  assert.equal(labelAt(daily, 6), '2026-12-11')
  assert.equal(indexPast(daily, '2026-12-11'), 6)
  assert.equal(labelAt(['2026-11-23', '2026-11-30'], 3), null)                         // weekly bars
  assert.equal(labelAt(['2026-12-04 10:00', '2026-12-04 10:05'], 4), null)
})

test('timeframe visibility and hiding', () => {
  const d: Drawing = { id: '1', kind: 'hline', p1: P('a', 1), color: '#fff' }
  assert.equal(visibleIn(d, '5m'), true)
  assert.equal(visibleIn({ ...d, tfs: 'daily' }, '5m'), false)
  assert.equal(visibleIn({ ...d, tfs: 'daily' }, '1W'), true)
  assert.equal(visibleIn({ ...d, tfs: 'intraday' }, '1D'), false)
  assert.equal(visibleIn({ ...d, hidden: true }, '1D'), false)
})

test('saved drawings: an old plain list opens as the set "Main"; a broken value is an empty set', () => {
  const old = [{ id: 'x', kind: 'hline', p1: P('a', 1), color: '#fff' }]
  const st = readDrawState(old)
  assert.deepEqual([st.v, st.active, st.mineOnly, st.sets.length, st.sets[0].name, st.sets[0].drawings.length], [2, 'main', false, 1, 'Main', 1])
  const two = readDrawState({ v: 2, active: 'b', mineOnly: true, sets: [{ id: 'a', name: 'Swing', drawings: [] }, { id: 'b', name: 'Long term', drawings: old }] })
  assert.deepEqual([two.active, two.mineOnly, two.sets[1].drawings.length], ['b', true, 1])
  assert.equal(readDrawState({ v: 2, active: 'zz', sets: [{ id: 'a', name: 'A', drawings: [] }] }).active, 'a')   // a missing set: the first
  assert.equal(readDrawState('junk').sets[0].drawings.length, 0)
})

test('alert choices by tool', () => {
  assert.deepEqual(alertConds('trend').map(c => c.id), ['cross', 'cross_up', 'cross_down'])
  assert.deepEqual(alertConds('channel').map(c => c.id), ['exit', 'break_up', 'break_down'])
  assert.deepEqual(alertConds('long').map(c => c.id), ['either', 'target', 'stop'])
  assert.deepEqual(alertConds('range'), [])
})
