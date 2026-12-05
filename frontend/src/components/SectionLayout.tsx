// A page of sections the user can arrange (the Fundamentals tab, 4 Dec 2026): drag a section by the handle on its title
// bar (or use its ▲ ▼ arrows), fold it to its title, jump to it from the bar at the top, and choose one or two columns.
// The arrangement is saved for the account (preferences API) and applies to every stock.
import { createContext, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api } from '../api'
import { mergeOrder, moveTo, swap } from './sectionOrder'

export interface SectionDef { id: string; title: string; wide?: boolean; node: ReactNode; show?: boolean }
export interface Layout { order: string[]; collapsed: string[]; cols: 1 | 2 }

/** What a section's title bar shows when it sits in an arranged page (read by <Section>). */
export interface SectionChrome {
  id: string; collapsed: boolean; first: boolean; last: boolean
  toggle: () => void; move: (by: -1 | 1) => void; dragStart: (e: React.DragEvent) => void; dragEnd: () => void
}
export const SectionChromeCtx = createContext<SectionChrome | null>(null)

const cache = new Map<string, Layout | null>()        // the last layout seen, so switching stocks doesn't wait on the server

function useLayout(key: string, defaults: string[]) {
  const [saved, setSaved] = useState<Layout | null>(() => cache.get(key) ?? null)
  const [loaded, setLoaded] = useState(cache.has(key))
  const timer = useRef<number | undefined>(undefined)
  const touched = useRef(false)                        // a change made here wins over a slow answer from the server
  const cur = useRef(saved)
  cur.current = saved
  useEffect(() => {
    let live = true
    const done = () => { if (live) setLoaded(true) }
    const t = window.setTimeout(done, 3000)            // the server is slow: show the sections anyway
    api.getPref<Layout>(key).then(x => {
      if (!touched.current) { cache.set(key, x ?? null); if (live) setSaved(x ?? null) }
      done()
    }).catch(done)
    return () => { live = false; window.clearTimeout(t) }
  }, [key])
  const layout: Layout = useMemo(() => ({ order: mergeOrder(saved?.order, defaults), collapsed: saved?.collapsed ?? [], cols: saved?.cols === 1 ? 1 : 2 }),
    [saved, defaults])
  const save = useCallback((v: Layout, now = false) => {
    touched.current = true
    cache.set(key, v)
    setSaved(v)
    window.clearTimeout(timer.current)
    if (now) api.putPref(key, v).catch(() => {})
    else timer.current = window.setTimeout(() => { api.putPref(key, v).catch(() => {}) }, 400)
  }, [key])
  const set = useCallback((next: Partial<Layout>) => {
    const prev = cur.current
    save({ order: next.order ?? mergeOrder(prev?.order, defaults), collapsed: next.collapsed ?? prev?.collapsed ?? [], cols: next.cols ?? prev?.cols ?? 2 })
  }, [save, defaults])
  const reset = useCallback(() => save({ order: defaults, collapsed: [], cols: 2 }, true), [save, defaults])
  return { layout, set, reset, loaded }
}

/** The arranged page: a jump bar at the top, then the sections in the saved order. */
export function ArrangedSections({ prefKey, sections, label }: { prefKey: string; sections: SectionDef[]; label: string }) {
  const shown = sections.filter(s => s.show !== false)
  const defaults = useMemo(() => sections.map(s => s.id), [sections.map(s => s.id).join('|')])   // eslint-disable-line react-hooks/exhaustive-deps
  const { layout, set, reset, loaded } = useLayout(prefKey, defaults)
  const [dragging, setDragging] = useState<string | null>(null)
  const [over, setOver] = useState<string | null>(null)
  const [empty, setEmpty] = useState<Set<string>>(new Set())
  const grid = useRef<HTMLDivElement>(null)
  const dragRef = useRef<string | null>(null)        // the section being dragged, at once (state lags fast drag events)
  const bar = useRef<HTMLElement>(null)
  // the app's own header sticks to the top: the jump bar sticks just under it, and a jump lands below both
  const [headH, setHeadH] = useState(0)
  useEffect(() => {
    const h = document.querySelector<HTMLElement>('header.sticky') ?? document.querySelector('header')
    if (!h) return
    const ro = new ResizeObserver(() => setHeadH(h.getBoundingClientRect().height))
    ro.observe(h)
    return () => ro.disconnect()
  }, [])
  const byId = new Map(shown.map(s => [s.id, s]))
  const order = layout.order.filter(id => byId.has(id))
  const collapsed = new Set(layout.collapsed)

  // a card that has nothing to show (e.g. no director dealings) renders nothing: leave it out of the jump bar too
  useEffect(() => {
    const el = grid.current
    if (!el) return
    const check = () => {
      const now = new Set([...el.querySelectorAll<HTMLElement>('[data-section]')].filter(x => !x.childElementCount).map(x => x.dataset.section!))
      setEmpty(prev => (prev.size === now.size && [...now].every(x => prev.has(x)) ? prev : now))
    }
    check()
    const mo = new MutationObserver(check)
    mo.observe(el, { childList: true, subtree: true })
    return () => mo.disconnect()
  }, [loaded])

  const toggle = (id: string) => set({ collapsed: collapsed.has(id) ? layout.collapsed.filter(x => x !== id) : [...layout.collapsed, id] })
  const jump = (id: string) => {
    if (collapsed.has(id)) toggle(id)
    window.setTimeout(() => {
      const el = document.getElementById(`sec-${prefKey}-${id}`)
      if (!el) return
      const off = headH + (bar.current?.getBoundingClientRect().height ?? 0) + 8
      window.scrollTo({ top: window.scrollY + el.getBoundingClientRect().top - off, behavior: 'smooth' })
    }, 30)
  }
  const visibleOrder = order.filter(id => !empty.has(id))
  // wait for the saved arrangement (at most 3 s) rather than drawing the default order and then jumping
  if (!loaded) return <p className="p-3 text-[12px] text-muted">Arranging the sections…</p>
  return (
    <>
      <nav ref={bar} className="card scroll-thin sticky z-20 flex items-center gap-1 overflow-x-auto px-2 py-1.5 sm:flex-wrap sm:overflow-visible" style={{ top: headH }}
           aria-label={`${label}: jump to a section`}>
        <span className="label shrink-0 pr-1">Go to</span>
        {visibleOrder.map(id => (
          <button key={id} className="btn shrink-0 !px-2 !py-0.5 text-[11px]" onClick={() => jump(id)} title={collapsed.has(id) ? 'Folded: opens it and jumps there' : 'Jump there'}>
            {collapsed.has(id) ? '▸ ' : ''}{byId.get(id)!.title}
          </button>
        ))}
        <span className="ml-auto flex shrink-0 items-center gap-1 text-[11px]">
          <span className="hidden text-muted xl:inline">Drag a section by ⠿ to move it ·</span>
          <span className="hidden lg:flex" role="radiogroup" aria-label="Columns">
            {([2, 1] as const).map(n => (
              <button key={n} role="radio" aria-checked={layout.cols === n} className="btn !px-2 !py-0.5" onClick={() => set({ cols: n })}
                      title={n === 2 ? 'Two columns on a wide screen' : 'One column, full width'}>{n === 2 ? 'Two columns' : 'One column'}</button>
            ))}
          </span>
          <button className="btn !px-2 !py-0.5" onClick={reset} title="Back to the original order, nothing folded, two columns">Reset</button>
        </span>
      </nav>
      <div ref={grid} className={`grid gap-4 [&>*]:min-w-0 ${layout.cols === 2 ? 'lg:grid-cols-2' : 'grid-cols-1'}`}>
        {order.map((id, i) => {
          const s = byId.get(id)!
          const chrome: SectionChrome = {
            id, collapsed: collapsed.has(id), first: i === 0, last: i === order.length - 1,
            toggle: () => toggle(id),
            // swap with the neighbour on the page: sections this stock doesn't show keep their place for the others
            move: by => { const nb = order[i + by]; if (nb) set({ order: swap(layout.order, id, nb) }) },
            dragStart: e => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', id); dragRef.current = id; setDragging(id) },
            dragEnd: () => { dragRef.current = null; setDragging(null); setOver(null) },
          }
          return (
            <div key={id} id={`sec-${prefKey}-${id}`} data-section={id}
                 className={`empty:hidden ${s.wide && layout.cols === 2 ? 'lg:col-span-2' : ''} ${over === id && dragging && dragging !== id ? 'outline outline-2 outline-amber' : ''} ${dragging === id ? 'opacity-50' : ''}`}
                 onDragOver={e => { if (dragRef.current) { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; if (over !== id) setOver(id) } }}
                 onDragLeave={() => { if (over === id) setOver(null) }}
                 onDrop={e => { e.preventDefault(); const from = dragRef.current ?? e.dataTransfer.getData('text/plain'); if (from) set({ order: moveTo(layout.order, from, id) }); dragRef.current = null; setDragging(null); setOver(null) }}>
              <SectionChromeCtx.Provider value={chrome}>{s.node}</SectionChromeCtx.Provider>
            </div>
          )
        })}
      </div>
    </>
  )
}
