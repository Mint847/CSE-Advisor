// DVD: dividends for every listed company. What goes ex-dividend (XD) or pays out in the next weeks, every company ranked
// by its dividend yield over the last 12 months, and how much of a dividend usually comes off the price on XD day.
// From cse.lk's own announcements (the whole market each evening, plus a one-time backfill). Display only.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ticker, type DividendRank, type DividendRow, type Dividends as DV } from '../api'
import { useSession } from '../auth/session'
import { useSort } from '../components/sort'
import { ErrorBox, Section, Spinner, Stat } from '../components/ui'

const pct = (v: number | null | undefined, nd = 2) => v == null || !Number.isFinite(v) ? '–' : `${(v * 100).toFixed(nd)}%`
const lkr = (v: number | null | undefined) => v == null ? '–' : v.toLocaleString(undefined, { maximumFractionDigits: 2 })
const day = (iso: string | null | undefined, wd = true) => iso ? new Date(iso + 'T00:00:00').toLocaleDateString('en-GB', { ...(wd ? { weekday: 'short' } : {}), day: '2-digit', month: 'short' }) : '–'
const WINDOWS: [number, string][] = [[30, '30 days'], [60, '60 days'], [120, '120 days']]

function Upcoming({ rows, tax }: { rows: DividendRow[]; tax: number }) {
  const [mineOnly, setMineOnly] = useState(false)
  const shown = rows.filter(r => !mineOnly || r.mine)
  return (
    <Section title={<>Coming up <span className="font-normal normal-case text-muted">buy before the XD date to get the dividend</span></>}
      right={<span className="flex gap-1 pr-2" role="radiogroup" aria-label="Which stocks">
        {([false, true] as const).map(m => <button key={String(m)} role="radio" aria-checked={mineOnly === m} className="btn !py-0 text-[11px]" onClick={() => setMineOnly(m)}>{m ? 'My stocks' : 'All'}</button>)}
      </span>}>
      {shown.length === 0 ? <p className="text-[12px] text-muted">{mineOnly ? 'None of your stocks goes ex-dividend or pays out in this window.' : 'No dividends announced for this window yet.'}</p> : (
        <div className="scroll-thin overflow-x-auto">
          <table className="bb-table num w-full text-[12px]" aria-label="Upcoming dividends">
            <thead><tr><th className="text-left">Next</th><th className="text-left">Stock</th><th className="text-right">LKR / share</th><th className="text-right">Of the price</th>
              <th className="text-left">XD</th><th className="text-left">Last day to buy</th><th className="text-left">Paid</th><th className="text-left">Which</th></tr></thead>
            <tbody>{shown.map(r => (
              <tr key={`${r.symbol}:${r.xd}:${r.dps}`} className={r.mine ? 'bg-panel-2' : ''}>
                <td className="text-left">{r.stage === 'xd'
                  ? <><b className="text-amber">XD</b> <span className="text-muted">in {r.sessions_to_xd} session{r.sessions_to_xd === 1 ? '' : 's'}</span></>
                  : <><b className="text-bull">Paid</b> <span className="text-muted">{day(r.payment)}</span></>}</td>
                <td className="text-left"><Link to={`/quote/${r.symbol}`} className="text-amber hover:underline" title={r.name ?? undefined}>{ticker(r.symbol)}</Link>{r.mine && <span className="ml-1 text-[10px] text-muted">yours</span>}</td>
                <td className="text-right"><b className="text-fg">{r.dps.toFixed(2)}</b></td>
                <td className="text-right" title={`${pct(r.yield != null ? r.yield * (1 - tax / 100) : null)} after ${tax}% tax`}>{pct(r.yield)}</td>
                <td className="text-left">{day(r.xd)}</td>
                <td className="text-left text-muted">{r.stage === 'xd' ? day(r.last_cum_day) : '–'}</td>
                <td className="text-left text-muted">{day(r.payment)}</td>
                <td className="text-left text-muted">{r.label ?? ''}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      <p className="mt-2 text-[11px] text-muted">Sessions are weekdays (the CSE's holidays ahead aren't known). "Of the price": this dividend against the latest close, before the {tax}% withholding tax.</p>
    </Section>
  )
}

function Ranking({ rows }: { rows: DividendRank[] }) {
  const [sector, setSector] = useState('')
  const sectors = useMemo(() => [...new Set(rows.map(r => r.sector).filter(Boolean) as string[])].sort(), [rows])
  const base = useMemo(() => rows.filter(r => r.ttm_dps && (!sector || r.sector === sector)), [rows, sector])
  const get = useMemo(() => ({ symbol: (r: DividendRank) => r.symbol, y: (r: DividendRank) => r.yield, dps: (r: DividendRank) => r.ttm_dps,
    n: (r: DividendRank) => r.count, price: (r: DividendRank) => r.price, last: (r: DividendRank) => r.last_xd, next: (r: DividendRank) => r.next_xd }), [])
  const { rows: sorted, th } = useSort(base, get, { key: 'y', dir: -1 })
  return (
    <Section title={<>Dividend yield ranking <span className="font-normal normal-case text-muted">cash dividends with an XD date in the last 12 months ÷ the latest close</span></>}
      right={<select className="input mr-2 !py-0 text-[11px]" aria-label="Sector" value={sector} onChange={e => setSector(e.target.value)}>
        <option value="">All sectors</option>{sectors.map(s => <option key={s} value={s}>{s}</option>)}</select>}>
      <div className="scroll-thin max-h-[520px] overflow-auto">
        <table className="bb-table num w-full text-[12px]" aria-label="Dividend yield ranking">
          <thead className="sticky top-0 bg-panel"><tr>{th('symbol', 'Stock', 'text-left', true)}{th('y', 'Yield', 'text-right')}{th('dps', 'LKR / share (12m)', 'text-right')}
            {th('n', 'Payments', 'text-right')}{th('price', 'Price', 'text-right')}{th('last', 'Last XD', 'text-left')}{th('next', 'Next XD', 'text-left')}<th className="text-left">Sector</th></tr></thead>
          <tbody>{sorted.map(r => (
            <tr key={r.symbol}>
              <td className="text-left"><Link to={`/quote/${r.symbol}`} className="text-amber hover:underline" title={r.name ?? undefined}>{ticker(r.symbol)}</Link></td>
              <td className="text-right"><b className="text-fg">{pct(r.yield)}</b></td><td className="text-right">{r.ttm_dps?.toFixed(2) ?? '–'}</td>
              <td className="text-right">{r.count}</td><td className="text-right">{lkr(r.price)}</td>
              <td className="text-left text-muted">{r.last_xd ?? '–'}</td><td className="text-left">{r.next_xd ? <span className="text-amber">{r.next_xd}</span> : '–'}</td>
              <td className="max-w-[180px] truncate text-left text-muted">{r.sector ?? ''}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <p className="mt-2 text-[11px] text-muted">A high yield can mean a one-off special dividend or a falling price: check the payments column and the company. Before tax.</p>
    </Section>
  )
}

export default function Dividends() {
  const admin = useSession().profile?.admin ?? true
  const [days, setDays] = useState(60)
  const [d, setD] = useState<DV | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => api.dividends(days).then(x => { setD(x); setErr(null) }).catch(e => setErr(String(e.message ?? e))), [days])
  useEffect(() => { load() }, [load])
  if (err) return <div className="p-3"><ErrorBox msg={err} /></div>
  if (!d) return <Spinner label="Reading the dividends…" />
  const mineSoon = d.upcoming.filter(r => r.mine && r.stage === 'xd').length
  const st = d.study
  return (
    <div className="mx-auto max-w-[1700px] space-y-2 px-3 py-3">
      <section className="card">
        <div className="panel-title flex-wrap">
          <h1 className="flex-1">DVD · Dividends <span className="font-normal normal-case text-muted">every listed company</span></h1>
          <span className="flex gap-1 pr-2" role="radiogroup" aria-label="Window">{WINDOWS.map(([n, l]) => <button key={n} role="radio" aria-checked={days === n} className="btn !py-0 text-[11px]" onClick={() => setDays(n)}>{l}</button>)}</span>
          {admin && <button className="btn !py-0.5" disabled={busy} onClick={async () => { setBusy(true); try { await api.dividendsRefresh(); window.setTimeout(load, 20_000) } finally { setBusy(false) } }}>{busy ? 'Reading…' : 'Update now'}</button>}
        </div>
        <div className="grid grid-cols-2 gap-2 p-2 sm:grid-cols-4">
          <Stat label="Going XD / paying" value={String(d.upcoming.length)} sub={`next ${d.days} days`} />
          <Stat label="Your stocks going XD" value={String(mineSoon)} sub="watchlists and portfolio" tone={mineSoon ? 'warn' : undefined} />
          <Stat label="XD-day drop (market)" value={st.median_ratio == null ? '–' : `${Math.round(st.median_ratio * 100)}%`}
                sub={st.n ? `of the dividend, median of ${st.n}` : 'builds up as history loads'} />
          <Stat label="History loaded" value={d.backfill.finished ? 'complete' : `${d.backfill.done} / ${d.backfill.of}`}
                sub={d.backfill.finished ? `${d.dividends_stored.toLocaleString()} dividends stored` : 'companies read so far (a one-time backfill)'} />
        </div>
      </section>
      <Upcoming rows={d.upcoming} tax={d.tax_pct} />
      <Ranking rows={d.ranking} />
      <p className="px-1 text-[11px] text-muted">
        From the CSE's own announcements: the whole market's last week each evening, and each company's history once (3 years of dividends).
        XD-day drop: the close before XD against the XD day's close, as a share of the dividend (dividends of at least 1% of the price; {st.share_full != null ? `${Math.round(st.share_full * 100)}% of them dropped by 90% or more of the dividend` : ''}).
        On the CSE the drop is often smaller than the dividend{st.median_ratio != null ? ` (median ${Math.round(st.median_ratio * 100)}%)` : ''}, but it varies a lot from one stock and day to the next (the whole market moves that day too), and the dividend is taxed at {d.tax_pct}%. A record of the past, not advice.
      </p>
    </div>
  )
}
