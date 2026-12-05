// How the inbox is laid out: alerts under headings (Positions, Signals, Price, Results, News), market-wide results ranked
// best signal first, and unconfirmed market results folded into one line. Pure functions, unit-tested (group.test.ts).
import type { InboxEvent } from '../api'

export type Category = 'breakouts' | 'positions' | 'signals' | 'price' | 'results' | 'rates' | 'world' | 'news' | 'other'
export const CATEGORY_ORDER: Category[] = ['breakouts', 'positions', 'signals', 'price', 'results', 'rates', 'world', 'news', 'other']
export const CATEGORY_LABEL: Record<Category, string> = {
  breakouts: 'Breakouts & structure', positions: 'Positions', signals: 'Signals', price: 'Price', results: 'Results', rates: 'Rates & macro',
  world: 'World & IPOs', news: 'News', other: 'Other',
}
/** Best first: the order the results digest lists the grades in. */
export const GRADES = ['STRONG BEAT', 'TURNAROUND', 'BEAT', 'IN LINE', 'MISS', 'LOSS'] as const

const catOf = (e: InboxEvent): Category => (CATEGORY_ORDER as string[]).includes(e.category ?? '') ? e.category as Category : 'other'

/** A results alert whose figures could not be confirmed (older entries have no data: read it from the text). */
export function needsCheck(e: InboxEvent): boolean {
  if (e.kind !== 'results') return false
  const v = e.data?.needs_check
  return typeof v === 'boolean' ? v : /need a check/i.test(e.text)
}

/** The results grade, from the data or (older entries) the text. */
export function gradeOf(e: InboxEvent): string | null {
  const g = e.data?.grade
  if (typeof g === 'string') return g
  if (e.kind !== 'results') return null
  return GRADES.find(x => new RegExp(`(^|[^A-Z])${x}([^A-Z]|$)`).test(e.text)) ?? null
}

const rankOf = (e: InboxEvent): number => {
  const r = e.data?.rank
  if (typeof r === 'number') return r
  const g = gradeOf(e)
  return g ? 100 - 10 * GRADES.indexOf(g as (typeof GRADES)[number]) : -1
}

/** Market results stay folded when unconfirmed; your own stocks never fold. */
export const folds = (e: InboxEvent): boolean => !e.mine && needsCheck(e)

export interface Section { category: Category; label: string; events: InboxEvent[]; folded: InboxEvent[]; unread: number }

/** Alerts under their headings, in a fixed order; newest first within a heading (results: best first for other companies). */
export function sections(events: InboxEvent[]): Section[] {
  const by = new Map<Category, InboxEvent[]>()
  for (const e of events) by.set(catOf(e), [...(by.get(catOf(e)) ?? []), e])
  return CATEGORY_ORDER.filter(c => by.has(c)).map(c => {
    const all = by.get(c)!
    const folded = all.filter(folds)
    const shown = all.filter(e => !folds(e))
    return { category: c, label: CATEGORY_LABEL[c], events: c === 'results' ? rankResults(shown) : newestFirst(shown), folded,
             unread: all.filter(e => !e.read).length }
  })
}

const newestFirst = (xs: InboxEvent[]) => [...xs].sort((a, b) => b.id - a.id)

/** Your own stocks first, then the best signal, then the newest. */
export const rankResults = (xs: InboxEvent[]) =>
  [...xs].sort((a, b) => Number(!!b.mine) - Number(!!a.mine) || rankOf(b) - rankOf(a) || b.id - a.id)

export interface Digest { grades: { grade: string; n: number }[]; ungraded: number; needCheck: number; total: number }

/** How many results of each grade, plus the unconfirmed ones: the Market tab's summary line. */
export function digest(events: InboxEvent[]): Digest {
  const res = events.filter(e => e.kind === 'results')
  const check = res.filter(needsCheck)
  const ok = res.filter(e => !needsCheck(e))
  return {
    grades: GRADES.map(g => ({ grade: g, n: ok.filter(e => gradeOf(e) === g).length })).filter(x => x.n > 0),
    ungraded: ok.filter(e => !gradeOf(e)).length, needCheck: check.length, total: res.length,
  }
}

export function digestText(d: Digest): string {
  const parts = d.grades.map(g => `${g.n} ${g.grade}`)
  if (d.ungraded) parts.push(`${d.ungraded} not graded`)
  if (d.needCheck) parts.push(`${d.needCheck} need a check`)
  return parts.join(' · ')
}
