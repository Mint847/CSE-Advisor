// Sri Lanka's economy beyond rates (Phase C): releases with their surprises (Bloomberg ECO style), the indicators, liquidity
// and the shares-vs-bills valuation, and fuel / power / tax. Loads its own data, so RATE and the ECO page share it.
import { useCallback, useEffect, useState } from 'react'
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, type EconData, type EconIndicator, type EconRelease, type EconStudyRow, type ImfEvent } from '../api'
import { useSession } from '../auth/session'
import { COMPARE_COLORS, COMPARE_MAIN } from '../chart/PriceChart'
import { ErrorBox, Section, Sparkline, Spinner } from './ui'
import { fmtEcon } from '../econ/format'

const TIP = { contentStyle: { background: 'var(--panel)', border: '1px solid var(--line)', fontSize: 11 }, labelStyle: { color: 'var(--text)' } }
const AX = { fontSize: 10, fill: 'var(--muted)' }

const SIZE_CLS: Record<string, string> = { big: 'bg-amber text-black', notable: 'border border-amber/70 text-amber', small: 'text-muted' }

function SizeChip({ r }: { r: EconRelease }) {
  if (r.z == null) return <span className="text-[11px] text-muted" title={`Fewer than 6 earlier ${r.basis === 'consensus' ? 'consensus' : ''} releases to compare with`}>–</span>
  return <span className={`chip !normal-case ${SIZE_CLS[r.size ?? 'small']}`} title={`z ${r.z.toFixed(1)} against the last ${r.n_history} surprises of this release`}>
    {r.size} {r.z >= 0 ? '+' : ''}{r.z.toFixed(1)}</span>
}

export function ReleaseTable({ d }: { d: EconData }) {
  const [study, setStudy] = useState<{ rows: EconStudyRow[]; note: string } | null>(null)
  const [open, setOpen] = useState(false)
  useEffect(() => { if (open && !study) api.econStudy().then(setStudy).catch(() => {}) }, [open, study])
  return (
    <Section title={<>Economic releases <span className="font-normal normal-case text-muted">actual vs expected; the surprise sized against the release's own past</span></>}>
      {d.upcoming.length > 0 && (
        <div className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
          <span className="label">Coming up</span>
          {d.upcoming.slice(0, 6).map(u => (
            <span key={u.id}><b className="num text-fg">{u.date}</b> <span className="text-amber">{u.label}</span>
              <span className="text-muted">{u.forecast != null ? ` · consensus ${u.forecast}` : ''}{u.previous != null ? ` · previous ${u.previous}` : ''}</span></span>
          ))}
        </div>
      )}
      <div className="scroll-thin max-h-[360px] overflow-auto">
        <table className="bb-table num w-full text-[12px]" aria-label="Recent releases">
          <thead className="sticky top-0 bg-panel"><tr><th className="text-left">Date</th><th className="text-left">Release</th><th className="text-right">Actual</th>
            <th className="text-right">Expected</th><th className="text-right">Previous</th><th className="text-right">Surprise</th><th className="text-left">Size</th></tr></thead>
          <tbody>{d.releases.map(r => (
            <tr key={r.id}>
              <td className="text-left text-muted">{r.date}</td>
              <td className="text-left"><span className="text-fg">{r.kind in KIND_SHORT ? r.label : r.title}</span></td>
              <td className="text-right"><b className="text-fg">{fmtEcon(r.actual, r.unit)}</b></td>
              <td className="text-right">{r.basis === 'consensus' ? fmtEcon(r.expected, r.unit) : <span className="text-muted" title="No consensus for this release: the surprise is against the previous figure">vs prev.</span>}</td>
              <td className="text-right text-muted">{fmtEcon(r.previous, r.unit)}</td>
              <td className="text-right">{r.surprise == null ? '–' : `${r.surprise >= 0 ? '+' : ''}${Math.abs(r.surprise) >= 100 ? r.surprise.toFixed(0) : r.surprise.toFixed(2)}`}</td>
              <td className="text-left"><SizeChip r={r} /></td>
            </tr>
          ))}</tbody>
        </table>
        {d.releases.length === 0 && <p className="p-2 text-[12px] text-muted">No releases stored yet: they load a few minutes after the app starts.</p>}
      </div>
      <p className="mt-1 text-[11px] text-muted">{d.surprise_note}</p>
      <details className="mt-1 text-[12px]" onToggle={e => setOpen((e.target as HTMLDetailsElement).open)}>
        <summary className="cursor-pointer text-amber">What the ASPI did after past surprises (record only)</summary>
        {!study ? <Spinner /> : (
          <>
            <table className="bb-table num mt-1 w-full text-[12px]">
              <thead><tr><th className="text-left">Release</th><th className="text-left">Came in</th><th className="text-right">n</th><th className="text-right">Next session</th><th className="text-right">5 sessions</th><th className="text-right">20 sessions</th></tr></thead>
              <tbody>{study.rows.map(r => (
                <tr key={r.kind + r.side}><td className="text-left">{r.label}</td><td className="text-left">{r.side === 'in line' ? 'in line' : `${r.side} expected`}</td>
                  <td className="text-right">{r.n}</td>
                  {([r.r0, r.r5, r.r20] as (number | null)[]).map((v, i) => <td key={i} className={`text-right ${v == null ? 'text-muted' : v >= 0 ? 'text-bull' : 'text-bear'}`}>{v == null ? '–' : `${v >= 0 ? '+' : ''}${v.toFixed(2)}%`}</td>)}</tr>
              ))}</tbody>
            </table>
            <p className="mt-1 text-[11px] text-muted">{study.note}</p>
          </>
        )}
      </details>
    </Section>
  )
}
const KIND_SHORT: Record<string, true> = { decision: true, cpi: true, ncpi: true, gdp: true, crr: true }

function Tile({ x }: { x: EconIndicator }) {
  const ch = x.previous != null ? x.value - x.previous : null
  return (
    <div className="min-w-0 border border-line bg-panel-2 px-2 py-1.5">
      <div className="truncate text-[11px] text-muted" title={x.label}>{x.label}</div>
      <div className="flex items-baseline justify-between gap-2">
        <b className="num text-[14px] text-fg">{fmtEcon(x.value, x.unit)}</b>
        <Sparkline data={x.spark} w={70} h={20} />
      </div>
      <div className="text-[10px] text-muted num">{x.period}{ch != null ? ` · was ${fmtEcon(x.previous, x.unit)}` : ''}</div>
    </div>
  )
}

export function IndicatorTiles({ d }: { d: EconData }) {
  return (
    <Section title={<>The economy <span className="font-normal normal-case text-muted">latest figure, period, the one before and the last 24</span></>}>
      {d.indicators.length === 0 ? <p className="text-[12px] text-muted">No figures stored yet: they load a few minutes after the app starts.</p> : (
        <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3 lg:grid-cols-5">{d.indicators.map(x => <Tile key={x.symbol} x={x} />)}</div>
      )}
      <p className="mt-1 text-[11px] text-muted">TradingView's economic series (CBSL and the Department of Census and Statistics). GDP by sector is shown as the change on the same quarter a year before.</p>
    </Section>
  )
}

const day = (s: string) => s.slice(0, 10)

export function LiquiditySection({ d }: { d: EconData }) {
  const v = d.valuation, l = d.liquidity
  const last = (p: [string, number][]) => p.length ? p[p.length - 1] : null
  const srr = last(l.srr), slfr = last(l.slfr), opr = last(l.opr), liq = last(l.excess)
  return (
    <Section title={<>Liquidity and valuation <span className="font-normal normal-case text-muted">how much spare money banks hold, and what shares earn against a T-bill</span></>}>
      <div className="grid gap-3 lg:grid-cols-2 [&>*]:min-w-0">
        <div>
          <div className="mb-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[12px]">
            <span><span className="label mr-1">Excess liquidity</span><b className="num text-fg">{liq ? `Rs ${liq[1].toFixed(0)} bn` : '–'}</b> <span className="text-muted">{liq?.[0] ?? ''}</span></span>
            <span><span className="label mr-1">SRR</span><b className="num text-fg">{srr ? `${srr[1]}%` : '–'}</b></span>
            <span><span className="label mr-1">Policy rate</span><b className="num text-fg">{opr ? `${opr[1]}%` : '–'}</b></span>
            <span><span className="label mr-1">Lending facility</span><b className="num text-fg">{slfr ? `${slfr[1]}%` : '–'}</b></span>
            {l.m0 && <span><span className="label mr-1">Reserve money</span><b className="num text-fg">{fmtEcon(l.m0.value, l.m0.unit)}</b> <span className="text-muted">{l.m0.period}</span></span>}
          </div>
          {l.excess.length > 1 ? (
            <figure aria-label="Excess liquidity, Rs bn">
              <figcaption className="px-1 text-[11px] text-fg">Excess liquidity <span className="text-muted">(Rs bn, as reported)</span></figcaption>
              <div className="h-[150px]"><ResponsiveContainer width="100%" height="100%">
                <LineChart data={l.excess.map(([t, y]) => ({ t, y }))} margin={{ top: 6, right: 8, bottom: 0, left: -8 }}>
                  <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
                  <XAxis dataKey="t" tick={AX} minTickGap={40} /><YAxis tick={AX} width={44} />
                  <Tooltip {...TIP} formatter={(x) => [`Rs ${Number(x).toFixed(0)} bn`, 'Excess liquidity']} />
                  <Line dataKey="y" stroke={COMPARE_COLORS[0]} strokeWidth={2} dot={{ r: 4, strokeWidth: 2, stroke: 'var(--panel)' }} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer></div>
            </figure>
          ) : <p className="text-[12px] text-muted">Not enough reported figures yet.</p>}
          <p className="mt-1 text-[11px] text-muted">{l.note}</p>
        </div>
        <div>
          {v.last ? <p className="mb-1 text-[12px]">{v.last.text}</p> : <p className="mb-1 text-[12px] text-muted">No market P/E recorded yet.</p>}
          {v.points.length > 1 && (
            <figure aria-label="ASPI earnings yield and the 12-month T-bill, %">
              <div className="h-[150px]"><ResponsiveContainer width="100%" height="100%">
                <LineChart data={v.points.map(p => ({ t: day(p.date), ey: p.ey, tb: p.tbill }))} margin={{ top: 6, right: 8, bottom: 0, left: -8 }}>
                  <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
                  <XAxis dataKey="t" tick={AX} minTickGap={40} /><YAxis tick={AX} width={44} domain={['auto', 'auto']} unit="%" />
                  <Tooltip {...TIP} formatter={(x, n) => [`${Number(x).toFixed(2)}%`, n === 'ey' ? 'ASPI earnings yield' : '12-month T-bill']} />
                  <Legend wrapperStyle={{ fontSize: 11 }} formatter={(n) => n === 'ey' ? 'ASPI earnings yield (100 ÷ P/E)' : '12-month T-bill'} />
                  <Line dataKey="ey" stroke={COMPARE_COLORS[0]} strokeWidth={2} dot={false} isAnimationActive={false} />
                  <Line dataKey="tb" stroke={COMPARE_MAIN} strokeWidth={2} dot={false} strokeDasharray="4 3" isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer></div>
            </figure>
          )}
          <p className="mt-1 text-[11px] text-muted">{v.note}{v.since ? ` Recorded since ${v.since}.` : ''}</p>
        </div>
      </div>
    </Section>
  )
}

export function AdminPricesSection({ d }: { d: EconData }) {
  const a = d.admin
  return (
    <Section title={<>Fuel, power and tax <span className="font-normal normal-case text-muted">administered prices and the tax rates companies pay</span></>}>
      <div className="grid gap-3 text-[12px] md:grid-cols-3 [&>*]:min-w-0">
        <div>
          <div className="label mb-1">Fuel revisions <span className="normal-case text-muted">· next expected {a.next_fuel_review} (month end)</span></div>
          {Object.keys(a.prices).length > 0 && <p className="mb-1">{Object.values(a.prices).map(p => <span key={p.label} className="mr-3"><span className="text-muted">{p.label}</span> <b className="num">Rs {p.price.toFixed(0)}</b></span>)}</p>}
          {a.fuel.length === 0 ? <p className="text-muted">None found in the stored news yet.</p> : (
            <ul className="space-y-1">{a.fuel.slice(0, 8).map((f, i) => (
              <li key={i}><span className="num text-muted">{f.date}</span> <b className="text-fg">{f.label}</b>{' '}
                <span className={`num ${f.change > 0 ? 'text-bear' : f.change < 0 ? 'text-bull' : 'text-muted'}`}>{f.change === 0 ? 'no change' : `${f.change > 0 ? '+' : '−'}Rs ${Math.abs(f.change).toFixed(0)}`}</span>
                <span className="block truncate text-[11px] text-muted" title={f.title}>{f.source}: {f.title.replace(/^[^:]+: /, '')}</span></li>
            ))}</ul>
          )}
        </div>
        <div>
          <div className="label mb-1">Electricity tariffs (PUCSL)</div>
          {a.power.length === 0 ? <p className="text-muted">No decision found in the stored news yet.</p> : (
            <ul className="space-y-1">{a.power.slice(0, 6).map((p, i) => (
              <li key={i}><span className="num text-muted">{p.date}</span> <b className={`num ${p.change > 0 ? 'text-bear' : p.change < 0 ? 'text-bull' : 'text-fg'}`}>{p.change === 0 ? 'unchanged' : `${p.change > 0 ? '+' : ''}${p.change}%`}</b>
                <span className="block truncate text-[11px] text-muted" title={p.title}>{p.source}: {p.title}</span></li>
            ))}</ul>
          )}
        </div>
        <div>
          <div className="label mb-1">Tax rates</div>
          {d.taxes.length === 0 ? <p className="text-muted">Not loaded yet.</p> : (
            <ul className="space-y-1">{d.taxes.map(t => (
              <li key={t.symbol} className="flex items-baseline justify-between gap-2"><span>{t.label}</span>
                <span className="num"><b className="text-fg">{t.value}%</b>{t.previous != null && t.previous !== t.value && <span className="text-muted"> (was {t.previous}%)</span>} <span className="text-[10px] text-muted">{t.period}</span></span></li>
            ))}</ul>
          )}
        </div>
      </div>
      <p className="mt-1 text-[11px] text-muted">{a.note} Lower fuel and power prices (green) ease costs and inflation; higher ones (red) raise them. Tax rates from TradingView, once a year.</p>
    </Section>
  )
}

const IMF_CLS: Record<string, string> = { imf_board: 'bg-bull/20 text-bull', imf_sla: 'border border-bull/60 text-bull', imf_setback: 'bg-bear/20 text-bear',
  imf_mission: 'border border-line text-fg', imf_sched: 'border border-amber/70 text-amber' }
const BASIS: Record<string, string> = { set: 'set by the admin', announced: 'announced', estimate: 'estimate' }

function imfWhat(e: ImfEvent) {
  const rv = e.review ? (e.review === 'double' ? ' · double review' : ` · review ${e.review}`) : ''
  return `${e.label}${e.kind === 'imf_board' && e.amount ? ` US$${e.amount.toLocaleString()}mn` : ''}${rv}`
}

export function ImfSection({ d, admin, onChanged }: { d: EconData; admin: boolean; onChanged: () => void }) {
  const m = d.imf
  const [day, setDay] = useState('')
  const [busy, setBusy] = useState(false)
  const run = async (f: () => Promise<unknown>) => { setBusy(true); try { await f(); onChanged() } finally { setBusy(false) } }
  const last = (['imf_board', 'imf_sla', 'imf_mission', 'imf_setback'] as const).map(k => m.last[k]).filter((x): x is ImfEvent => !!x)
  return (
    <Section title={<>IMF programme <span className="font-normal normal-case text-muted">reviews, agreements and the money, read from the news</span></>}>
      <div className="mb-2 flex flex-wrap gap-x-5 gap-y-1 text-[12px]">
        <span><span className="label mr-1">Programme</span><b className="text-fg">{m.programme.name}</b> <span className="text-muted">{m.programme.size}, approved {m.programme.approved}, ends {m.programme.ends}</span></span>
        <span><span className="label mr-1">Stage</span><b className="text-amber">{m.stage ?? '–'}</b></span>
        <span><span className="label mr-1">Next review</span>{m.next ? <><b className="num text-fg">{m.next.date}</b> <span className="chip !normal-case text-muted" title={m.next.note}>{BASIS[m.next.basis]}</span></> : <span className="text-muted">–</span>}</span>
      </div>
      {last.length > 0 && (
        <div className="mb-2 grid gap-1.5 sm:grid-cols-2 lg:grid-cols-4">{last.map(e => (
          <div key={e.id} className="min-w-0 border border-line bg-panel-2 px-2 py-1.5 text-[12px]">
            <div className="text-[11px] text-muted">Last {e.label.toLowerCase()}</div>
            <div><b className="num text-fg">{e.date}</b>{e.kind === 'imf_board' && e.amount ? <span className="num text-bull"> US${e.amount.toLocaleString()}mn</span> : null}{e.review ? <span className="text-muted"> · {e.review === 'double' ? 'double review' : `review ${e.review}`}</span> : null}</div>
            <div className="truncate text-[11px] text-muted" title={e.title}>{e.title}</div>
          </div>
        ))}</div>
      )}
      {m.timeline.length === 0 ? <p className="text-[12px] text-muted">No IMF events stored yet: they load a few minutes after the app starts.</p> : (
        <div className="scroll-thin max-h-[260px] overflow-auto">
          <table className="bb-table w-full text-[12px]" aria-label="IMF timeline">
            <thead className="sticky top-0 bg-panel"><tr><th className="text-left">Date</th><th className="text-left">Event</th><th className="text-left">Headline</th>{admin && <th />}</tr></thead>
            <tbody>{m.timeline.map(e => (
              <tr key={e.id}>
                <td className="num text-left text-muted">{e.date}</td>
                <td className="text-left"><span className={`chip !normal-case whitespace-nowrap ${IMF_CLS[e.kind] ?? ''}`}>{imfWhat(e)}</span></td>
                <td className="max-w-[520px] truncate text-left" title={e.title}>{e.title}</td>
                {admin && <td className="text-right"><button className="text-muted hover:text-bear" title="Remove: read wrongly" aria-label={`Remove ${e.title}`} disabled={busy}
                  onClick={() => run(() => api.imfHide(e.id))}>×</button></td>}
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {admin && (
        <div className="mt-1 flex flex-wrap items-center gap-2 text-[12px]">
          <span className="text-muted">Set the next review date:</span>
          <input type="date" className="input !py-0.5" value={day} onChange={e => setDay(e.target.value)} aria-label="Next IMF review date" />
          <button className="btn !py-0.5" disabled={busy || !day} onClick={() => run(() => api.imfNext(day))}>Save</button>
          {m.next?.basis === 'set' && <button className="btn !py-0.5" disabled={busy} onClick={() => run(() => api.imfNext(null))}>Use the estimate</button>}
        </div>
      )}
      <p className="mt-1 text-[11px] text-muted">Read from headlines (EconomyNext every 5 minutes and the stored news): an event the news didn't carry is missing, and the
        amount is the one a headline states. {m.next?.basis === 'estimate' ? `Next review: ${m.next.note}.` : ''} A board approval and a staff-level agreement alert like a rate decision; a setback when big moves do.</p>
    </Section>
  )
}

function pts(v: number | null | undefined, dp = 2) {
  if (v == null) return <span className="text-muted">–</span>
  return <span className={v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : 'text-muted'}>{v > 0 ? '+' : ''}{v.toFixed(dp)}</span>
}

export function IsbSection({ d }: { d: EconData }) {
  const v = d.isb, ix = v.index
  return (
    <Section title={<>Dollar bonds (ISBs) <span className="font-normal normal-case text-muted">what foreign investors pay for Sri Lanka's US$ debt, per 100 of face value</span></>}>
      {!ix ? <p className="text-[12px] text-muted">No prices stored yet: they load a few minutes after the app starts, then each evening.</p> : (
        <div className="grid gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
          <div className="min-w-0">
            <div className="mb-1 flex flex-wrap gap-x-4 text-[12px]">
              <span><span className="label mr-1">ISB index</span><b className="num text-fg">{ix.level.toFixed(1)}</b></span>
              <span><span className="label mr-1">Day</span><b className="num">{pts(ix.day_pts)}</b> <span className="text-muted">pts avg ({ix.n} bonds)</span></span>
              <span><span className="label mr-1">1 month</span><b className="num">{ix.m1_pct == null ? '–' : pts(ix.m1_pct)}{ix.m1_pct != null && '%'}</b></span>
              <span className="text-muted num">{v.asof}</span>
            </div>
            <figure aria-label="ISB index, start = 100">
              <figcaption className="px-1 text-[11px] text-fg">ISB index <span className="text-muted">(equal weight, start = 100)</span></figcaption>
              <div className="h-[170px]"><ResponsiveContainer width="100%" height="100%">
                <LineChart data={ix.points.map(p => ({ t: p.date, y: p.level }))} margin={{ top: 6, right: 8, bottom: 0, left: -8 }}>
                  <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
                  <XAxis dataKey="t" tick={AX} minTickGap={50} /><YAxis tick={AX} width={44} domain={['auto', 'auto']} />
                  <Tooltip {...TIP} formatter={(x) => [Number(x).toFixed(2), 'ISB index']} />
                  <Line dataKey="y" stroke={COMPARE_COLORS[0]} strokeWidth={2} dot={false} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer></div>
            </figure>
          </div>
          <div className="scroll-thin min-w-0 overflow-x-auto">
            <table className="bb-table num w-full text-[12px]" aria-label="Dollar bonds">
              <thead><tr><th className="text-left">Bond</th><th className="text-right">Price</th><th className="text-right">Day</th><th className="text-right">1 month</th>
                <th className="text-right">52-week range</th><th className="text-right">First price</th><th className="text-left">60 days</th></tr></thead>
              <tbody>{v.bonds.map(b => (
                <tr key={b.isin}>
                  <td className="text-left"><span className="text-fg">{b.label}</span> <span className="text-[10px] text-muted">{b.isin}</span>{b.stale && <span className="chip ml-1 !normal-case text-muted" title={`Last price ${b.date}`}>old</span>}</td>
                  <td className="text-right"><b className="text-fg">{b.price == null ? '–' : b.price.toFixed(2)}</b></td>
                  <td className="text-right">{pts(b.day)}</td>
                  <td className="text-right">{pts(b.m1)}</td>
                  <td className="text-right text-muted">{b.lo52 != null ? `${b.lo52.toFixed(1)}–${b.hi52!.toFixed(1)}` : '–'}</td>
                  <td className="text-right text-muted" title={b.first_date}>{b.first != null ? b.first.toFixed(1) : '–'}</td>
                  <td className="text-left">{b.spark && <Sparkline data={b.spark} w={70} h={18} />}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </div>
      )}
      <p className="mt-1 text-[11px] text-muted">{v.note} An average fall of {v.shock_pts} points or more in a day alerts (it happened 6 times from January 2025 to December 2026).</p>
    </Section>
  )
}

/** All of them, with their own loading: used on RATE (and the ECO page). */
export default function EconSections() {
  const [d, setD] = useState<EconData | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const admin = useSession().profile?.admin ?? true
  const load = useCallback(() => api.econ().then(setD).catch(e => setErr(String(e.message ?? e))), [])
  useEffect(() => { load() }, [load])
  useEffect(() => {                                    // /rates#imf, /rates#isb (from the ECO tiles): scroll there once drawn
    const id = window.location.hash.slice(1)
    if (!d || (id !== 'imf' && id !== 'isb')) return
    // the rest of RATE loads on its own and can push this down: settle twice more, unless the reader has scrolled away
    let last = -1
    const go = () => {
      const el = document.getElementById(id)
      if (!el || (last >= 0 && Math.abs(window.scrollY - last) > 4)) return
      el.scrollIntoView({ block: 'start' })
      last = window.scrollY
    }
    const ts = [50, 800, 2000].map(ms => window.setTimeout(go, ms))
    return () => ts.forEach(window.clearTimeout)
  }, [d])
  if (err) return <ErrorBox msg={err} />
  if (!d) return <Spinner label="Reading the economic figures…" />
  return (
    <>
      <ReleaseTable d={d} />
      <IndicatorTiles d={d} />
      <LiquiditySection d={d} />
      <AdminPricesSection d={d} />
      <div id="imf" className="scroll-mt-24"><ImfSection d={d} admin={admin} onChanged={load} /></div>
      <div id="isb" className="scroll-mt-24"><IsbSection d={d} /></div>
    </>
  )
}
