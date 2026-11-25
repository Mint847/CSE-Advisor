// FLOW: crossings (negotiated block trades) per stock, today and over the week, and the market's foreign buying and
// selling. Per-company foreign figures aren't published by the CSE, so foreign flow is for the whole market only.
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, ticker, type Flows as FL } from '../api'
import { COMPARE_COLORS } from '../chart/PriceChart'
import { ErrorBox, Section, Spinner, Stat } from '../components/ui'

const mn = (v: number | null | undefined) => v == null ? '–' : `${v < 0 ? '−' : ''}${(Math.abs(v) / 1e6).toLocaleString(undefined, { maximumFractionDigits: 1 })} mn`
const TIP = { contentStyle: { background: 'var(--panel)', border: '1px solid var(--line)', fontSize: 11 }, labelStyle: { color: 'var(--text)' } }
const AX = { fontSize: 10, fill: 'var(--muted)' }

function Foreign({ f }: { f: FL['foreign'] }) {
  const data = useMemo(() => f.points.map(p => ({ d: p.date, net: p.net / 1e6, net20: p.net_20 / 1e6 })), [f])
  if (data.length < 3) return <p className="text-[12px] text-muted">The CSE's daily foreign figures build up each evening.</p>
  return (
    <div className="space-y-2">
      <figure>
        <figcaption className="px-1 pb-1 text-[11px] text-fg">Foreign net buying each day, LKR mn <span className="text-muted">(bought − sold; red = net selling)</span></figcaption>
        <div className="h-[160px]"><ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: -6 }}>
            <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
            <XAxis dataKey="d" tick={AX} minTickGap={30} tickFormatter={(d: string) => d.slice(5)} />
            <YAxis tick={AX} width={50} />
            <ReferenceLine y={0} stroke="var(--muted)" />
            <Tooltip {...TIP} cursor={{ fill: 'var(--muted)', fillOpacity: 0.1 }} formatter={(v) => [`${Number(v).toFixed(1)} mn`, 'net']} />
            <Bar dataKey="net" radius={[2, 2, 0, 0]} isAnimationActive={false}>{data.map(p => <Cell key={p.d} fill={p.net >= 0 ? COMPARE_COLORS[0] : 'var(--bear)'} />)}</Bar>
          </BarChart>
        </ResponsiveContainer></div>
      </figure>
      <figure>
        <figcaption className="px-1 pb-1 text-[11px] text-fg">The last 20 sessions added up, LKR mn</figcaption>
        <div className="h-[120px]"><ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: -6 }}>
            <CartesianGrid stroke="var(--line)" strokeOpacity={0.5} vertical={false} />
            <XAxis dataKey="d" tick={AX} minTickGap={30} tickFormatter={(d: string) => d.slice(5)} />
            <YAxis tick={AX} width={50} />
            <ReferenceLine y={0} stroke="var(--muted)" />
            <Tooltip {...TIP} formatter={(v) => [`${Number(v).toFixed(0)} mn`, '20 sessions']} />
            <Line dataKey="net20" stroke={COMPARE_COLORS[0]} strokeWidth={2} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer></div>
      </figure>
    </div>
  )
}

export default function Flows() {
  const [d, setD] = useState<FL | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { api.flows().then(setD).catch(e => setErr(String(e.message ?? e))) }, [])
  if (err) return <div className="p-3"><ErrorBox msg={err} /></div>
  if (!d) return <Spinner label="Reading the flows…" />
  const c = d.crossings, f = d.foreign
  const dayValue = c.rows.reduce((a, r) => a + r.value, 0)
  return (
    <div className="mx-auto max-w-[1700px] space-y-2 px-3 py-3">
      <section className="card">
        <div className="panel-title"><h1 className="flex-1">FLOW · Crossings and foreign flow</h1></div>
        <div className="grid grid-cols-2 gap-2 p-2 sm:grid-cols-4">
          <Stat label={`Crossings ${c.day ?? ''}`} value={String(c.rows.length)} sub={`about LKR ${mn(dayValue)} at the close`} />
          <Stat label="Unusual" value={String(c.rows.filter(r => r.unusual).length)} sub={`${d.unusual_mult}× a stock's usual size`} tone={c.rows.some(r => r.unusual) ? 'warn' : undefined} />
          <Stat label={`Foreign net ${f.last?.date ?? ''}`} value={mn(f.last?.net)} tone={f.last ? (f.last.net >= 0 ? 'bull' : 'bear') : undefined} sub={`5 sessions ${mn(f.net_5)}`} />
          <Stat label="Foreign net, 20 sessions" value={mn(f.net_20)} tone={f.net_20 != null ? (f.net_20 >= 0 ? 'bull' : 'bear') : undefined} sub="whole market" />
        </div>
      </section>
      <div className="grid gap-2 xl:grid-cols-2 [&>*]:min-w-0">
        <Section title={<>Crossings <span className="font-normal normal-case text-muted">negotiated block trades, {c.day ?? 'none stored yet'}</span></>}>
          {c.rows.length === 0 ? <p className="text-[12px] text-muted">No crossings stored for the latest session yet.</p> : (
            <div className="scroll-thin overflow-x-auto">
              <table className="bb-table num w-full text-[12px]" aria-label="Today's crossings">
                <thead><tr><th className="text-left">Stock</th><th className="text-right">Shares</th><th className="text-right">Trades</th><th className="text-right">≈ LKR</th><th className="text-right">Of day's volume</th><th className="text-right">Vs usual</th></tr></thead>
                <tbody>{c.rows.map(r => (
                  <tr key={r.symbol} className={r.mine ? 'bg-panel-2' : ''}>
                    <td className="text-left"><Link to={`/quote/${r.symbol}`} className="text-amber hover:underline" title={r.name ?? undefined}>{ticker(r.symbol)}</Link>{r.mine && <span className="ml-1 text-[10px] text-muted">yours</span>}
                      {r.unusual && <span className="ml-1 text-[10px] text-warn">unusual</span>}</td>
                    <td className="text-right">{r.shares.toLocaleString()}</td><td className="text-right">{r.trades ?? '–'}</td><td className="text-right"><b>{mn(r.value)}</b></td>
                    <td className="text-right">{r.share_of_volume == null ? '–' : `${Math.round(r.share_of_volume * 100)}%`}</td>
                    <td className="text-right">{r.vs_usual == null ? <span className="text-muted">new</span> : `${r.vs_usual.toFixed(1)}×`}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
          {c.week.length > 0 && <>
            <div className="label mt-3">This week{c.week_from ? ` (from ${c.week_from})` : ''}</div>
            <div className="mt-1 flex flex-wrap gap-1.5 text-[12px]">{c.week.map(w => (
              <Link key={w.symbol} to={`/quote/${w.symbol}`} className={`chip border border-line !normal-case ${w.mine ? 'bg-panel-3' : 'bg-panel-2'}`}>
                <b className="text-amber">{ticker(w.symbol)}</b>&nbsp;<span className="num">{mn(w.value)}</span>{w.days > 1 && <span className="ml-1 text-[10px] text-muted">{w.days} days</span>}</Link>))}</div>
          </>}
          <p className="mt-2 text-[11px] text-muted">From the CSE's trade summary each evening ({c.history_days} session{c.history_days === 1 ? '' : 's'} stored so far; "vs usual" needs 3 or more earlier crossings in that stock). The crossing price isn't published, so the value is the shares × the day's close. Crossings are often a large holder selling to another, a fund rebalancing, or a deal being done.</p>
        </Section>
        <Section title={<>Foreign investors <span className="font-normal normal-case text-muted">whole market</span></>}>
          <Foreign f={f} />
          <p className="mt-2 text-[11px] text-muted">The CSE publishes foreign purchases and sales for the whole market only; it doesn't publish them per company (its company records leave foreign holdings empty), so there is no per-stock foreign flow here.</p>
        </Section>
      </div>
    </div>
  )
}
