// Settings of one of your drawings (⚙ Edit, or double-click it): name, colour, width, dash, extend, price tag, label,
// exact prices, the timeframes it shows on, Fibonacci levels, lock / hide, and alerts on it (checked by the server).
import { useEffect, useRef, useState } from 'react'
import { api, type AlertRule } from '../api'
import {
  DRAW_COLORS, FIBEXT_LEVELS, FIB_CHOICES, FIB_LEVELS, KIND_LABEL, LINE_KINDS, alertConds, tidy,
  type DrawDash, type DrawStyle, type DrawTfs, type Drawing,
} from '../chart/drawGeom'
import { useDismiss } from '../useDismiss'

const POINT_NAMES: Record<string, [string, string, string]> = {
  long: ['Entry', 'Stop', 'Target'], short: ['Entry', 'Stop', 'Target'],
  fibext: ['Start', 'End', 'Pullback'], channel: ['Point 1', 'Point 2', 'Width'], pitchfork: ['Pivot', 'High', 'Low'],
}

export default function DrawingSettings({ d, symbol, rules, onChange, onClose, onAlertsChanged, canAlert, closeOnly = false }: {
  d: Drawing; symbol: string; rules: AlertRule[]; canAlert: boolean
  onChange: (patch: Partial<Drawing>) => void; onClose: () => void; onAlertsChanged: () => void
  /** Indices, currencies and commodities are checked once a day, after the evening top-up. */
  closeOnly?: boolean
}) {
  const ref = useRef<HTMLDivElement>(null)
  useDismiss(ref, true, onClose)
  const st: DrawStyle = d.style ?? {}
  const setStyle = (p: Partial<DrawStyle>) => onChange({ style: { ...st, ...p } })
  const isLine = LINE_KINDS.includes(d.kind) || d.kind === 'hline' || d.kind === 'hray'
  const conds = alertConds(d.kind)
  const [cond, setCond] = useState(conds[0]?.id ?? '')
  const [on, setOn] = useState<'close' | 'live'>('close')
  const [once, setOnce] = useState(true)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { setCond(alertConds(d.kind)[0]?.id ?? '') }, [d.kind])
  const names = POINT_NAMES[d.kind] ?? ['Point 1', 'Point 2', 'Point 3']
  const points = (['p1', 'p2', 'p3'] as const).filter(k => d[k])
  const levels = d.levels ?? (d.kind === 'fibext' ? FIBEXT_LEVELS : FIB_LEVELS)

  const addAlert = async () => {
    setBusy(true); setErr(null)
    try {
      const label = d.name?.trim() || KIND_LABEL[d.kind].toLowerCase()
      await api.addAlert({ symbol, kind: 'drawing', params: { drawing: d.id, cond, on, label }, once })
      onAlertsChanged()
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) } finally { setBusy(false) }
  }

  return (
    <div ref={ref} role="dialog" aria-label={`${KIND_LABEL[d.kind]} settings`}
         className="absolute left-2 top-2 z-40 max-h-[calc(100%-16px)] w-[min(92vw,330px)] overflow-y-auto border border-amber/60 bg-panel p-2 text-[12px] shadow-xl">
      <div className="mb-1.5 flex items-center justify-between">
        <b className="text-amber">{KIND_LABEL[d.kind]}</b>
        <button className="text-muted hover:text-fg" onClick={onClose} aria-label="Close the settings">✕</button>
      </div>
      <label className="mb-1.5 flex items-center gap-1.5">
        <span className="w-16 text-muted">Name</span>
        <input className="input min-w-0 flex-1 !py-0.5" value={d.name ?? ''} maxLength={40} placeholder={KIND_LABEL[d.kind]}
               onChange={e => onChange({ name: e.target.value })} />
      </label>
      <div className="mb-1.5 flex items-center gap-1.5">
        <span className="w-16 text-muted">Colour</span>
        <span className="flex gap-1" role="radiogroup" aria-label="Colour">
          {DRAW_COLORS.map(c => <button key={c} role="radio" aria-checked={d.color === c} aria-label={`Colour ${c}`} onClick={() => onChange({ color: c })}
                                          className={`h-4 w-4 ${d.color === c ? 'outline outline-1 outline-offset-1 outline-fg' : ''}`} style={{ background: c }} />)}
        </span>
      </div>
      {d.kind !== 'text' && (
        <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
          <span className="w-16 text-muted">Line</span>
          <span className="flex" role="radiogroup" aria-label="Line width">
            {([1, 2, 3] as const).map(w => <button key={w} role="radio" aria-checked={(st.width ?? 1) === w} className="btn !px-1.5 !py-0" onClick={() => setStyle({ width: w })}>{w}px</button>)}
          </span>
          <span className="flex" role="radiogroup" aria-label="Line style">
            {(['solid', 'dash', 'dot'] as DrawDash[]).map(k => <button key={k} role="radio" aria-checked={(st.dash ?? 'solid') === k} className="btn !px-1.5 !py-0" onClick={() => setStyle({ dash: k })}>{k}</button>)}
          </span>
        </div>
      )}
      {(LINE_KINDS.includes(d.kind) || d.kind === 'fib' || d.kind === 'fibext') && (
        <div className="mb-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="w-16 text-muted">Extend</span>
          {d.kind !== 'xline' && <label className="flex items-center gap-1"><input type="checkbox" checked={!!st.extendL} onChange={e => setStyle({ extendL: e.target.checked })} />left</label>}
          {d.kind !== 'ray' && d.kind !== 'xline' && <label className="flex items-center gap-1"><input type="checkbox" checked={!!st.extendR} onChange={e => setStyle({ extendR: e.target.checked })} />right</label>}
          {(d.kind === 'ray' || d.kind === 'xline') && <span className="text-muted">{d.kind === 'ray' ? 'always right' : 'always both ways'}</span>}
        </div>
      )}
      {isLine && (
        <>
          {d.kind !== 'hline' && <label className="mb-1.5 flex items-center gap-1.5"><span className="w-16 text-muted">Prices</span>
            <input type="checkbox" checked={!!st.showPrice} onChange={e => setStyle({ showPrice: e.target.checked })} />show the price{d.kind === 'hray' ? ' tag' : 's at its ends'}</label>}
          <label className="mb-1.5 flex items-center gap-1.5">
            <span className="w-16 text-muted">Label</span>
            <input className="input min-w-0 flex-1 !py-0.5" value={st.label ?? ''} maxLength={60} placeholder="text along the line" onChange={e => setStyle({ label: e.target.value })} />
          </label>
        </>
      )}
      {d.kind !== 'vline' && points.length > 0 && (
        <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
          <span className="w-16 text-muted">{points.length > 1 ? 'Prices' : 'Price'}</span>
          {points.map((k, i) => (
            <label key={k} className="flex items-center gap-1">
              {points.length > 1 && <span className="text-muted">{names[i]}</span>}
              <input type="number" step="any" className="input w-20 !py-0.5 num" defaultValue={d[k]!.price} key={`${d.id}-${k}-${d[k]!.price}`}
                     aria-label={`${names[i]} price`}
                     onBlur={e => { const v = parseFloat(e.target.value); if (Number.isFinite(v) && v !== d[k]!.price) onChange({ [k]: { ...d[k]!, price: tidy(v) } }) }}
                     onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur() }} />
            </label>
          ))}
        </div>
      )}
      {(d.kind === 'fib' || d.kind === 'fibext') && (
        <fieldset className="mb-1.5">
          <legend className="text-muted">Levels</legend>
          <div className="flex flex-wrap gap-x-2 gap-y-0.5">
            {FIB_CHOICES.map(l => (
              <label key={l} className="flex items-center gap-1 num">
                <input type="checkbox" checked={levels.includes(l)}
                       onChange={e => onChange({ levels: (e.target.checked ? [...levels, l] : levels.filter(x => x !== l)).sort((a, b) => a - b) })} />
                {+(l * 100).toFixed(1)}%
              </label>
            ))}
          </div>
        </fieldset>
      )}
      <label className="mb-1.5 flex items-center gap-1.5">
        <span className="w-16 text-muted">Shows on</span>
        <select className="input !py-0.5" value={d.tfs ?? 'all'} onChange={e => onChange({ tfs: e.target.value as DrawTfs })}>
          <option value="all">every timeframe</option>
          <option value="daily">daily and weekly only</option>
          <option value="intraday">intraday only (1m to 4h)</option>
        </select>
      </label>
      <div className="mb-2 flex gap-3">
        <label className="flex items-center gap-1"><input type="checkbox" checked={!!d.locked} onChange={e => onChange({ locked: e.target.checked })} />Lock (can't be moved)</label>
        <label className="flex items-center gap-1"><input type="checkbox" checked={!!d.hidden} onChange={e => onChange({ hidden: e.target.checked })} />Hide</label>
      </div>
      {conds.length > 0 && (
        <section className="border-t border-line pt-1.5" aria-label="Alerts on this drawing">
          <div className="label mb-1">🔔 Alerts</div>
          {rules.length > 0 && (
            <ul className="mb-1.5 space-y-0.5">
              {rules.map(r => (
                <li key={r.id} className="flex items-start gap-1">
                  <span className={`flex-1 ${r.active ? '' : 'text-muted line-through'}`}>{r.text}{r.once ? ' (once)' : ''}</span>
                  <button className="text-muted hover:text-bear" aria-label="Delete this alert"
                          onClick={() => api.deleteAlert(r.id).then(onAlertsChanged).catch(() => {})}>✕</button>
                </li>
              ))}
            </ul>
          )}
          {canAlert ? (
            <div className="space-y-1">
              <select className="input w-full !py-0.5" value={cond} onChange={e => setCond(e.target.value)} aria-label="When to alert">
                {conds.map(c => <option key={c.id} value={c.id}>{c.label}</option>)}
              </select>
              {closeOnly ? (
                <p className="text-[11px] text-muted">Checked on the daily close, after the evening update.</p>
              ) : (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <label className="flex items-center gap-1"><input type="radio" name="alert-on" checked={on === 'close'} onChange={() => setOn('close')} />on the daily close</label>
                  <label className="flex items-center gap-1"><input type="radio" name="alert-on" checked={on === 'live'} onChange={() => setOn('live')} />as soon as the price does</label>
                </div>
              )}
              <div className="flex items-center justify-between">
                <label className="flex items-center gap-1"><input type="checkbox" checked={once} onChange={e => setOnce(e.target.checked)} />once, then switch off</label>
                <button className="btn btn-primary !py-0" disabled={busy || !cond} onClick={addAlert}>Add alert</button>
              </div>
              <p className="text-[11px] text-muted">The alert follows the drawing: move it and the alert moves too. Inbox and Telegram, like your other alerts.</p>
              {err && <p className="text-[11px] text-warn">{err}</p>}
            </div>
          ) : <p className="text-[11px] text-muted">Alerts work on Sri Lankan stocks.</p>}
        </section>
      )}
    </div>
  )
}
