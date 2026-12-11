// The menu bar under the command line: F1, the pinned functions, then one drop-down per area (Bloomberg groups its
// functions the same way). On a phone a MENU button opens every group as one sheet. The drop-downs are fixed-position
// so the sideways-scrolling bar never clips them.
import { useCallback, useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { GROUPS, PINNED, groupOf, type MenuGroup, type MenuItem } from '../menu'
import { GO_LETTER_OF } from '../shortcuts'
import { useDismiss } from '../useDismiss'
import { useHScroll } from '../useHScroll'

const KEY_BADGE = 'bg-menu px-1 text-white'

function hintOf(it: MenuItem): string {
  const g = GO_LETTER_OF(it.to)
  return [it.key, g ? `G then ${g.toUpperCase()}` : null, `${it.code} <GO>`].filter(Boolean).join(' · ')
}

/** Arrow keys move between the items of an open menu; Home / End jump to the ends. */
function moveFocus(e: ReactKeyboardEvent<HTMLElement>) {
  const items = [...e.currentTarget.querySelectorAll<HTMLElement>('[role="menuitem"]')]
  if (!items.length) return
  const i = items.indexOf(document.activeElement as HTMLElement)
  const to = e.key === 'ArrowDown' ? (i + 1) % items.length : e.key === 'ArrowUp' ? (i - 1 + items.length) % items.length
    : e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1 : null
  if (to == null) return
  e.preventDefault()
  items[to].focus()
}

function Items({ g, onPick }: { g: MenuGroup; onPick: () => void }) {
  return (
    <>
      {g.items.map(it => (
        <NavLink key={it.code} to={it.to} role="menuitem" onClick={onPick} title={hintOf(it)}
                 className={({ isActive }) => `flex items-baseline gap-2 px-2 py-1 text-[12px] outline-none focus:bg-panel-3 ${isActive ? 'bg-amber text-black' : 'text-fg hover:bg-panel-3'}`}>
          {({ isActive }) => <>
            <b className={`w-11 shrink-0 ${isActive ? '' : 'text-amber'}`}>{it.code}</b>
            <span className="shrink-0">{it.label}</span>
            {it.text && <span className={`min-w-0 flex-1 truncate text-[11px] ${isActive ? '' : 'text-muted'}`}>{it.text}</span>}
            {it.key && <span className={`ml-auto shrink-0 text-[10px] ${KEY_BADGE}`}>{it.key}</span>}
          </>}
        </NavLink>
      ))}
    </>
  )
}

export default function MenuBar({ onHelp }: { onHelp: () => void }) {
  const loc = useLocation()
  const [open, setOpen] = useState<string | null>(null)                 // a group id, or 'all' (the phone sheet)
  const [at, setAt] = useState<{ left: number; top: number }>({ left: 0, top: 0 })
  const wrap = useRef<HTMLElement | null>(null)
  const menuRef = useRef<HTMLDivElement | null>(null)
  const opener = useRef<HTMLButtonElement | null>(null)
  const wheelRef = useHScroll<HTMLDivElement>()
  const close = useCallback(() => setOpen(null), [])
  useDismiss(wrap, open != null, close)
  const active = groupOf(loc.pathname)

  useEffect(() => { setOpen(null) }, [loc.pathname, loc.search])        // a pick (or any navigation) closes the menu
  useEffect(() => {
    if (!open) return
    const shut = () => setOpen(null)
    window.addEventListener('resize', shut)
    return () => window.removeEventListener('resize', shut)
  }, [open])
  // focus the first item when a menu opens from the keyboard or a click, so the arrows work straight away
  useEffect(() => { if (open) menuRef.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus({ preventScroll: true }) }, [open])

  const toggle = (id: string, btn: HTMLButtonElement) => {
    if (open === id) { setOpen(null); return }
    const r = btn.getBoundingClientRect()
    opener.current = btn
    setAt({ left: id === 'all' ? 0 : Math.max(4, Math.min(r.left, window.innerWidth - 404)), top: r.bottom + 2 })
    setOpen(id)
  }
  const onMenuKey = (e: ReactKeyboardEvent<HTMLElement>) => {
    if (e.key === 'Escape') { e.preventDefault(); setOpen(null); opener.current?.focus() }
    else moveFocus(e)
  }

  const pinned = ({ isActive }: { isActive: boolean }) =>
    `flex shrink-0 items-center gap-1 px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide ${isActive ? 'bg-amber text-black' : 'text-fg hover:bg-panel-3'}`
  const groupBtn = (on: boolean, lit: boolean) =>
    `flex shrink-0 items-center gap-1 px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide ${on ? 'bg-panel-3 text-amber' : lit ? 'border-b-2 border-amber text-amber' : 'text-fg hover:bg-panel-3'}`
  const openGroup = GROUPS.find(g => g.id === open)

  return (
    <nav ref={wrap} className="border-t border-line bg-panel" aria-label="Functions">
      <div ref={wheelRef} className="scroll-thin mx-auto flex max-w-[1700px] items-center gap-1 overflow-x-auto px-3 py-1">
        <button className="flex shrink-0 items-center gap-1 px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide text-fg hover:bg-panel-3" onClick={onHelp} title="F1 · or press ?">
          <span className={KEY_BADGE}>F1</span>HELP
        </button>
        <button className={`${groupBtn(open === 'all', false)} sm:hidden`} aria-haspopup="menu" aria-expanded={open === 'all'}
                onClick={e => toggle('all', e.currentTarget)} title="Every function, by group">☰ MENU</button>
        {PINNED.map(it => (
          <NavLink key={it.code} to={it.to} end={it.to === '/'} className={pinned} title={hintOf(it)}>
            {it.key && <span className={KEY_BADGE}>{it.key}</span>}{it.label}
          </NavLink>
        ))}
        <span className="mx-1 hidden h-4 w-px shrink-0 bg-line sm:block" aria-hidden />
        {GROUPS.map(g => (
          <button key={g.id} className={`${groupBtn(open === g.id, active?.id === g.id)} hidden sm:flex`} aria-haspopup="menu" aria-expanded={open === g.id}
                  onClick={e => toggle(g.id, e.currentTarget)}
                  onKeyDown={e => { if (e.key === 'ArrowDown' && open !== g.id) { e.preventDefault(); toggle(g.id, e.currentTarget) } }}>
            {g.label}<span aria-hidden className="text-[9px]">▾</span>
          </button>
        ))}
        <span className="ml-auto hidden shrink-0 pl-3 text-[11px] text-muted lg:inline">type <b className="text-yellow">/</b> for the command line · <b className="text-yellow">↑</b> recalls · <b className="text-yellow">HELP &lt;GO&gt;</b></span>
      </div>
      {openGroup && (
        <div ref={menuRef} role="menu" aria-label={openGroup.label} onKeyDown={onMenuKey}
             style={{ left: at.left, top: at.top }} className="fixed z-50 w-[400px] max-w-[96vw] border border-amber/60 bg-black py-1 shadow-2xl">
          <Items g={openGroup} onPick={close} />
        </div>
      )}
      {open === 'all' && (
        <div ref={menuRef} role="menu" aria-label="All functions" onKeyDown={onMenuKey}
             style={{ top: at.top }} className="fixed inset-x-0 z-50 max-h-[75vh] overflow-y-auto border-y border-amber/60 bg-black py-1 shadow-2xl">
          {GROUPS.map(g => (
            <div key={g.id} className="mb-1">
              <div className={`px-2 pt-1 text-[10px] font-semibold uppercase tracking-wider ${active?.id === g.id ? 'text-amber' : 'text-muted'}`}>{g.label}</div>
              <Items g={g} onPick={close} />
            </div>
          ))}
        </div>
      )}
    </nav>
  )
}
