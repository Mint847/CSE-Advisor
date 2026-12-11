// Keyboard shortcuts for moving around the terminal, in the style most web apps share (Gmail, GitHub, Linear):
//   G then a letter   go to a page (G W watchlist, G P positions, ...)
//   Ctrl/Cmd + K      the command line
//   /                 the command line
//   ?                 the help panel
// The F-keys stay too, but an iPad or Mac keyboard has no easy F-keys, which is why the letters exist.
// The sequence logic is pure so it can be tested (shortcuts.test.ts).

export interface Go { letter: string; to: string; label: string }

/** Every page that has a G-shortcut. Letters are unique. */
export const GO: Go[] = [
  { letter: 'w', to: '/', label: 'Watchlist' },
  { letter: 'p', to: '/positions', label: 'Positions' },
  { letter: 'm', to: '/market', label: 'Market' },
  { letter: 'c', to: '/screener', label: 'Screener: candidates' },
  { letter: 'j', to: '/journal', label: 'Journal' },
  { letter: 'o', to: '/work', label: 'Workspace' },
  { letter: 's', to: '/settings', label: 'Settings' },
  { letter: 'a', to: '/alerts', label: 'Alerts' },
  { letter: 't', to: '/notes', label: 'Notes' },
  { letter: 'g', to: '/global', label: 'World' },
  { letter: 'h', to: '/heatmap', label: 'Heatmap' },
  { letter: 'n', to: '/news', label: 'News' },
  { letter: 'l', to: '/calendar', label: 'Calendar' },
  { letter: 'q', to: '/lab', label: 'Quant Lab' },
  { letter: 'x', to: '/screener?tab=custom', label: 'Screener: custom' },
  { letter: 'e', to: '/results', label: 'Results' },
  { letter: 'r', to: '/rates', label: 'Rates' },
  { letter: 'd', to: '/dividends', label: 'Dividends' },
  { letter: 'i', to: '/insiders', label: 'Insiders' },
  { letter: 'f', to: '/flows', label: 'Flows' },
  { letter: 'b', to: '/brief', label: 'Morning brief' },
  { letter: 'k', to: '/ask', label: 'Ask AI' },
  { letter: 'v', to: '/drivers', label: 'Drivers' },
  { letter: 'u', to: '/fx', label: 'FX & commodities' },
  { letter: 'y', to: '/park', label: 'Where to park money' },
  { letter: 'z', to: '/eco', label: 'Economy (ECO)' },
]
const BY_LETTER = new Map(GO.map(g => [g.letter, g]))
export const GO_LETTER_OF = (to: string): string | null => GO.find(g => g.to === to)?.letter ?? null

/** How long the second key may take after G. */
export const SEQUENCE_MS = 1500

export interface SeqState { armedAt: number | null }
export type SeqAction = { type: 'none' } | { type: 'armed' } | { type: 'go'; to: string } | { type: 'cancel' }

/** One key press. `plain` is false when a modifier (Ctrl, Cmd, Alt) is held or the focus is in a text box:
 *  those never start or finish a sequence. */
export function step(state: SeqState, key: string, now: number, plain: boolean): { state: SeqState; action: SeqAction } {
  const armed = state.armedAt != null && now - state.armedAt <= SEQUENCE_MS
  if (!plain) return { state: { armedAt: null }, action: armed ? { type: 'cancel' } : { type: 'none' } }
  const k = key.toLowerCase()
  if (armed) {
    const hit = BY_LETTER.get(k)
    if (hit && key.length === 1) return { state: { armedAt: null }, action: { type: 'go', to: hit.to } }
    return { state: { armedAt: null }, action: { type: 'cancel' } }          // any other key drops the sequence (and does its own job)
  }
  if (k === 'g' && key.length === 1) return { state: { armedAt: now }, action: { type: 'armed' } }
  return { state: { armedAt: null }, action: { type: 'none' } }
}
