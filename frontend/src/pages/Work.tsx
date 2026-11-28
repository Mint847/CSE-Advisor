// WORK (F7): several panels on one screen, resizable. Panels linked to group A (amber) or B (blue) follow that group's
// ticker; picking a stock in a linked watchlist / positions / dividends panel moves the group. Layouts are saved per
// account; three presets (Trading, Research, Macro). On a phone the panels become tabs.
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Panel, PanelGroup, PanelResizeHandle } from 'react-resizable-panels'
import { api, ticker } from '../api'
import { ErrorBox, Spinner } from '../components/ui'
import { useHScroll } from '../useHScroll'
import { addCell, addRow, normalize, pick, preset, PRESETS, removeCell, setCellSizes, setLink, setRowSizes, setTicker, setWidget, symbolOf,
  WIDGET_IDS, WIDGETS, type Cell, type Layout, type Link, type Saved } from '../work/layout'
import { WidgetBody } from '../work/widgets'

const PREF = 'workspace'
const LINK_CLS: Record<'A' | 'B', string> = { A: 'border-amber text-amber', B: 'border-[#2f8fd6] text-[#2f8fd6]' }

function useWide(): boolean {
  const q = '(min-width: 900px)'
  const [wide, setWide] = useState(() => window.matchMedia(q).matches)
  useEffect(() => { const m = window.matchMedia(q); const f = () => setWide(m.matches); m.addEventListener('change', f); return () => m.removeEventListener('change', f) }, [])
  return wide
}

function TickerBox({ link, value, onSet }: { link: 'A' | 'B'; value: string; onSet: (s: string) => void }) {
  const [v, setV] = useState(ticker(value))
  useEffect(() => setV(ticker(value)), [value])
  return (
    <form className={`flex items-center border ${LINK_CLS[link]}`} onSubmit={e => { e.preventDefault(); if (v.trim()) onSet(v) }}>
      <span className="px-1.5 text-[11px] font-semibold">{link}</span>
      <input className="w-24 bg-transparent px-1 py-0.5 text-[12px] uppercase text-fg outline-none" value={v} onChange={e => setV(e.target.value)} onBlur={() => v.trim() && v !== ticker(value) && onSet(v)}
             aria-label={`Group ${link} ticker`} />
    </form>
  )
}

function PanelBox({ c, lay, edit, onChange }: { c: Cell; lay: Layout; edit: boolean; onChange: (l: Layout) => void }) {
  const sym = symbolOf(lay, c)
  const meta = WIDGETS[c.w]
  return (
    <section className="flex h-full min-h-0 flex-col border border-line bg-panel" aria-label={meta.label}>
      <header className="flex shrink-0 items-center gap-1.5 border-b border-line bg-panel-2 px-1.5 py-0.5 text-[11px]">
        {edit ? <select className="input !py-0 text-[11px]" value={c.w} aria-label="Widget" onChange={e => onChange(setWidget(lay, c.id, e.target.value as Cell['w']))}>
          {WIDGET_IDS.map(w => <option key={w} value={w}>{WIDGETS[w].label}</option>)}</select>
          : <b className="truncate uppercase tracking-wide text-amber">{meta.label}</b>}
        {(meta.ticker || meta.picks) && <span className="truncate text-muted">{meta.ticker ? ticker(sym) : ''}</span>}
        <span className="ml-auto flex shrink-0 gap-0.5" role="radiogroup" aria-label="Link group">
          {(['A', 'B', null] as Link[]).map(k => (
            <button key={String(k)} role="radio" aria-checked={c.link === k} title={k ? `Follow group ${k}` : 'Its own ticker'}
                    className={`h-4 w-4 border text-[9px] leading-none ${c.link === k ? (k ? LINK_CLS[k] + ' bg-panel-3' : 'border-fg text-fg') : 'border-line text-muted'}`}
                    onClick={() => onChange(setLink(lay, c.id, k))}>{k ?? '·'}</button>))}
        </span>
        {edit && <button className="text-muted hover:text-bear" aria-label="Remove panel" onClick={() => onChange(removeCell(lay, c.id))}>✕</button>}
      </header>
      <div className="scroll-thin min-h-0 flex-1 overflow-auto">
        <WidgetBody w={c.w} symbol={sym} onPick={s => onChange(pick(lay, c, s))} />
      </div>
    </section>
  )
}

export default function Work() {
  const [saved, setSaved] = useState<Saved | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [edit, setEdit] = useState(false)
  const [tab, setTab] = useState(0)
  const wide = useWide()
  const panelTabs = useHScroll<HTMLDivElement>()
  const timer = useRef<number | null>(null)
  useEffect(() => { api.getPref<Saved>(PREF).then(x => setSaved(normalize(x))).catch(e => { setErr(String(e.message ?? e)); setSaved(normalize(null)) }) }, [])
  const persist = useCallback((s: Saved) => {
    setSaved(s)
    if (timer.current) window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => { api.putPref(PREF, s).catch(() => {}) }, 800)
  }, [])
  const lay = saved ? saved.layouts[saved.active] : null
  const update = useCallback((l: Layout) => { if (saved) persist({ ...saved, layouts: { ...saved.layouts, [l.name]: l } }) }, [saved, persist])
  const cells = useMemo(() => lay ? lay.rows.flatMap(r => r.cells) : [], [lay])
  if (!saved || !lay) return <Spinner label="Opening the workspace…" />
  const isPreset = PRESETS.some(p => p.name === lay.name)
  const saveAs = () => {
    const name = window.prompt('Name this layout', isPreset ? `My ${lay.name}` : lay.name)?.trim().slice(0, 40)
    if (name) persist({ active: name, layouts: { ...saved.layouts, [name]: { ...lay, name } } })
  }
  return (
    <div className="flex h-[calc(100dvh-112px)] min-h-[480px] flex-col gap-1 px-2 py-1.5">
      <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
        <h1 className="font-semibold uppercase tracking-wider text-amber">WORK</h1>
        <select className="input !py-0 text-[11px]" aria-label="Layout" value={saved.active} onChange={e => { persist({ ...saved, active: e.target.value }); setTab(0) }}>
          {Object.keys(saved.layouts).map(n => <option key={n} value={n}>{n}</option>)}</select>
        <TickerBox link="A" value={lay.tickers.A} onSet={s => update(setTicker(lay, 'A', s))} />
        <TickerBox link="B" value={lay.tickers.B} onSet={s => update(setTicker(lay, 'B', s))} />
        <button className="btn !py-0 text-[11px]" aria-pressed={edit} onClick={() => setEdit(!edit)}>{edit ? 'Done' : 'Edit'}</button>
        {edit && <>
          {lay.rows.map((r, i) => r.cells.length < 4 && <button key={r.id} className="btn !py-0 text-[11px]" onClick={() => update(addCell(lay, i, 'news'))}>+ panel in row {i + 1}</button>)}
          {lay.rows.length < 4 && <button className="btn !py-0 text-[11px]" onClick={() => update(addRow(lay))}>+ row</button>}
          <button className="btn !py-0 text-[11px]" onClick={saveAs}>Save as…</button>
          {isPreset ? <button className="btn !py-0 text-[11px]" onClick={() => update(preset(lay.name))}>Reset</button>
            : <button className="btn !py-0 text-[11px]" onClick={() => { const { [lay.name]: _gone, ...rest } = saved.layouts; void _gone; persist({ active: 'Trading', layouts: rest }) }}>Delete layout</button>}
        </>}
        <span className="ml-auto hidden text-muted sm:inline">A / B / · on each panel: follow group A, group B, or its own ticker. Drag the borders to resize.</span>
      </div>
      {err && <ErrorBox msg={`Layouts couldn't be loaded (${err}); showing the presets.`} />}
      {wide ? (
        <PanelGroup direction="vertical" className="min-h-0 flex-1" onLayout={s => { if (s.join() !== lay.rowSizes.join()) update(setRowSizes(lay, s)) }}>
          {lay.rows.map((r, i) => (
            <Fragment key={r.id}>
              {i > 0 && <PanelResizeHandle className="h-1 bg-line hover:bg-amber" />}
              <Panel id={r.id} order={i} defaultSize={lay.rowSizes[i]} minSize={12}>
                <PanelGroup direction="horizontal" onLayout={s => { if (s.join() !== r.sizes.join()) update(setCellSizes(lay, r.id, s)) }}>
                  {r.cells.map((c, j) => (
                    <Fragment key={c.id}>
                      {j > 0 && <PanelResizeHandle className="w-1 bg-line hover:bg-amber" />}
                      <Panel id={c.id} order={j} defaultSize={r.sizes[j]} minSize={12}><PanelBox c={c} lay={lay} edit={edit} onChange={update} /></Panel>
                    </Fragment>
                  ))}
                </PanelGroup>
              </Panel>
            </Fragment>
          ))}
        </PanelGroup>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col">
          <div ref={panelTabs} className="scroll-thin flex shrink-0 gap-1 overflow-x-auto pb-1" role="tablist" aria-label="Panels">
            {cells.map((c, i) => <button key={c.id} role="tab" aria-selected={tab === i} className="btn shrink-0 !py-0 text-[11px]" onClick={() => setTab(i)}>{WIDGETS[c.w].label}</button>)}
          </div>
          {cells[Math.min(tab, cells.length - 1)] && <div className="min-h-0 flex-1"><PanelBox c={cells[Math.min(tab, cells.length - 1)]} lay={lay} edit={edit} onChange={update} /></div>}
        </div>
      )}
    </div>
  )
}
