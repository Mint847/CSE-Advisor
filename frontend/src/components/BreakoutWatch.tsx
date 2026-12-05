// The breakout watch strip under a stock's chart: the nearest levels above (breakout / BoS) and below (breakdown), how far
// the price is from each, and what broke lately, in the breakout colours. A switch draws the levels on the chart: it is the
// chart's "Breakout watch" layer (the patterns drawer and Clear chart switch the same thing, 4 Dec 2026).
import { useEffect, useMemo, useState } from 'react'
import { api, fmt, type StockLevels, type WatchLevel } from '../api'
import { brkLook, rvolText } from '../alerts/breakoutStyle'

function LevelChip({ l }: { l: WatchLevel }) {
  const up = l.dir === 'up'
  const color = up ? 'var(--brk-up)' : 'var(--brk-down)'
  const tag = l.kind === 'bos' ? 'BoS' : l.kind === 'choch' ? 'CHoCH' : null
  const tf = l.tf === '1W' ? 'weekly ' : l.tf && l.tf !== '1D' ? `${l.tf} ` : ''
  return (
    <span className="inline-flex shrink-0 items-center gap-1 border px-1.5 py-0.5 text-[11px]" style={{ borderColor: color }}
          title={[l.name, ...(l.also ?? [])].join(' · ') + (l.target ? ` · target ${fmt(l.target, 2)}` : '')}>
      <b style={{ color }}>{up ? '▲' : '▼'} {fmt(l.price, 2)}</b>
      <span className="text-muted">{tag ? `${tf}${tag}` : l.scenario === 'pattern' ? l.name.split(' ').slice(0, 3).join(' ') : l.kind.replace(/_/g, ' ')}</span>
      {l.distance_pct != null && <span className="num text-muted">{l.distance_pct >= 0 ? '+' : ''}{l.distance_pct.toFixed(1)}%{l.distance_atr != null ? ` · ${l.distance_atr.toFixed(1)} ATR` : ''}</span>}
    </span>
  )
}

export default function BreakoutWatch({ symbol, onLevels, on, onToggle }: { symbol: string; onLevels: (lv: { price: number; dir: 'up' | 'down'; label: string }[]) => void
  on: boolean; onToggle: (v: boolean) => void }) {
  const [d, setD] = useState<StockLevels | null>(null)
  useEffect(() => {
    let live = true
    const load = () => api.stockLevels(symbol).then(x => { if (live) setD(x) }).catch(() => {})
    setD(null); load()
    const t = window.setInterval(load, 60000)
    return () => { live = false; window.clearInterval(t) }
  }, [symbol])
  const near = useMemo(() => {
    const lv = d?.levels ?? []
    const up = lv.filter(l => l.dir === 'up' && !l.broken).sort((a, b) => a.price - b.price).slice(0, 3)
    const down = lv.filter(l => l.dir === 'down' && !l.broken).sort((a, b) => b.price - a.price).slice(0, 3)
    return { up, down }
  }, [d])
  useEffect(() => {
    if (!on || !d) { onLevels([]); return }
    const tag = (l: WatchLevel) => (l.kind === 'bos' ? 'BoS' : l.kind === 'choch' ? 'CHoCH' : l.scenario === 'pattern' ? 'Pattern' : l.kind === 'high_52w' ? '52w hi'
      : l.kind === 'low_52w' ? '52w lo' : l.scenario === 'trendline' ? 'Trendline' : l.kind === 'resistance' ? 'Res' : 'Sup')
    onLevels([...near.up.slice(0, 2), ...near.down.slice(0, 2)].map(l => ({ price: l.price, dir: l.dir, label: `⚡ ${tag(l)}` })))
  }, [on, d, near, onLevels])
  if (!d) return null
  const recent = d.events.slice(0, 6)
  const toggle = () => onToggle(!on)
  return (
    <section className="card mt-2" aria-label="Breakout watch">
      <div className="scroll-thin flex flex-wrap items-center gap-1.5 px-2 py-1.5">
        <span className="label shrink-0" style={{ color: 'var(--brk-up)' }}>⚡ Breakout watch</span>
        {!d.levels.length ? (
          <span className="text-[11px] text-muted">Not watched yet: the levels are built each evening for your stocks, the liquid market and GLB stocks.</span>
        ) : (<>
          {near.up.map(l => <LevelChip key={l.id} l={l} />)}
          {near.down.map(l => <LevelChip key={l.id} l={l} />)}
          <button className="btn !py-0 text-[11px]" aria-pressed={on} onClick={toggle} title="Draw these levels on the chart">{on ? 'On chart ✓' : 'Show on chart'}</button>
        </>)}
      </div>
      {recent.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-line px-2 py-1 text-[11px]">
          <span className="text-muted">Lately:</span>
          {recent.map(e => {
            const look = brkLook(e.stage, e.dir, e.kind, e.priority)
            return (
              <span key={e.id} className="inline-flex items-center gap-1" title={`${e.name} · ${e.day}`}>
                <span className="px-1 text-[10px] font-bold text-black" style={{ background: look.color }}>{look.icon} {look.word}</span>
                <span className="num">{fmt(e.level, 2)}</span>
                <span className="text-muted">{e.day.slice(5)}{e.rvol != null ? ` · ${rvolText(e.rvol)}` : ''}{e.r5 != null ? ` · 5d ${e.r5 >= 0 ? '+' : ''}${(e.r5 * 100).toFixed(1)}%` : ''}</span>
              </span>
            )
          })}
        </div>
      )}
    </section>
  )
}
