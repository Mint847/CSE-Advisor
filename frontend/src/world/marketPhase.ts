// Where a world market stands at a given moment, from the session times the server sends (UTC): open (with trading time
// left to the close, lunch excluded), lunch, US pre-market / after hours, closed or a holiday. Worked out in the browser
// every second, so a timer stops at the close and restarts at the open without waiting for the server. Pure; tested in
// marketPhase.test.ts.
import type { WorldSession } from '../api'

export type Phase = 'open' | 'lunch' | 'pre' | 'post' | 'closed' | 'holiday'
export interface PhaseInfo { phase: Phase; left: number; elapsed: number; progress: number; resumes?: number; lastClose?: number }

export const ms = (iso: string | null | undefined) => (iso ? new Date(iso).getTime() : NaN)

/** HH:MM:SS (or "2d 04:10:05" past a day); never negative. */
export function hms(t: number): string {
  const s = Math.max(0, Math.floor(t / 1000))
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60), x = s % 60
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d ? `${d}d ` : ''}${p(h)}:${p(m)}:${p(x)}`
}

export function phaseOf(m: WorldSession, now: number): PhaseInfo {
  const open = ms(m.open_at), close = ms(m.close_at)
  const breaks = (m.breaks ?? []).map(([a, b]) => [ms(a), ms(b)] as [number, number])
  const inBreak = breaks.find(([a, b]) => now >= a && now < b)
  const tradingLeft = (from: number) => {                 // trading time left until the close, lunch excluded
    let left = Math.max(0, close - Math.max(from, open))
    for (const [a, b] of breaks) left -= Math.max(0, Math.min(b, close) - Math.max(a, from))
    return Math.max(0, left)
  }
  if (m.status === 'holiday') return { phase: 'holiday', left: 0, elapsed: 0, progress: 0 }
  if (now >= open && now < close) {
    const total = tradingLeft(open)
    const left = tradingLeft(now)
    return { phase: inBreak ? 'lunch' : 'open', left, elapsed: total - left, progress: total ? (total - left) / total : 0, resumes: inBreak?.[1] }
  }
  if (now < open && m.pre_at && now >= ms(m.pre_at)) return { phase: 'pre', left: 0, elapsed: 0, progress: 0 }
  const lastClose = now >= close ? close : ms(m.last_close_at)
  if (m.post_until && now >= lastClose && now < ms(m.post_until)) return { phase: 'post', left: 0, elapsed: 0, progress: 1, lastClose }
  return { phase: 'closed', left: 0, elapsed: 0, progress: now >= close ? 1 : 0, lastClose }
}

/** The next open to count down to: today's when it is still ahead, else the next trading day's. */
export function nextOpen(m: WorldSession, now: number): number {
  return ms(m.open_at) > now ? ms(m.open_at) : ms(m.next_open_at)
}
