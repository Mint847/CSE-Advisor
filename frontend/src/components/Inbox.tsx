import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useDismiss } from '../useDismiss'
import { INBOX_CHANGED, api, fmt, ticker, type Inbox, type InboxEvent, type InboxMarket, type InboxScope } from '../api'
import { digest, digestText, rankResults, sections, folds } from '../alerts/group'
import { FILTER_EVENT, MARKET_HINT, MARKET_LABEL, emptyText, exchangeOf, readFilter, writeFilter } from '../alerts/inboxFilter'
import { brkLook, rvolText } from '../alerts/breakoutStyle'
import { SignalChips } from './EarningsCard'
import { growthCell } from './FundCells'

const NOTIFY_KEY = 'cse:notify'
const TAB_KEY = 'cse:inbox-tab'
const POLL_MS = 30000

export const notifyOn = () => { try { return localStorage.getItem(NOTIFY_KEY) === '1' && 'Notification' in window && Notification.permission === 'granted' } catch { return false } }
/** Ask the browser for permission, then remember the choice. Returns whether notifications are now on. */
export async function setNotify(on: boolean): Promise<boolean> {
  try {
    if (on) {
      if (!('Notification' in window)) return false
      if (Notification.permission !== 'granted' && (await Notification.requestPermission()) !== 'granted') return false
    }
    localStorage.setItem(NOTIFY_KEY, on ? '1' : '0')
  } catch { return false }
  return on
}

/** "5 min ago" / "Fri 14:32": the server stores UTC; show it in Colombo time. */
export function when(iso: string): string {
  const d = new Date(iso), s = (Date.now() - d.getTime()) / 1000
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  const tz = { timeZone: 'Asia/Colombo' } as const
  if (s < 86400) return d.toLocaleTimeString('en-GB', { ...tz, hour: '2-digit', minute: '2-digit' })
  return d.toLocaleString('en-GB', { ...tz, weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
}

/** The inbox (one tab of it), refreshed every 30 s and whenever something marks entries read. New unread entries about your
 *  own stocks become a browser notification (only if switched on and allowed); market-wide results never pop up, and the
 *  first load never notifies about old ones. */
/** The Sri Lanka / World / Both choice and the high-priority filter, shared by every inbox on the page. */
export function useInboxFilter() {
  const [f, setF] = useState(readFilter)
  useEffect(() => {
    const on = () => setF(readFilter())
    window.addEventListener(FILTER_EVENT, on)
    window.addEventListener('storage', on)                  // another tab changed it
    return () => { window.removeEventListener(FILTER_EVENT, on); window.removeEventListener('storage', on) }
  }, [])
  return { market: f.market, high: f.high, setMarket: (m: InboxMarket) => writeFilter({ market: m }), setHigh: (h: boolean) => writeFilter({ high: h }) }
}

export function useInbox(limit = 60, scope: InboxScope = 'all', market: InboxMarket = 'both', high = false) {
  // the list is kept with the tab it was loaded for, so switching tabs shows "Loading…" rather than the previous tab's alerts
  const key = `${scope}:${limit}:${market}:${high}`
  const [got, setGot] = useState<{ key: string; box: Inbox } | null>(null)
  const box = got && got.key === key ? got.box : null
  const seen = useRef<number | null>(null)
  const load = useCallback(() => {
    api.inbox(limit, scope, market, high).then(b => {
      setGot({ key: `${scope}:${limit}:${market}:${high}`, box: b })
      const top = b.events.reduce((m, e) => Math.max(m, e.id), 0)
      if (seen.current != null && notifyOn() && scope === 'mine') {
        b.events.filter(e => e.id > seen.current! && !e.read).slice(0, 3).forEach(e => {
          try { new Notification(e.symbol ? `${e.symbol.includes(':') ? e.symbol.split(':')[1] : ticker(e.symbol)} · CSE Advisor` : 'CSE Advisor', { body: e.text, tag: `cse-${e.id}` }) } catch { /* not allowed here */ }
        })
      }
      seen.current = Math.max(seen.current ?? 0, top)
    }).catch(() => {})
  }, [limit, scope, market, high])
  useEffect(() => {
    load()
    const t = window.setInterval(load, POLL_MS)
    window.addEventListener(INBOX_CHANGED, load)
    return () => { window.clearInterval(t); window.removeEventListener(INBOX_CHANGED, load) }
  }, [load])
  return { box, reload: load }
}

const Dot = ({ read }: { read: boolean }) =>
  <span className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${read ? 'bg-transparent' : 'bg-amber'}`} aria-label={read ? 'read' : 'unread'} />

/** Where an alert's stock chip goes: a world stock (EXCHANGE:TICKER) to its GLB page, an IPO to the GLB IPO list. */
function stockLink(e: InboxEvent): { to: string; label: string } | null {
  if (e.symbol?.startsWith('^')) return { to: `/sec/${e.symbol.slice(1)}`, label: e.symbol.slice(1) }   // an index, currency or commodity
  if (e.symbol && e.symbol.includes(':')) {
    const tab = e.kind === 'world_results' ? '?tab=earn' : e.kind === 'world_move' ? '?tab=news' : ''
    return { to: `/global/${encodeURIComponent(e.symbol)}${tab}`, label: e.symbol.split(':')[1] }
  }
  if (e.kind === 'ipo') {
    const glb = typeof e.data?.glb === 'string' ? e.data.glb : null
    return glb ? { to: `/global/${encodeURIComponent(glb)}`, label: 'IPO' } : { to: '/global#ipos', label: 'IPO' }
  }
  return e.symbol ? { to: `/stock/${e.symbol}`, label: ticker(e.symbol) } : null
}

/** "🌍 WORLD · NASDAQ" on a world (GLB) alert, so it is never taken for a CSE stock when both are shown. */
export function WorldTag({ e }: { e: InboxEvent }) {
  if (e.market !== 'world') return null
  const ex = exchangeOf(e.symbol)
  return <span className="mr-1.5 inline-flex items-center gap-0.5 border border-blue/50 px-1 text-[9px] font-semibold uppercase tracking-wide text-blue"
               title="A world (GLB) stock">🌍 World{ex ? ` · ${ex}` : ''}</span>
}

/** ⚑ on alerts that need attention (high-priority breakouts carry their own badge). */
const HighFlag = ({ e }: { e: InboxEvent }) => e.high && e.kind !== 'breakout'
  ? <span className="mr-1 text-[10px] font-bold text-amber" title="High priority" aria-label="High priority">⚑</span> : null

export function EventLine({ e, onOpen }: { e: InboxEvent; onOpen?: () => void }) {
  const ln = stockLink(e)
  return (
    <div className={`flex gap-2 border-t border-line/60 px-2.5 py-1.5 text-[12px] ${e.read ? 'text-muted' : ''} ${e.high && !e.read ? 'border-l-2 border-l-amber' : ''}`}>
      <Dot read={e.read} />
      <div className="min-w-0 flex-1">
        <div>
          <HighFlag e={e} /><WorldTag e={e} />
          {ln && <Link to={ln.to} onClick={onOpen} className="mr-1.5 font-semibold text-amber">{ln.label}</Link>}
          <span className={e.read ? '' : 'text-fg'}>{e.text}</span>
        </div>
        <div className="text-[10px] text-muted">{when(e.at)}</div>
      </div>
    </div>
  )
}

const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const str = (v: unknown) => (typeof v === 'string' ? v : null)

/** A breakout / break-of-structure alert: its own colour bar and badge (cyan up, magenta down, violet heads-up, orange
 *  fake-out), so it never looks like any other alert. High priority ones are bold with a ring. */
export function BreakoutLine({ e, onOpen }: { e: InboxEvent; onOpen?: () => void }) {
  const d = e.data ?? {}
  const look = brkLook(str(d.stage) ?? 'break', str(d.dir) ?? 'up', str(d.kind), str(d.priority))
  const ln = stockLink(e)
  const rv = rvolText(num(d.rvol))
  const tf = str(d.tf)
  return (
    <div className={`flex gap-2 border-t border-line/60 py-1.5 pl-1.5 pr-2.5 text-[12px] ${e.read ? 'opacity-70' : ''}`}
         style={{ borderLeft: `3px solid ${look.color}`, background: e.read ? undefined : `color-mix(in srgb, ${look.color} ${look.loud ? 12 : 6}%, transparent)` }}>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
          <WorldTag e={e} />
          <span className={`px-1 text-[10px] font-bold text-black ${look.loud && !e.read ? 'ring-1 ring-offset-1 ring-offset-black' : ''}`}
                style={{ background: look.color, ...(look.loud ? { ['--tw-ring-color' as string]: look.color } : {}) }}>{look.icon} {look.word}</span>
          {ln && <Link to={ln.to} onClick={onOpen} className="font-semibold" style={{ color: look.color }}>{ln.label}</Link>}
          {tf && tf !== '1D' && <span className="text-[10px] text-muted">{tf === '1W' ? 'weekly' : tf}</span>}
          {rv && <span className="num text-[10px]" style={{ color: look.color }}>{rv}</span>}
          {look.loud && <span className="text-[10px] font-semibold uppercase" style={{ color: look.color }}>high priority</span>}
        </div>
        <div className={e.read ? 'text-muted' : 'text-fg'}>{e.text}</div>
        <div className="text-[10px] text-muted">{when(e.at)}</div>
      </div>
    </div>
  )
}

/** A results alert as one compact line: quarter, EPS, growth, P/E and the signal as chips. Older entries fall back to text. */
function ResultLine({ e, onOpen }: { e: InboxEvent; onOpen?: () => void }) {
  const d = e.data
  if (!d || d.needs_check) return <EventLine e={e} onOpen={onOpen} />
  const eps = num(d.eps), yoy = num(d.yoy_q), pe = num(d.pe)
  return (
    <div className={`flex gap-2 border-t border-line/60 px-2.5 py-1.5 text-[12px] ${e.read ? 'text-muted' : ''}`}>
      <Dot read={e.read} />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
          {e.symbol && <Link to={`/stock/${e.symbol}?tab=des`} onClick={onOpen} className="font-semibold text-amber">{ticker(e.symbol)}</Link>}
          <span className="text-muted">{str(d.label)}</span>
          <span className={`num ${e.read ? '' : 'text-fg'}`}>EPS {eps == null ? '–' : `${fmt(eps, 4)} LKR`}</span>
          {yoy != null && <span className={`num ${yoy > 0 ? 'text-bull' : yoy < 0 ? 'text-bear' : ''}`}>YoY {growthCell(yoy)}</span>}
          {pe != null && <span className="num text-muted">P/E {pe.toFixed(4)}</span>}
        </div>
        <div className="mt-0.5 flex flex-wrap items-center gap-1.5">
          <SignalChips grade={str(d.grade)} valuation={str(d.valuation)} reaction={str(d.reaction)} small />
          <span className="text-[10px] text-muted">{when(e.at)}{d.late ? ' · caught up late' : ''}</span>
        </div>
      </div>
    </div>
  )
}

/** Unconfirmed market-wide results as one line that opens to the list (ticker, what was read, the statement). */
function FoldRow({ items, onOpen }: { items: InboxEvent[]; onOpen?: () => void }) {
  const [open, setOpen] = useState(false)
  if (!items.length) return null
  const unread = items.filter(e => !e.read).length
  return (
    <div className="border-t border-line/60 text-[12px]">
      <button className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left hover:bg-panel-2" aria-expanded={open} onClick={() => setOpen(o => !o)}>
        <Dot read={unread === 0} />
        <span className="text-warn">{open ? '▾' : '▸'} {items.length} statement{items.length > 1 ? 's' : ''} need a check</span>
        <span className="text-[10px] text-muted">figures read but not confirmed, or unreadable</span>
      </button>
      {open && (
        <ul className="pb-1 pl-7 pr-2.5">
          {items.map(e => {
            const d = e.data ?? {}
            const read = num(d.eps_read)
            return (
              <li key={e.id} className={`flex flex-wrap items-baseline gap-x-1.5 py-0.5 ${e.read ? 'text-muted' : ''}`}>
                {e.symbol && <Link to={`/stock/${e.symbol}?tab=des`} onClick={onOpen} className="font-semibold text-amber">{ticker(e.symbol)}</Link>}
                <span className="text-muted">{str(d.label)}</span>
                <span>{read != null ? `EPS read ${fmt(read, 4)}, not confirmed` : str(d.why) ?? e.text.replace(/^.*?figures need a check \(?/i, '').replace(/\)\.?$/, '')}</span>
                {str(d.url) && <a className="text-[11px] text-amber" href={str(d.url)!} target="_blank" rel="noreferrer">pdf</a>}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

/** One heading (Positions, Signals...) with its count; it can be collapsed. */
function SectionBlock({ label, unread, total, children, startOpen = true }: { label: string; unread: number; total: number; children: React.ReactNode; startOpen?: boolean }) {
  const [open, setOpen] = useState(startOpen)
  return (
    <div>
      <button className="flex w-full items-center gap-2 border-t border-line bg-panel-2/60 px-2.5 py-0.5 text-left text-[10px] font-semibold uppercase tracking-wider text-muted hover:text-fg"
              aria-expanded={open} onClick={() => setOpen(o => !o)}>
        <span>{open ? '▾' : '▸'} {label}</span>
        <span className="font-normal normal-case">{total}{unread ? ` · ${unread} new` : ''}</span>
      </button>
      {open && children}
    </div>
  )
}

const TABS: { id: InboxScope; label: string }[] = [{ id: 'mine', label: 'My stocks' }, { id: 'breakouts', label: '⚡ Breakouts' }, { id: 'market', label: 'Market results' },
  { id: 'all', label: 'All' }]
const readTab = (): InboxScope => { try { const v = localStorage.getItem(TAB_KEY); return v === 'market' || v === 'all' || v === 'breakouts' ? v : 'mine' } catch { return 'mine' } }

/** The inbox, split into My stocks (your lists, holdings and rules) and Market results (other companies' results, best first),
 *  each under headings. Shared by the bell's panel and the ALERTS page. */
export function InboxView({ limit = 60, onlyUnread = false, onOpen, maxHeight = '60vh' }: { limit?: number; onlyUnread?: boolean; onOpen?: () => void; maxHeight?: string }) {
  const [tab, setTabState] = useState<InboxScope>(readTab)
  const setTab = (t: InboxScope) => { setTabState(t); try { localStorage.setItem(TAB_KEY, t) } catch { /* private window */ } }
  const { market, high, setMarket, setHigh } = useInboxFilter()
  const { box } = useInbox(limit, tab, market, high)
  const open = (e: InboxEvent) => () => { onOpen?.(); if (!e.read) api.markRead([e.id]) }
  const events = (box?.events ?? []).filter(e => !onlyUnread || !e.read)
  const counts: Record<InboxScope, number | undefined> = { mine: box?.unread_mine, market: box?.unread_market, breakouts: box?.unread_breakouts, all: box?.unread }
  const tabUnread = counts[tab] ?? 0
  const line = (e: InboxEvent) => e.kind === 'results' ? <ResultLine key={e.id} e={e} onOpen={open(e)} />
    : e.kind === 'breakout' ? <BreakoutLine key={e.id} e={e} onOpen={open(e)} /> : <EventLine key={e.id} e={e} onOpen={open(e)} />

  let body: React.ReactNode
  if (!box) body = <p className="p-3 text-[12px] text-muted">Loading…</p>
  else if (!events.length) body = <p className="p-3 text-[12px] text-muted">{onlyUnread ? 'Nothing unread here.' : emptyText(tab, market, high)}
    {!onlyUnread && market !== 'both' && (box.markets?.[market === 'lk' ? 'world' : 'lk'] ?? 0) > 0 && (
      <button className="ml-1 text-amber hover:underline" onClick={() => setMarket(market === 'lk' ? 'world' : 'lk')}>
        {box.markets![market === 'lk' ? 'world' : 'lk']} unread in {MARKET_LABEL[market === 'lk' ? 'world' : 'lk']} →</button>)}</p>
  else if (tab === 'breakouts') body = events.map(line)
  else if (tab === 'market') {
    const d = digest(events)
    body = (
      <>
        <p className="border-t border-line/60 px-2.5 py-1 text-[11px] text-muted" aria-label="Results summary">{digestText(d) || `${d.total} results`}</p>
        {rankResults(events.filter(e => !folds(e))).map(line)}
        <FoldRow items={events.filter(folds)} onOpen={onOpen} />
      </>
    )
  } else {
    body = sections(events).map(s => (
      <SectionBlock key={s.category} label={s.label} unread={s.unread} total={s.events.length + s.folded.length}>
        {s.events.map(line)}
        <FoldRow items={s.folded} onOpen={onOpen} />
      </SectionBlock>
    ))
  }
  return (
    <div>
      <div className="flex flex-wrap items-center gap-1 px-2 py-1" role="tablist" aria-label="Inbox">
        {TABS.map(t => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)}
                  className={`px-2 py-0.5 text-[11px] ${tab === t.id ? (t.id === 'breakouts' ? 'bg-brk-up font-semibold text-black' : 'bg-amber font-semibold text-black')
                    : t.id === 'breakouts' ? 'text-brk-up hover:text-fg' : 'text-muted hover:text-fg'}`}>
            {t.label}{counts[t.id] ? <span className={`ml-1 ${tab === t.id ? '' : t.id === 'breakouts' ? 'text-brk-up' : 'text-amber'}`}>{counts[t.id]}</span> : null}
          </button>
        ))}
        {tabUnread > 0 && <button className="ml-auto text-[11px] text-amber hover:underline" onClick={() => api.markRead(undefined, tab, market, high)}>Mark these read</button>}
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-line/60 px-2 py-1">
        <span className="flex border border-line" role="radiogroup" aria-label="Which stocks">
          {(['lk', 'world', 'both'] as InboxMarket[]).map(m => {
            const n = box?.markets?.[m] ?? 0
            return (
              <button key={m} role="radio" aria-checked={market === m} onClick={() => setMarket(m)} title={MARKET_HINT[m]}
                      className={`border-l border-line px-2 py-0.5 text-[11px] first:border-l-0 ${market === m ? 'bg-panel-3 font-semibold text-fg' : 'text-muted hover:text-fg'}`}>
                {m === 'world' ? '🌍 ' : ''}{MARKET_LABEL[m]}{n ? <span className={`ml-1 ${m === 'world' ? 'text-blue' : 'text-amber'}`}>{n}</span> : null}
              </button>
            )
          })}
        </span>
        <button role="switch" aria-checked={high} onClick={() => setHigh(!high)}
                title="Only what needs attention: high-priority breakouts, stops and targets hit, position reviews, verdict changes and your own price rules"
                className={`border px-2 py-0.5 text-[11px] ${high ? 'border-amber bg-amber font-semibold text-black' : 'border-line text-muted hover:text-fg'}`}>
          ⚑ High priority{!high && box?.unread_high ? <span className="ml-1 text-amber">{box.unread_high}</span> : null}
        </button>
      </div>
      <div className="overflow-y-auto" style={{ maxHeight }}>{body}</div>
    </div>
  )
}

/** The bell in the header: unread alerts about your own stocks, and the inbox in a small panel. */
export function Bell() {
  const nav = useNavigate()
  const { market, high } = useInboxFilter()
  const { box } = useInbox(20, 'mine', market, high)  // the badge, and browser pop-ups: your own stocks, in the market you chose
  const worldWaiting = market === 'lk' ? box?.markets?.world ?? 0 : 0
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const close = useCallback(() => setOpen(false), [])
  useDismiss(ref, open, close)
  const n = box?.unread_mine ?? 0
  const others = box?.unread_market ?? 0
  const brk = box?.unread_breakouts ?? 0                      // unread breakouts turn the badge to the breakout colour
  return (
    <div className="relative" ref={ref}>
      <button className="relative flex items-center px-1 text-fg hover:text-amber" onClick={() => setOpen(o => !o)}
              aria-label={`Alerts: ${n ? `${n} unread about your stocks` : 'nothing new about your stocks'}${others ? `, ${others} market results` : ''}`} aria-expanded={open}
              title={others ? `${n} about your stocks · ${others} market results` : 'Alerts inbox'}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" /><path d="M13.7 21a2 2 0 0 1-3.4 0" />
        </svg>
        {n > 0 && <span className={`absolute -right-1.5 -top-1.5 min-w-[15px] px-1 text-center text-[10px] font-bold leading-[15px] text-black ${brk > 0 ? 'animate-pulse bg-brk-up' : 'bg-amber'}`}
                        title={brk > 0 ? `${brk} breakout alert${brk > 1 ? 's' : ''} unread` : undefined}>{n > 99 ? '99+' : n}</span>}
        {n === 0 && others > 0 && <span className="absolute -right-0.5 -top-0.5 h-1.5 w-1.5 rounded-full bg-muted" aria-hidden="true" />}
        {worldWaiting > 0 && <span className="absolute -bottom-1 -right-1.5 text-[9px] leading-none" title={`${worldWaiting} world (GLB) alert${worldWaiting > 1 ? 's' : ''} waiting`}
                                   aria-hidden="true">🌍</span>}
      </button>
      {open && (
        <div className="absolute right-0 top-full z-40 mt-1.5 w-[min(92vw,400px)] border border-amber/60 bg-panel shadow-lg" role="dialog" aria-label="Alerts">
          <div className="flex items-center gap-2 bg-panel-2 px-2.5 py-1 text-[11px]">
            <b className="uppercase tracking-wide text-amber">Alerts</b>
            <span className="text-muted">{n ? `${n} new about your ${market === 'lk' ? 'Sri Lankan ' : market === 'world' ? 'world ' : ''}stocks` : `nothing new${market === 'lk' ? ' in Sri Lanka' : market === 'world' ? ' in world stocks' : ''}`}
              {worldWaiting > 0 && <span className="text-blue"> · 🌍 {worldWaiting} world</span>}</span>
          </div>
          <InboxView limit={80} onOpen={() => setOpen(false)} />
          <button className="w-full border-t border-line bg-panel-2 px-2.5 py-1.5 text-left text-[11px] font-semibold uppercase tracking-wide text-amber hover:bg-panel-3" onClick={() => { setOpen(false); nav('/alerts') }}>
            Open ALRT &lt;GO&gt; · manage alerts →
          </button>
        </div>
      )}
    </div>
  )
}
