// A search box for picking a stock: type a ticker or part of the company's name; your stocks are listed first, then
// every other CSE-listed company. Arrow keys and Enter, or a tap. Replaces a plain drop-down, which can't be searched.
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import { searchStocks, short, type StockName } from '../portfolio/stockSearch'
import { useDismiss } from '../useDismiss'

let listedCache: Promise<StockName[]> | null = null           // every CSE-listed company: fetched once per visit, when first needed

export default function StockPicker({ value, mine, onPick, className = '', label = 'Stock', autoFocus = false }: {
  value: string; mine: StockName[]; onPick: (s: StockName | null) => void; className?: string; label?: string; autoFocus?: boolean
}) {
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const [hi, setHi] = useState(0)
  const [all, setAll] = useState<StockName[]>([])
  const wrap = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLUListElement>(null)
  const id = useId()
  useDismiss(wrap, open, () => setOpen(false))
  useEffect(() => {
    if (!open || all.length) return
    listedCache ??= api.listed().catch(() => { listedCache = null; return [] })
    listedCache.then(setAll)
  }, [open, all.length])
  const chosen = useMemo(() => mine.find(m => m.symbol === value) ?? all.find(a => a.symbol === value) ?? (value ? { symbol: value, name: '' } : null), [value, mine, all])
  useEffect(() => { if (!value) setQ('') }, [value])           // cleared from outside (after an add): an empty box again
  const hits = useMemo(() => searchStocks(q, mine, all), [q, mine, all])
  useEffect(() => { setHi(0) }, [q])
  useEffect(() => { listRef.current?.querySelector<HTMLElement>(`[data-i="${hi}"]`)?.scrollIntoView({ block: 'nearest' }) }, [hi])
  const pick = (s: StockName) => { onPick(s); setQ(''); setOpen(false) }
  const shown = open ? q : chosen ? `${short(chosen.symbol)}${chosen.name ? ' · ' + chosen.name : ''}` : ''
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(true); setHi(h => Math.min(hits.length - 1, h + 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setHi(h => Math.max(0, h - 1)) }
    else if (e.key === 'Enter' && open) { e.preventDefault(); if (hits[hi]) pick(hits[hi]) }
    else if (e.key === 'Escape') { setOpen(false); input.current?.blur() }
  }
  const firstOther = hits.findIndex(h => !h.mine)
  return (
    <div ref={wrap} className={`relative ${className}`}>
      <input ref={input} className="input w-full" placeholder="Search: ticker or company name" value={shown} autoFocus={autoFocus} autoComplete="off" spellCheck={false}
             role="combobox" aria-expanded={open} aria-controls={id} aria-autocomplete="list" aria-label={label}
             onFocus={() => { setOpen(true); setQ('') }} onChange={e => { setQ(e.target.value); setOpen(true); if (value) onPick(null) }} onKeyDown={onKey} />
      {open && (
        <ul id={id} ref={listRef} role="listbox" className="scroll-thin absolute left-0 right-0 top-full z-40 mt-px max-h-72 overflow-y-auto border border-amber/60 bg-black shadow-2xl">
          {hits.length === 0 && <li className="px-2 py-1.5 text-[12px] text-muted">{q ? (all.length ? 'No listed company matches.' : 'Loading the list of companies…') : 'Type a ticker or a company name.'}</li>}
          {hits.map((h, i) => (
            <li key={h.symbol}>
              {i === 0 && h.mine && <div className="label bg-panel-2 px-2 py-0.5">Your stocks</div>}
              {i === firstOther && <div className="label bg-panel-2 px-2 py-0.5">Other CSE stocks <span className="normal-case text-muted">(added to your list when you add the position)</span></div>}
              <div role="option" aria-selected={i === hi} data-i={i} className={`flex cursor-pointer gap-2 px-2 py-1 text-[12px] ${i === hi ? 'bg-amber text-black' : 'text-fg'}`}
                   onMouseEnter={() => setHi(i)} onMouseDown={e => e.preventDefault()} onClick={() => pick(h)}>
                <b className={`w-16 shrink-0 ${i === hi ? '' : 'text-amber'}`}>{short(h.symbol)}</b><span className="truncate">{h.name}</span>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
