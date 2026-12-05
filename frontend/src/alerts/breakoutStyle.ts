// The look of breakout / break-of-structure alerts everywhere in the app (inbox, bell, stock page, chart): a colour set
// used for nothing else, plus an icon and a word on every badge so the colour is never the only signal.
export type BrkStage = 'setup' | 'break' | 'break_novol' | 'confirmed' | 'weak' | 'fakeout' | 'failed'
export type BrkDir = 'up' | 'down'

export interface BrkLook { word: string; icon: string; color: string; cls: string; bg: string; loud: boolean }

const VAR = { up: 'var(--brk-up)', down: 'var(--brk-down)', setup: 'var(--brk-setup)', fake: 'var(--brk-fake)' }

/** Badge text, icon and colour for one alert. `kind` bos / choch reads as structure. */
export function brkLook(stage: string, dir: string, kind?: string | null, priority?: string | null): BrkLook {
  const up = dir !== 'down'
  const smc = kind === 'bos' ? 'BoS' : kind === 'choch' ? 'CHoCH' : null
  if (stage === 'setup') return { word: 'SETUP', icon: '👀', color: VAR.setup, cls: 'text-brk-setup', bg: 'bg-brk-setup', loud: false }
  if (stage === 'fakeout' || stage === 'failed')
    return { word: stage === 'fakeout' ? 'FAKE-OUT' : 'FAILED', icon: '⚠', color: VAR.fake, cls: 'text-brk-fake', bg: 'bg-brk-fake', loud: priority === 'high' }
  // a TJR structure level closed beyond on a weak candle (no displacement): not a BoS yet, so never loud
  if (stage === 'weak') return { word: `WEAK CLOSE${smc ? ' · not a ' + smc : ''}`, icon: `〰${up ? '▲' : '▼'}`, color: VAR.fake, cls: 'text-brk-fake', bg: 'bg-brk-fake', loud: false }
  const color = up ? VAR.up : VAR.down
  const cls = up ? 'text-brk-up' : 'text-brk-down'
  const bg = up ? 'bg-brk-up' : 'bg-brk-down'
  const arrow = up ? '▲' : '▼'
  if (stage === 'confirmed') return { word: `CONFIRMED${smc ? ' ' + smc : ''}`, icon: `✓${arrow}`, color, cls, bg, loud: priority === 'high' }
  const word = smc ? `${smc} ${up ? 'UP' : 'DOWN'}` : up ? 'BREAKOUT' : 'BREAKDOWN'
  return { word: stage === 'break_novol' ? `${word} · no volume` : word, icon: `⚡${arrow}`, color, cls, bg, loud: priority === 'high' }
}

/** "3.4× vol" for a relative-volume figure, or '' when there is none. */
export const rvolText = (r?: number | null) => r == null || !Number.isFinite(r) ? '' : `${r.toFixed(1)}× vol`

/** Is an inbox entry a breakout alert? */
export const isBreakout = (kind?: string | null) => kind === 'breakout'
