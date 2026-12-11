// Command-line history, kept on this device (localStorage), like a terminal's: ↑ recalls the last command, ↓ steps
// back towards the newest; an empty command line lists the most recent ones. Pure helpers, tested in cmdHistory.test.ts.

export const HISTORY_KEY = 'cmd_history'
export const HISTORY_MAX = 50
export const RECENT_N = 8

/** Normalise what was typed: upper case, single spaces, no trailing <GO>. ASK keeps its wording. */
export function clean(raw: string): string {
  const t = raw.trim().replace(/\s*<?go>?$/i, '').replace(/\s+/g, ' ')
  return /^ask\s/i.test(t) ? 'ASK ' + t.slice(4) : t.toUpperCase()
}

/** Newest first; a repeated command moves to the front instead of appearing twice. */
export function push(list: string[], raw: string, max = HISTORY_MAX): string[] {
  const c = clean(raw)
  if (!c) return list
  return [c, ...list.filter(x => x !== c)].slice(0, max)
}

/** One ↑ (dir +1) or ↓ (dir -1) from position `idx` (-1 = the line being typed). Returns the new index and the text. */
export function stepHistory(list: string[], idx: number, dir: 1 | -1): { idx: number; text: string } {
  const n = Math.max(-1, Math.min(list.length - 1, idx + dir))
  return { idx: n, text: n < 0 ? '' : list[n] }
}

export function load(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(HISTORY_KEY) ?? '[]')
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string').slice(0, HISTORY_MAX) : []
  } catch { return [] }
}

export function save(list: string[]): void {
  try { localStorage.setItem(HISTORY_KEY, JSON.stringify(list.slice(0, HISTORY_MAX))) } catch { /* private mode */ }
}
