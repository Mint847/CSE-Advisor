// Indices, currencies and commodities in the command line: "ASPI <GO>", "USDLKR GP", "BRENT DES", "USDLKR CURNCY GP".
// Pure (no React), so it is tested with node --test.

export type SecClass = 'Index' | 'Curncy' | 'Comdty'
export interface SecCatalog {
  codes: string[]                          // ASPI, USDLKR, BRENT ...
  aliases: Record<string, string>          // ASI -> ASPI, OIL -> BRENT ...
  yellow: Record<string, SecClass>         // INDEX / CURNCY / COMDTY -> class
  classOf: Record<string, SecClass>        // code -> class
}

/** The functions an instrument page has: GP the chart, DES its description, CN / NEWS its headlines. */
export const SEC_TAB_OF: Record<string, string | null> = { GP: null, DES: null, CN: 'news', NEWS: 'news' }
export const SEC_TF_OF: Record<string, string> = { '1M': '1m', '5M': '5m', '15M': '15m', '1H': '1h', '4H': '4h', '1D': '1D', '1W': '1W' }

/** The stored macro / FX series codes (MKT world panel, FX page, DRV) and the instrument page each one opens. */
const SEC_OF_SERIES: Record<string, string> = {
  brent: 'BRENT', ndx: 'NDX', spx: 'SPX', usdlkr: 'USDLKR', gold: 'GOLD', nifty: 'NIFTY',
  eurlkr: 'EURLKR', gbplkr: 'GBPLKR', jpylkr: 'JPYLKR', cnylkr: 'CNYLKR', audlkr: 'AUDLKR', aedlkr: 'AEDLKR', inrlkr: 'INRLKR',
  palm: 'CPO', rubber_sgx: 'RUBBER', sugar: 'SUGAR', wheat: 'WHEAT', wmp: 'WMP',
  wb_tea_col: 'TEA', wb_rubber: 'RSS3', wb_coconut: 'COCONUT',
}
/** "/sec/BRENT" for a stored series code ("brent"), or null if it has no instrument page. */
export function secHref(seriesCode: string): string | null {
  const c = SEC_OF_SERIES[seriesCode]
  return c ? `/sec/${c}` : null
}

/** The instrument a token names: its own code first; an alias (OIL, ASI) only when `aliases` is true. */
export function secCode(tok: string, cat: SecCatalog, aliases = true): string | null {
  const t = tok.toUpperCase().replace(/^\^/, '')
  if (cat.codes.includes(t)) return t
  if (aliases && cat.aliases[t] && cat.codes.includes(cat.aliases[t])) return cat.aliases[t]
  return null
}

export interface SecTarget { code: string; path: string }

/** Builds the /sec/ path for an instrument code and the rest of the command (a function and / or a timeframe, any order). */
export function secPath(code: string, rest: string[]): string {
  const fn = rest.find(x => x in SEC_TAB_OF)
  const tab = fn ? SEC_TAB_OF[fn] : null
  const tf = rest.map(x => SEC_TF_OF[x]).find(Boolean)
  const sp = new URLSearchParams()
  if (tab) sp.set('tab', tab)
  if (tf && tf !== '1D') sp.set('tf', tf)
  const qs = sp.toString()
  return `/sec/${code}${qs ? '?' + qs : ''}`
}

/**
 * The instrument a command opens, or null.
 * - With a yellow key ("USDLKR CURNCY GP") the instrument wins, and the key must match its class.
 * - Without one, a tracked CSE ticker wins (`isStock`); then the instrument's own code; aliases only if `aliases`.
 */
export function parseSec(parts: string[], cat: SecCatalog, isStock: (t: string) => boolean, aliases = true): SecTarget | null {
  if (!parts.length) return null
  const [a, ...rest] = parts.map(p => p.toUpperCase())
  const yk = rest.find(x => x in cat.yellow)
  if (yk) {
    const code = secCode(a, cat)
    if (!code || cat.classOf[code] !== cat.yellow[yk]) return null
    return { code, path: secPath(code, rest.filter(x => x !== yk)) }
  }
  if (isStock(a)) return null
  const code = secCode(a, cat, aliases)
  if (!code) return null
  // the rest must all be things an instrument page understands, else this is not an instrument command
  if (rest.some(x => !(x in SEC_TAB_OF) && !(x in SEC_TF_OF))) return null
  return { code, path: secPath(code, rest) }
}

/** A function or timeframe typed on an open instrument page ("DES <GO>", "1W <GO>"): the new path, or null. */
export function secPageCommand(code: string, a: string, search: string): string | null {
  const A = a.toUpperCase()
  const sp = new URLSearchParams(search)
  if (A in SEC_TAB_OF) {
    const tab = SEC_TAB_OF[A]
    if (tab) sp.set('tab', tab); else sp.delete('tab')
  } else if (SEC_TF_OF[A]) {
    if (SEC_TF_OF[A] === '1D') sp.delete('tf'); else sp.set('tf', SEC_TF_OF[A])
  } else return null
  const qs = sp.toString()
  return `/sec/${code}${qs ? '?' + qs : ''}`
}
