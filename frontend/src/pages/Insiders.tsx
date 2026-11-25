// INSD: director dealings and ownership changes for every listed company. Net buying ranked, the latest trades, the
// ownership notices (mandatory offers, placements, stake disclosures), and what followed past insider buying. Display only.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ticker, type InsiderRank, type Insiders as IN } from '../api'
import { useSort } from '../components/sort'
import { ErrorBox, Section, Spinner } from '../components/ui'

const mn = (v: number) => Math.abs(v) < 1e6 ? `${v < 0 ? '−' : ''}${Math.round(Math.abs(v) / 1e3).toLocaleString()} k` : `${v < 0 ? '−' : ''}${(Math.abs(v) / 1e6).toLocaleString(undefined, { maximumFractionDigits: 1 })} mn`
const pct = (v: number | null | undefined, nd = 1) => v == null ? '–' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(nd)}%`
const WINDOWS: [number, string][] = [[30, '30 days'], [90, '90 days'], [365, '1 year']]

function Ranking({ rows }: { rows: InsiderRank[] }) {
  const get = useMemo(() => ({ symbol: (r: InsiderRank) => r.symbol, net: (r: InsiderRank) => r.net, bought: (r: InsiderRank) => r.bought, sold: (r: InsiderRank) => r.sold,
    mcap: (r: InsiderRank) => r.of_mcap, last: (r: InsiderRank) => r.last }), [])
  const { rows: sorted, th } = useSort(rows, get, { key: 'net', dir: -1 })
  return (
    <div className="scroll-thin max-h-[460px] overflow-auto">
      <table className="bb-table num w-full text-[12px]" aria-label="Net director buying">
        <thead className="sticky top-0 bg-panel"><tr>{th('symbol', 'Stock', 'text-left', true)}{th('net', 'Net (LKR)', 'text-right')}{th('bought', 'Bought', 'text-right')}
          {th('sold', 'Sold', 'text-right')}<th className="text-right">Directors</th>{th('mcap', 'Of mkt cap', 'text-right')}{th('last', 'Latest', 'text-left')}</tr></thead>
        <tbody>{sorted.map(r => (
          <tr key={r.symbol} className={r.mine ? 'bg-panel-2' : ''}>
            <td className="text-left"><Link to={`/quote/${r.symbol}`} className="text-amber hover:underline" title={r.name ?? undefined}>{ticker(r.symbol)}</Link>{r.mine && <span className="ml-1 text-[10px] text-muted">yours</span>}</td>
            <td className={`text-right ${r.net > 0 ? 'text-bull' : r.net < 0 ? 'text-bear' : ''}`}><b>{mn(r.net)}</b></td>
            <td className="text-right">{r.bought ? mn(r.bought) : '–'}</td><td className="text-right">{r.sold ? mn(r.sold) : '–'}</td>
            <td className="text-right">{r.buyers ? <span className="text-bull">{r.buyers}↑</span> : ''} {r.sellers ? <span className="text-bear">{r.sellers}↓</span> : ''}</td>
            <td className="text-right">{r.of_mcap == null ? '–' : `${(r.of_mcap * 100).toFixed(2)}%`}</td><td className="text-left text-muted">{r.last}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  )
}

export default function Insiders() {
  const [days, setDays] = useState(90)
  const [d, setD] = useState<IN | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [mineOnly, setMineOnly] = useState(false)
  const load = useCallback(() => api.insiders(days).then(x => { setD(x); setErr(null) }).catch(e => setErr(String(e.message ?? e))), [days])
  useEffect(() => { load() }, [load])
  if (err) return <div className="p-3"><ErrorBox msg={err} /></div>
  if (!d) return <Spinner label="Reading the director dealings…" />
  const st = d.study
  const latest = d.latest.filter(t => !mineOnly || t.mine)
  return (
    <div className="mx-auto max-w-[1700px] space-y-2 px-3 py-3">
      <section className="card">
        <div className="panel-title flex-wrap">
          <h1 className="flex-1">INSD · Insiders <span className="font-normal normal-case text-muted">director dealings and ownership changes, every listed company</span></h1>
          <span className="flex gap-1 pr-2" role="radiogroup" aria-label="Window">{WINDOWS.map(([n, l]) => <button key={n} role="radio" aria-checked={days === n} className="btn !py-0 text-[11px]" onClick={() => setDays(n)}>{l}</button>)}</span>
        </div>
        <div className="grid gap-2 p-2 lg:grid-cols-2 [&>*]:min-w-0">
          <div className="border border-line bg-panel px-3 py-2 text-[12px]">
            <div className="label">What followed before</div>
            {(['buy', 'sell'] as const).map(side => (
              <p key={side} className="mt-1">After directors were net <b className={side === 'buy' ? 'text-bull' : 'text-bear'}>{side === 'buy' ? 'buyers' : 'sellers'}</b> (LKR {(st.min_net / 1e6).toFixed(0)} mn+ in a week), against the ASPI:{' '}
                {st.horizons.map(h => { const c = st[side][String(h)]
                  return <span key={h} className="mr-2 num">{h} sessions <b className={(c?.median ?? 0) >= 0 ? 'text-bull' : 'text-bear'}>{pct(c?.median)}</b> <span className="text-muted">(beat {c?.beat == null ? '–' : `${Math.round(c.beat * 100)}%`}, n {c?.n ?? 0})</span></span> })}</p>
            ))}
            <p className="mt-1 text-[11px] text-muted">Median change from the first close after the announcement, minus the ASPI over the same sessions; one year of dealings. If insider buying led the price, the median would be clearly above 0 and "beat" well over 50%.</p>
          </div>
          <div className="border border-line bg-panel px-3 py-2 text-[12px]">
            <div className="label">Ownership changes (90 days)</div>
            {d.ownership.length === 0 ? <p className="text-muted">None read yet: mandatory offers, private placements, share swaps and disclosures about a stake appear here as they are announced.</p> : (
              <ul className="scroll-thin mt-1 max-h-[150px] space-y-0.5 overflow-y-auto">{d.ownership.map(o => (
                <li key={`${o.announcement_id}:${o.symbol}`} className={o.mine ? 'text-fg' : ''}><span className="num text-muted">{o.announced}</span>{' '}
                  <Link to={`/quote/${o.symbol}`} className="text-amber hover:underline">{ticker(o.symbol)}</Link> <span className="text-muted">{o.category.toLowerCase()}</span> {o.label ?? ''}
                  {o.url && <a className="ml-1 text-[11px] text-muted hover:text-amber" href={`https://cdn.cse.lk/${o.url}`} target="_blank" rel="noreferrer noopener">document</a>}</li>))}</ul>
            )}
          </div>
        </div>
      </section>
      <div className="grid gap-2 xl:grid-cols-2 [&>*]:min-w-0">
        <Section title={<>Net director buying <span className="font-normal normal-case text-muted">last {days} days, by announcement</span></>}><Ranking rows={d.ranking} /></Section>
        <Section title={<>Latest dealings <span className="font-normal normal-case text-muted">last 30 days</span></>}
          right={<span className="flex gap-1 pr-2" role="radiogroup" aria-label="Which stocks">{([false, true] as const).map(m => <button key={String(m)} role="radio" aria-checked={mineOnly === m} className="btn !py-0 text-[11px]" onClick={() => setMineOnly(m)}>{m ? 'My stocks' : 'All'}</button>)}</span>}>
          <div className="scroll-thin max-h-[460px] overflow-auto">
            <table className="bb-table num w-full text-[12px]" aria-label="Latest director dealings">
              <thead className="sticky top-0 bg-panel"><tr><th className="text-left">Announced</th><th className="text-left">Stock</th><th className="text-left">Director</th><th className="text-left">Side</th><th className="text-right">Shares</th><th className="text-right">Price</th><th className="text-right">LKR</th></tr></thead>
              <tbody>{latest.map((t, i) => (
                <tr key={`${t.announcement_id}:${i}`} className={t.mine ? 'bg-panel-2' : ''}><td className="text-left text-muted">{t.announced}</td>
                  <td className="text-left"><Link to={`/quote/${t.symbol}`} className="text-amber hover:underline">{ticker(t.symbol)}</Link></td>
                  <td className="max-w-[200px] truncate text-left" title={t.role ?? undefined}>{t.director}</td>
                  <td className={`text-left ${t.side === 'buy' ? 'text-bull' : 'text-bear'}`}>{t.side === 'buy' ? 'Bought' : 'Sold'}</td>
                  <td className="text-right">{t.qty.toLocaleString()}</td><td className="text-right">{t.price.toFixed(2)}</td><td className="text-right">{mn(t.value)}</td></tr>
              ))}</tbody>
            </table>
            {latest.length === 0 && <p className="p-2 text-[12px] text-muted">No dealings in this window.</p>}
          </div>
        </Section>
      </div>
      <p className="px-1 text-[11px] text-muted">From the CSE's "Dealings by Directors" announcements, typed by the CSE (director, acquisition or disposal, shares, price). A year of history was read once; new ones each evening. Ownership changes: from when this page was added. Directors sell for many reasons (tax, estate, diversification), and large disposals are often planned. Not advice.</p>
    </div>
  )
}
