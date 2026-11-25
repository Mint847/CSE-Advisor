// RV: a stock against its peers (same industry, or the sector when the industry is small). Cheapest / dearest per column,
// the group median, and where this stock ranks. From the app's own earnings, dividends and price data; display only.
import { Fragment, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ticker, type PeerRow, type Peers } from '../api'
import { useSort } from './sort'
import { ErrorBox, Section, Spinner } from './ui'

type Col = { k: keyof PeerRow; label: string; fmt: (v: number) => string; lower?: boolean; title: string }
const pct = (v: number) => `${(v * 100).toFixed(1)}%`
const COLS: Col[] = [
  { k: 'pe', label: 'P/E', fmt: v => v.toFixed(1), lower: true, title: 'Price ÷ the last four checked quarters’ EPS' },
  { k: 'pbv', label: 'P/BV', fmt: v => v.toFixed(2), lower: true, title: 'Price ÷ the newest printed net assets per share' },
  { k: 'dy', label: 'Div. yield', fmt: pct, title: 'Cash dividends with an XD date in the last 12 months ÷ price, before tax' },
  { k: 'roe', label: 'ROE', fmt: pct, title: 'Last four quarters’ EPS ÷ net assets per share' },
  { k: 'eps_growth', label: 'EPS growth', fmt: pct, title: 'Last four quarters’ EPS against the four before' },
  { k: 'de', label: 'Debt / equity', fmt: v => v.toFixed(2), lower: true, title: 'TradingView’s latest quarter' },
  { k: 'ret_1y', label: '1 year', fmt: pct, title: 'Price change over a year' },
  { k: 'rate_beta', label: 'Rate move', fmt: v => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`, title: 'Average weekly move per +1 pp in T-bill yields (RATE page); only banks, finance companies and your stocks' },
]
const big = (v: number | null | undefined) => v == null ? '–' : v >= 1e9 ? `${(v / 1e9).toFixed(1)} bn` : `${(v / 1e6).toFixed(0)} mn`

export default function PeerTable({ symbol }: { symbol: string }) {
  const [d, setD] = useState<Peers | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { setD(null); api.peers(symbol).then(setD).catch(e => setErr(String(e.message ?? e))) }, [symbol])
  const rows = d?.rows ?? []
  const get = useMemo(() => Object.fromEntries([['symbol', (r: PeerRow) => r.symbol], ['mcap', (r: PeerRow) => r.mcap],
    ...COLS.map(c => [c.k, (r: PeerRow) => (r[c.k] as number | null | undefined) ?? null])]), [])
  const { rows: sorted, th } = useSort(rows, get, { key: 'mcap', dir: -1 })
  if (err) return <ErrorBox msg={err} />
  if (!d) return <Section title="Peers"><Spinner label="Comparing with its peers…" /></Section>
  if (!d.available) return <Section title="Peers"><p className="text-[12px] text-muted">{d.reason}</p></Section>
  const tone = (c: Col, r: PeerRow) => d.best?.[c.k as string] === r.symbol ? 'text-bull' : d.worst?.[c.k as string] === r.symbol ? 'text-bear' : ''
  return (
    <Section title={<>Peers · {d.group} <span className="font-normal normal-case text-muted">same {d.by}, {rows.length} companies by size</span></>}>
      {!!d.words?.length && <ul className="mb-2 space-y-0.5 text-[12px]">{d.words.map(w => <li key={w}>{w}</li>)}</ul>}
      <div className="scroll-thin overflow-x-auto">
        <table className="bb-table num w-full text-[12px]" aria-label="Peer comparison">
          <thead><tr>{th('symbol', 'Stock', 'text-left', true)}{th('mcap', 'Mkt cap', 'text-right')}
            {COLS.map(c => <Fragment key={c.k}>{th(c.k as string, c.label, 'text-right')}</Fragment>)}</tr></thead>
          <tbody>
            {sorted.map(r => (
              <tr key={r.symbol} className={r.symbol === symbol ? 'bg-panel-2' : ''}>
                <td className="text-left"><Link to={`/quote/${r.symbol}`} className={`hover:underline ${r.symbol === symbol ? 'font-semibold text-amber' : 'text-fg'}`} title={r.name ?? undefined}>{ticker(r.symbol)}</Link></td>
                <td className="text-right text-muted">{big(r.mcap)}</td>
                {COLS.map(c => { const v = r[c.k] as number | null | undefined
                  return <td key={c.k} className={`text-right ${tone(c, r)}`}>{v == null ? '–' : c.fmt(v)}{c.k === 'rate_beta' && v != null && !r.rate_clear ? <span className="text-[10px] text-muted">?</span> : ''}</td> })}
              </tr>
            ))}
            <tr className="border-t border-line text-muted"><td className="text-left">Median</td><td />
              {COLS.map(c => <td key={c.k} className="text-right">{d.median?.[c.k as string] == null ? '–' : c.fmt(d.median[c.k as string])}</td>)}</tr>
            {d.me && <tr className="text-muted"><td className="text-left" colSpan={2}>{ticker(symbol)} beats</td>
              {COLS.map(c => { const k = d.rank?.[c.k as string]; return <td key={c.k} className="text-right">{k ? `${k.better_than} of ${k.of}` : ''}</td> })}</tr>}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-[11px] text-muted">Green = cheapest or best in the group, red = dearest or worst (lower is better for P/E, P/BV and debt; higher for yield, ROE, growth). "Beats" = how many peers it is better than on that figure. Rate move "?" = no clear link. P/E: price ÷ the last four checked quarters’ EPS; P/BV: price ÷ the newest net assets per share; ROE: that EPS ÷ net assets per share; yield: 12 months of cash dividends, before tax.
        Groups follow TradingView's industry labels, which can put a conglomerate with unlike companies. Display only, not advice.</p>
    </Section>
  )
}
