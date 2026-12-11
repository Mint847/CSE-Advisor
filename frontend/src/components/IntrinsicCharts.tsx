// The Intrinsic value card's two pictures: where the price sits against bear / base / bull (the gauge), and each model's
// bear-to-bull range on one shared scale with the price running through every row (the range chart). Display only.
import { useState } from 'react'
import { fmt } from '../api'
import { labelPos, rangeBar, rangeScale, zoneOf, ZONES, type Zone } from './intrinsicView'

const PHRASE: Record<Zone, string> = {
  below: 'below the bear value', 'lower half': 'between bear and base', 'upper half': 'between base and bull', above: 'above the bull value',
}

/** The 4-zone gauge: a verdict line, the zones (named, with 2 px gaps), the bear / base / bull ticks and the price marker. */
export function PriceGauge({ price, bear, base, bull, verdict }: { price: number | null; bear: number; base: number; bull: number; verdict?: Zone }) {
  const b = rangeBar(price, bear, base, bull)
  const z = verdict ?? zoneOf(price, bear, base, bull)
  const zone = ZONES.find(x => x.key === z)
  const spans: [number, number][] = [[0, b.bear], [b.bear, b.base], [b.base, b.bull], [b.bull, 100]]
  const ranges = [`under ${fmt(bear, 4)}`, `${fmt(bear, 4)} – ${fmt(base, 4)}`, `${fmt(base, 4)} – ${fmt(bull, 4)}`, `over ${fmt(bull, 4)}`]
  const spread = b.bull - b.bear >= 30                                   // room to pin the three values under their ticks
  return (
    <div className="mt-3">
      {zone && price != null && (
        <p className="text-sm">
          Price <b className="num">{fmt(price, 4)}</b> sits{' '}
          <span className="mr-1 inline-block h-2.5 w-2.5 align-middle" style={{ background: zone.fill }} aria-hidden="true" />
          <b>{PHRASE[zone.key]}</b>: {zone.words}.
        </p>
      )}
      <div className="mt-2" role="img"
        aria-label={`Bear ${fmt(bear, 4)}, base ${fmt(base, 4)}, bull ${fmt(bull, 4)}${price != null ? `, price ${fmt(price, 4)}` : ''}${zone ? `: ${PHRASE[zone.key]}` : ''}`}>
        {b.price != null && (
          <div className="relative h-4 text-[11px] font-semibold text-fg num">
            <span className="absolute whitespace-nowrap" style={labelPos(b.price)}>price {fmt(price, 4)}</span>
          </div>
        )}
        <div className="relative flex h-6 bg-panel-2" data-testid="price-gauge">
          {ZONES.map((zn, i) => {
            const w = Math.max(0, spans[i][1] - spans[i][0])
            return (
              <div key={zn.key} title={`${zn.name}: ${ranges[i]}`} data-zone={zn.key}
                className={`flex items-center justify-center overflow-hidden whitespace-nowrap text-[10px] ${i ? 'border-l-2 border-panel' : ''} ${zn.key === z ? 'font-semibold' : ''}`}
                style={{ width: `${w}%`, background: zn.fill, color: zn.ink }}>
                {w >= 22 ? zn.name : ''}
              </div>
            )
          })}
          <div className="absolute inset-y-[-2px] w-0.5 -translate-x-1/2 bg-accent" style={{ left: `${b.base}%` }} aria-hidden="true" />
          {b.price != null && (
            <div className="absolute inset-y-[-8px] w-[3px] -translate-x-1/2 bg-fg shadow-[0_0_0_1px_#000]" style={{ left: `${b.price}%` }} data-testid="price-marker" aria-hidden="true" />
          )}
        </div>
        {spread && (
          <div className="hidden lg:block">
            <div className="relative mt-1 h-4 text-[11px] text-muted num">
              <span className="absolute whitespace-nowrap pr-1" style={b.bear < 15 ? { left: 0 } : { right: `${100 - b.bear}%` }}>bear {fmt(bear, 4)} ┘</span>
              <span className="absolute whitespace-nowrap pl-1" style={b.bull > 85 ? { right: 0 } : { left: `${b.bull}%` }}>└ bull {fmt(bull, 4)}</span>
            </div>
            <div className="relative h-4 text-[11px] text-amber num">
              <span className="absolute whitespace-nowrap" style={labelPos(b.base)}>base {fmt(base, 4)}</span>
            </div>
          </div>
        )}
        {/* a plain row on narrow screens, or when the ticks sit too close to label under each one */}
        <div className={`mt-1 text-[11px] num ${spread ? 'lg:hidden' : ''}`}><span className="text-muted">bear {fmt(bear, 4)}</span> · <span className="text-amber">base {fmt(base, 4)}</span> · <span className="text-muted">bull {fmt(bull, 4)}</span></div>
      </div>
      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px]" aria-label="Price zones">
        {ZONES.map(zn => (
          <span key={zn.key} className={zn.key === z ? 'font-semibold text-fg' : 'text-muted'}>
            <span className="mr-1 inline-block h-2 w-2 align-middle" style={{ background: zn.fill }} aria-hidden="true" />
            {zn.name}{zn.key === z ? ' ◀ price' : ''}
          </span>
        ))}
      </div>
    </div>
  )
}

export interface ModelRow { key: string; label: string; weight: number | null; bear: number | null; base: number | null; bull: number | null; kind: 'used' | 'blend' | 'check' }

/** One row per model on a shared scale: bear-to-bull bar, a base mark, the price line through every row; hover or focus
 *  a row for its numbers. A cross-check far off the scale is clipped at the edge with its value. */
export function ModelRanges({ rows, price }: { rows: ModelRow[]; price: number | null }) {
  const [tip, setTip] = useState<string | null>(null)
  const s = rangeScale(rows.map(r => ({ bear: r.bear, base: r.base, bull: r.bull, scale: r.kind !== 'check' })), price)
  const px = price != null && Number.isFinite(price) ? s.at(price) : null
  const blend = rows.find(r => r.kind === 'blend')
  const grid = 'grid grid-cols-1 sm:grid-cols-[17rem_minmax(0,1fr)] sm:items-center sm:gap-x-3'
  const lines = (
    <>
      {s.ticks.map(t => <div key={t} className="absolute inset-y-0 w-px bg-line/60" style={{ left: `${s.at(t)}%` }} aria-hidden="true" />)}
      {px != null && <div className="absolute inset-y-0 w-px -translate-x-1/2 bg-fg/80" style={{ left: `${px}%` }} aria-hidden="true" />}
    </>
  )
  return (
    <div className="mt-3" role="img" data-testid="model-ranges"
      aria-label={`Value range for each model on one scale${blend ? `; blend bear ${fmt(blend.bear, 4)}, base ${fmt(blend.base, 4)}, bull ${fmt(blend.bull, 4)}` : ''}${price != null ? `; price ${fmt(price, 4)}` : ''}`}>
      <div className={grid}>
        <div className="hidden text-[11px] text-muted sm:block">Model · weight</div>
        <div className="relative h-4 text-[10px] text-muted num">
          {s.ticks.map(t => <span key={t} className="absolute whitespace-nowrap" style={labelPos(s.at(t), 4)}>{fmt(t, t % 1 ? 2 : 0)}</span>)}
        </div>
      </div>
      {rows.map(r => {
        const lo = r.bear ?? r.base, hi = r.bull ?? r.base
        const off = r.kind === 'check' ? ([r.base, hi, lo].find(x => x != null && s.clip(x) !== 0) ?? null) : null   // the value off the scale
        const cut = s.clip(off)
        const vs = price && r.base ? (r.base / price - 1) * 100 : null
        const text = `${r.label}${r.kind === 'check' ? ' (cross-check, not blended)' : ''}: bear ${fmt(r.bear, 4)}, base ${fmt(r.base, 4)}, bull ${fmt(r.bull, 4)}`
          + `${r.weight != null ? `, weight ${fmt(r.weight * 100, 0)}%` : ''}${vs != null ? `; base is ${Math.abs(vs).toFixed(0)}% ${vs >= 0 ? 'above' : 'below'} the price` : ''}`
        const tone = r.kind === 'blend' ? 'bg-accent/70' : r.kind === 'used' ? 'bg-accent/35' : 'bg-muted/30'
        const mark = r.kind === 'blend' ? 'bg-fg' : r.kind === 'used' ? 'bg-accent' : 'bg-muted'
        return (
          <div key={r.key} tabIndex={0} aria-label={text} data-row={r.key}
            className={`${grid} relative outline-none focus-visible:bg-panel-2 hover:bg-panel-2 ${r.kind === 'blend' ? 'border-y border-line' : ''}`}
            onMouseEnter={() => setTip(r.key)} onMouseLeave={() => setTip(t => t === r.key ? null : t)} onFocus={() => setTip(r.key)} onBlur={() => setTip(t => t === r.key ? null : t)}>
            <div className={`truncate pt-1 text-xs sm:pt-0 ${r.kind === 'blend' ? 'font-semibold text-fg' : r.kind === 'check' ? 'text-muted' : ''}`} title={r.label}>
              {r.label}{r.weight != null ? <span className="text-muted"> · {fmt(r.weight * 100, 0)}%</span> : r.kind === 'check' ? <span className="text-[10px]"> · check</span> : null}
            </div>
            <div className="relative h-7">
              {lines}
              {lo != null && hi != null && (
                <div className={`absolute top-1/2 -translate-y-1/2 ${r.kind === 'blend' ? 'h-3' : 'h-2'} ${tone}`}
                  style={{ left: `${s.at(lo)}%`, width: `${Math.max(0.6, s.at(hi) - s.at(lo))}%` }} />
              )}
              {r.base != null && !s.clip(r.base) && (
                <div className={`absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 ${mark} ${r.kind === 'blend' ? 'ring-2 ring-accent' : ''}`} style={{ left: `${s.at(r.base)}%` }} />
              )}
              {cut !== 0 && (
                <span className={`absolute top-1/2 -translate-y-1/2 whitespace-nowrap bg-panel px-1 text-[10px] text-muted num ${cut > 0 ? 'right-0' : 'left-0'}`}>
                  {cut > 0 ? `→ ${fmt(off, 4)}` : `← ${fmt(off, 4)}`}
                </span>
              )}
            </div>
            {tip === r.key && (
              <div role="tooltip" className="pointer-events-none absolute left-0 top-full z-20 mt-0.5 max-w-full border border-line bg-panel-3 px-2 py-1 text-[11px] text-fg num shadow sm:left-[17.75rem]">
                {r.kind === 'check' && <div className="text-muted">cross-check, not in the blend</div>}
                <div>bear <b>{fmt(r.bear, 4)}</b> · base <b className="text-amber">{fmt(r.base, 4)}</b> · bull <b>{fmt(r.bull, 4)}</b>{r.weight != null ? <> · weight <b>{fmt(r.weight * 100, 0)}%</b></> : null}</div>
                {vs != null && <div className="text-muted">base is {Math.abs(vs).toFixed(0)}% {vs >= 0 ? 'above' : 'below'} the price</div>}
              </div>
            )}
          </div>
        )
      })}
      {px != null && (
        <div className={grid}>
          <div className="hidden sm:block" />
          <div className="relative h-5 text-[11px] font-semibold text-fg num">
            <div className="absolute top-0 h-1.5 w-px -translate-x-1/2 bg-fg/80" style={{ left: `${px}%` }} aria-hidden="true" />
            <span className="absolute top-1 whitespace-nowrap" style={labelPos(px)}>price {fmt(price, 4)}</span>
          </div>
        </div>
      )}
      <div className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[11px] text-muted">
        <span><span className="mr-1 inline-block h-2 w-5 bg-accent/35 align-middle" />bear to bull</span>
        <span><span className="mr-1 inline-block h-2.5 w-2.5 bg-accent align-middle" />base</span>
        <span><span className="mr-1 inline-block h-2.5 w-2.5 bg-fg ring-2 ring-accent align-middle" />blend (base)</span>
        <span><span className="mr-1 inline-block h-3 w-px bg-fg align-middle" />price</span>
        <span>grey rows: cross-checks, not in the blend · hover or tab to a row for its numbers</span>
      </div>
    </div>
  )
}
