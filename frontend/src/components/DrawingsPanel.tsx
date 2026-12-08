// The list of your drawings in the set shown on a stock's chart: select (and scroll to) one, rename it, hide / show,
// lock, see which have alerts, open its settings, delete.
import { useRef } from 'react'
import { KIND_ICON, KIND_LABEL, keyPrice, type Drawing } from '../chart/drawGeom'
import { useDismiss } from '../useDismiss'

export default function DrawingsPanel({ drawings, setName, selected, alerted, onSelect, onUpdate, onRemove, onEdit, onClose }: {
  drawings: Drawing[]; setName: string; selected: string | null; alerted: Set<string>
  onSelect: (d: Drawing) => void; onUpdate: (id: string, patch: Partial<Drawing>) => void; onRemove: (id: string) => void
  onEdit: (id: string) => void; onClose: () => void
}) {
  const ref = useRef<HTMLElement>(null)
  useDismiss(ref, true, onClose)
  const list = [...drawings].reverse()                     // newest first
  return (
    <aside ref={ref} aria-label="Your drawings"
           className="fixed right-0 top-0 z-50 flex h-full w-[min(100vw,360px)] flex-col border-l border-amber/60 bg-panel text-[12px] shadow-2xl">
      <header className="flex items-center justify-between border-b border-line px-3 py-2">
        <div><b className="text-amber">Drawings</b> <span className="text-muted">· set “{setName}” · {drawings.length}</span></div>
        <button className="text-muted hover:text-fg" onClick={onClose} aria-label="Close the list">✕</button>
      </header>
      {list.length === 0 ? (
        <p className="p-3 text-muted">No drawings in this set yet. Pick a tool in 8) Draw and click on the chart.</p>
      ) : (
        <ul className="flex-1 overflow-y-auto">
          {list.map(d => (
            <li key={d.id} className={`flex items-center gap-1.5 border-b border-line/60 px-2 py-1 ${d.id === selected ? 'bg-amber/10' : ''} ${d.hidden ? 'opacity-50' : ''}`}>
              <span className="w-6 shrink-0 text-center" style={{ color: d.color }} aria-hidden="true">{KIND_ICON[d.kind]}</span>
              <button className="min-w-0 flex-1 text-left" onClick={() => onSelect(d)} title="Select it and scroll the chart to it">
                <span className="block truncate text-fg">{d.name || (d.kind === 'text' ? d.text : KIND_LABEL[d.kind])}</span>
                <span className="block truncate text-[11px] text-muted num">{keyPrice(d)} · {d.p1.time.slice(0, 16)}{d.tfs && d.tfs !== 'all' ? ` · ${d.tfs} only` : ''}</span>
              </button>
              {alerted.has(d.id) && <span title="Has an alert" aria-label="Has an alert">🔔</span>}
              <button className="px-0.5 text-muted hover:text-fg" aria-pressed={!d.hidden} onClick={() => onUpdate(d.id, { hidden: !d.hidden })}
                      title={d.hidden ? 'Show it' : 'Hide it'} aria-label={d.hidden ? 'Show' : 'Hide'}>{d.hidden ? '◌' : '◉'}</button>
              <button className={`px-0.5 ${d.locked ? 'text-amber' : 'text-muted hover:text-fg'}`} aria-pressed={!!d.locked} onClick={() => onUpdate(d.id, { locked: !d.locked })}
                      title={d.locked ? 'Unlock' : 'Lock (it can\'t be moved by accident)'} aria-label={d.locked ? 'Unlock' : 'Lock'}>{d.locked ? '🔒' : '🔓'}</button>
              <button className="px-0.5 text-muted hover:text-fg" onClick={() => onEdit(d.id)} title="Settings" aria-label="Settings">⚙</button>
              <button className="px-0.5 text-muted hover:text-bear" onClick={() => { if (!alerted.has(d.id) || confirm('This drawing has an alert; delete both?')) onRemove(d.id) }}
                      title="Delete" aria-label="Delete">✕</button>
            </li>
          ))}
        </ul>
      )}
      <p className="border-t border-line px-3 py-2 text-[11px] text-muted">Each stock can keep up to 10 named sets (Set ▾ in the toolbar). “Mine only” (O) shows just your drawings.</p>
    </aside>
  )
}
