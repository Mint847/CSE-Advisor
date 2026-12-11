// DRV: the outside figures that move particular CSE sectors (tea prices, tourist arrivals, car registrations, remittances,
// exports, oil, milk powder), each beside its sector basket, with how the two have moved together. Records, not signals.
import { useEffect, useMemo, useState } from 'react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Link } from 'react-router-dom'
import { api, type Driver } from '../api'
import { secHref } from '../secCommand'
import { useSession } from '../auth/session'
import { COMPARE_COLORS, COMPARE_MAIN } from '../chart/PriceChart'
import { ErrorBox, Spinner } from '../components/ui'

const pct = (v: number | null | undefined, nd = 1) => v == null || !Number.isFinite(v) ? '–' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(nd)}%`
const tone = (v: number | null | undefined) => v == null ? 'text-muted' : v >= 0 ? 'text-bull' : 'text-bear'
const TIP = { contentStyle: { background: 'var(--panel)', border: '1px solid var(--line)', fontSize: 11 }, labelStyle: { color: 'var(--text)' } }
const AX = { fontSize: 10, fill: 'var(--muted)' }

function fmtVal(v: number, unit: string): string {
  if (unit === 'USD') return `USD ${(v / 1e9).toFixed(2)} bn`
  if (unit === 'USD mn') return `USD ${v.toFixed(0)} mn`
  if (unit === 'arrivals' || unit === 'cars') return `${Math.round(v).toLocaleString()} ${unit}`
  return `${v.toLocaleString(undefined, { maximumFractionDigits: 2 })} ${unit}`
}

function Card({ d }: { d: Driver }) {
  const data = useMemo(() => {
    const m = new Map<string, { d: string; v?: number; b?: number }>()
    for (const [k, v] of d.points ?? []) m.set(k.slice(0, 7), { ...(m.get(k.slice(0, 7)) ?? { d: k.slice(0, 7) }), v })
    for (const [k, b] of d.basket_points ?? []) m.set(k.slice(0, 7), { ...(m.get(k.slice(0, 7)) ?? { d: k.slice(0, 7) }), b })
    return [...m.values()].sort((a, b) => a.d.localeCompare(b.d))
  }, [d])
  if (!d.available) return (
    <section className="card"><div className="panel-title"><h3 className="flex-1">{d.label} <span className="font-normal normal-case text-muted">→ {d.basket_label}</span></h3></div>
      <p className="p-3 text-[12px] text-muted">No figures stored yet: they load a few minutes after the app starts, then each evening.</p></section>
  )
  const link = d.next && d.same && (Math.abs(d.next.r ?? 0) > Math.abs(d.same.r ?? 0)) ? d.next : d.same
  return (
    <section className="card min-w-0">
      <div className="panel-title"><h3 className="flex-1">{secHref(d.code) ? <Link to={secHref(d.code)!} className="hover:text-amber hover:underline" title="Open its chart (GP)">{d.label}</Link> : d.label} <span className="font-normal normal-case text-muted">→ {d.basket_label} ({d.basket_members} {d.basket_members === 1 ? 'company' : 'companies'})</span></h3></div>
      <div className="p-3">
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[12px]">
          <span><span className="label mr-1">Latest</span><b className="num text-fg">{fmtVal(d.value!, d.unit)}</b> <span className="text-muted">{d.date}</span></span>
          <span><span className="label mr-1">{d.change === 'yoy' ? 'vs a year before' : 'on the month'}</span><b className={`num ${tone(d.change_now)}`}>{pct(d.change_now)}</b></span>
          <span><span className="label mr-1">{d.basket_label}</span><span className={`num ${tone(d.basket_3m)}`}>{pct(d.basket_3m)}</span> <span className="text-muted">3 mo</span> · <span className={`num ${tone(d.basket_12m)}`}>{pct(d.basket_12m)}</span> <span className="text-muted">12 mo</span></span>
        </div>
        {data.length > 3 && (
          <div className="mt-2">
            <figure>
              <figcaption className="flex items-center gap-1 px-1 text-[11px]"><svg width="14" height="6" aria-hidden="true"><line x1="0" x2="14" y1="3" y2="3" stroke={COMPARE_COLORS[0]} strokeWidth="2" /></svg><span className="text-fg">{d.label}</span><span className="text-muted">({d.unit}, monthly)</span></figcaption>
              <div className="h-[90px]"><ResponsiveContainer width="100%" height="100%">
                <LineChart data={data} syncId={`drv-${d.id}`} margin={{ top: 4, right: 8, bottom: 0, left: -4 }}>
                  <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
                  <XAxis dataKey="d" hide /><YAxis tick={AX} width={52} domain={['auto', 'auto']} tickFormatter={(v: number) => Math.abs(v) >= 1e6 ? `${(v / 1e9).toFixed(1)}bn` : Math.abs(v) >= 1e3 ? `${Math.round(v / 1e3)}k` : String(+v.toFixed(2))} />
                  <Tooltip {...TIP} formatter={(v) => [fmtVal(Number(v), d.unit), d.label]} />
                  <Line dataKey="v" stroke={COMPARE_COLORS[0]} strokeWidth={2} dot={false} connectNulls isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer></div>
            </figure>
            <figure>
              <figcaption className="flex items-center gap-1 px-1 text-[11px]"><svg width="14" height="6" aria-hidden="true"><line x1="0" x2="14" y1="3" y2="3" stroke={COMPARE_MAIN} strokeWidth="2" /></svg><span className="text-fg">{d.basket_label} shares</span><span className="text-muted">(equal-weighted, index)</span></figcaption>
              <div className="h-[90px]"><ResponsiveContainer width="100%" height="100%">
                <LineChart data={data} syncId={`drv-${d.id}`} margin={{ top: 4, right: 8, bottom: 0, left: -4 }}>
                  <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
                  <XAxis dataKey="d" tick={AX} minTickGap={30} /><YAxis tick={AX} width={52} domain={['auto', 'auto']} tickFormatter={(v: number) => String(Math.round(v))} />
                  <Tooltip {...TIP} formatter={(v) => [Number(v).toFixed(1), `${d.basket_label} index`]} />
                  <Line dataKey="b" stroke={COMPARE_MAIN} strokeWidth={2} dot={false} connectNulls isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer></div>
            </figure>
          </div>
        )}
        <p className={`mt-2 text-[12px] ${link?.clear ? 'text-fg' : 'text-muted'}`}>{d.words}</p>
        <p className="mt-1 text-[11px] text-muted">Why it should matter: {d.why}. Same month r {d.same?.r == null ? '–' : d.same.r.toFixed(2)}, next month r {d.next?.r == null ? '–' : d.next.r.toFixed(2)} ({d.same?.n ?? 0} months).</p>
      </div>
    </section>
  )
}

export default function Drivers() {
  const admin = useSession().profile?.admin ?? true
  const [d, setD] = useState<Driver[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const load = () => api.drivers().then(x => setD(x.drivers)).catch(e => setErr(String(e.message ?? e)))
  useEffect(() => { load() }, [])
  if (err) return <div className="p-3"><ErrorBox msg={err} /></div>
  if (!d) return <Spinner label="Reading the sector drivers…" />
  return (
    <div className="mx-auto max-w-[1700px] space-y-2 px-3 py-3">
      <section className="card">
        <div className="panel-title"><h1 className="flex-1">DRV · Sector drivers <span className="font-normal normal-case text-muted">outside figures beside the sectors they should move</span></h1>
          {admin && <button className="btn !py-0.5" disabled={busy} onClick={async () => { setBusy(true); try { await api.driversRefresh(); window.setTimeout(load, 30_000) } finally { setBusy(false) } }}>{busy ? 'Reading…' : 'Update now'}</button>}</div>
        <p className="px-3 py-2 text-[12px] text-muted">Each card puts a figure beside an equal-weighted basket of the companies it should affect, and says whether the two have moved together:
          r runs from −1 to +1 (0 = no link), and a link counts as "clear" only when it is strong enough for the number of months (|r| ≥ 2/√n). Even clear links here are loose: most of a sector's move comes from other things.</p>
      </section>
      <div className="grid gap-2 lg:grid-cols-2 [&>*]:min-w-0">{d.map(x => <Card key={x.id} d={x} />)}</div>
      <p className="px-1 text-[11px] text-muted">Sources: tourist arrivals, car registrations and exports from TradingView's economics data (SLTDA / CBSL / customs figures); worker remittances from EconomyNext's monthly report; the Colombo tea auction, rubber (RSS3) and palm oil from the World Bank's monthly commodity prices; Brent and milk powder from TradingView. Sector baskets from the CSE's daily closes since 2012 (the S&P/CSE sector indices' history isn't available). A record of the past, not a forecast or advice.</p>
    </div>
  )
}
