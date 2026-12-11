// WORK panels: each widget shows one thing for a ticker, or lets you pick one (watchlist, positions, dividends).
// Most reuse the app's own components; the chart is a light candle chart of the daily history.
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { CandlestickSeries, ColorType, createChart, type Time } from 'lightweight-charts'
import { api, fmt, ticker, type DividendRow, type FeedItem, type PositionRow, type QuoteCard, type WatchItem } from '../api'
import InsiderCard from '../components/InsiderCard'
import { KeyStatsStrip } from '../components/KeyStats'
import MarketTimers from '../components/MarketTimers'
import PeerTable from '../components/PeerTable'
import RatesCard from '../components/RatesCard'
import AskPage from '../pages/Ask'
import type { Widget } from './layout'

const css = (v: string) => getComputedStyle(document.documentElement).getPropertyValue(v).trim()
const pct = (v: number | null | undefined) => v == null ? '–' : `${v >= 0 ? '+' : ''}${v.toFixed(2)}%`
const tone = (v: number | null | undefined) => v == null ? 'text-muted' : v >= 0 ? 'text-bull' : 'text-bear'
const Msg = ({ children }: { children: React.ReactNode }) => <p className="p-2 text-[12px] text-muted">{children}</p>

function useLoad<T>(fn: () => Promise<T>, deps: unknown[]): { d: T | null; err: string | null } {
  const [d, setD] = useState<T | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    setD(null); setErr(null)
    fn().then(x => { if (live) setD(x) }).catch(e => { if (live) setErr(String(e?.message ?? e)) })
    return () => { live = false }
  }, deps) // eslint-disable-line react-hooks/exhaustive-deps
  return { d, err }
}

function ChartW({ symbol }: { symbol: string }) {
  const el = useRef<HTMLDivElement>(null)
  const ins = symbol.startsWith('^')                    // an index, currency or commodity (^ASPI, ^USDLKR)
  const { d, err } = useLoad(() => ins ? api.secCandles(symbol.slice(1), '1D') : api.candles(symbol, '1D'), [symbol])
  useEffect(() => {
    if (!el.current || !d?.bars.length) return
    const c = createChart(el.current, {
      autoSize: true, layout: { background: { type: ColorType.Solid, color: css('--bg') || '#000' }, textColor: css('--muted'), fontSize: 10,
        fontFamily: '"IBM Plex Mono", monospace', attributionLogo: false },
      grid: { vertLines: { visible: false }, horzLines: { color: css('--chart-grid') } },
      rightPriceScale: { borderVisible: false }, timeScale: { borderVisible: false },
    })
    const s = c.addSeries(CandlestickSeries, { upColor: css('--bull') || '#4af6c3', downColor: css('--bear') || '#ff433d', borderVisible: false,
      wickUpColor: css('--bull') || '#4af6c3', wickDownColor: css('--bear') || '#ff433d' })
    s.setData(d.bars.slice(-260).map(b => ({ time: b.time as Time, open: b.open, high: b.high, low: b.low, close: b.close })))
    c.timeScale().fitContent()
    return () => c.remove()
  }, [d])
  if (err) return <Msg>No chart for {ticker(symbol)}: {/404/.test(err) ? 'it is not on any of your lists (add it to chart it)' : err}.</Msg>
  if (!d) return <Msg>Loading…</Msg>
  return (
    <div className="flex h-full min-h-[140px] flex-col">
      <div className="flex items-baseline gap-2 px-2 text-[11px]"><Link to={ins ? `/sec/${symbol.slice(1)}` : `/stock/${symbol}`} className="font-semibold text-amber hover:underline">{ins ? symbol.slice(1) : ticker(symbol)}</Link>
        <span className="num text-fg">{fmt(d.bars.at(-1)?.close)}</span><span className="text-muted">daily, last year</span></div>
      <div ref={el} className="min-h-0 flex-1" role="img" aria-label={`${ticker(symbol)} daily candles`} />
    </div>
  )
}

function QuoteW({ symbol }: { symbol: string }) {
  const { d, err } = useLoad<QuoteCard>(() => api.quoteCard(symbol), [symbol])
  if (err) return <Msg>{err}</Msg>
  if (!d) return <Msg>Loading…</Msg>
  const q = d.quote
  return (
    <div className="space-y-1 p-2 text-[12px]">
      <div className="flex flex-wrap items-baseline gap-x-2"><Link to={`/stock/${symbol}`} className="font-semibold text-amber hover:underline">{ticker(symbol)}</Link>
        <span className="truncate text-muted">{q.name}</span></div>
      <div className="flex items-baseline gap-2 num"><b className="text-[18px] text-fg">{fmt(q.price)}</b><span className={tone(q.change_pct)}>{pct(q.change_pct)}</span></div>
      <KeyStatsStrip k={d.stats} />
    </div>
  )
}

function NewsW({ symbol }: { symbol: string }) {
  const { d, err } = useLoad(() => api.feed({ scope: 'all', kind: 'all', tone: 'all', q: '', days: 30, symbol }), [symbol])
  if (err) return <Msg>{err}</Msg>
  if (!d) return <Msg>Loading…</Msg>
  if (!d.items.length) return <Msg>No news or announcements for {ticker(symbol)} in 30 days.</Msg>
  return (
    <ul className="space-y-1 p-2 text-[12px]">{d.items.slice(0, 30).map((it: FeedItem) => (
      <li key={it.id}><span className="num text-[10px] text-muted">{it.at?.slice(5, 10)}</span> <span className={it.type === 'announcement' ? 'text-amber' : 'text-fg'}>{it.type === 'announcement' ? 'CSE' : it.source}</span>{' '}
        {it.link ? <a href={it.link} target="_blank" rel="noreferrer noopener" className="hover:underline">{it.title}</a> : it.title}</li>
    ))}</ul>
  )
}

function Pickable({ rows, onPick, current }: { rows: { symbol: string; right: React.ReactNode; sub?: string }[]; onPick: (s: string) => void; current: string }) {
  return (
    <ul className="divide-y divide-line text-[12px]" role="listbox" aria-label="Pick a stock">{rows.map(r => (
      <li key={r.symbol} role="option" aria-selected={r.symbol === current}>
        <button className={`flex w-full items-baseline gap-2 px-2 py-1 text-left hover:bg-panel-2 ${r.symbol === current ? 'bg-panel-2' : ''}`} onClick={() => onPick(r.symbol)}>
          <b className="w-20 shrink-0 text-amber">{ticker(r.symbol)}</b><span className="min-w-0 flex-1 truncate text-muted">{r.sub ?? ''}</span>{r.right}
        </button></li>
    ))}</ul>
  )
}

function WatchlistW({ onPick, current }: { onPick: (s: string) => void; current: string }) {
  const { d, err } = useLoad<WatchItem[]>(() => api.watchlist(), [])
  if (err) return <Msg>{err}</Msg>
  if (!d) return <Msg>Loading…</Msg>
  if (!d.length) return <Msg>Your watchlist is empty.</Msg>
  return <Pickable current={current} onPick={onPick} rows={d.map(w => ({ symbol: w.symbol, sub: w.verdict ?? '',
    right: <span className="num"><span className="text-fg">{fmt(w.price)}</span> <span className={tone(w.change_pct)}>{pct(w.change_pct)}</span></span> }))} />
}

function PositionsW({ onPick, current }: { onPick: (s: string) => void; current: string }) {
  const { d, err } = useLoad<PositionRow[]>(() => api.positions(), [])
  if (err) return <Msg>{err}</Msg>
  if (!d) return <Msg>Loading…</Msg>
  const open = d.filter(p => !p.closed)
  if (!open.length) return <Msg>No open positions.</Msg>
  return <Pickable current={current} onPick={onPick} rows={open.map(p => {
    const ch = p.price != null ? (p.price / p.entry_price - 1) * 100 : null
    return { symbol: p.symbol, sub: `${p.quantity.toLocaleString()} @ ${fmt(p.entry_price)}`, right: <span className={`num ${tone(ch)}`}>{pct(ch)}</span> }
  })} />
}

function DividendsW({ onPick, current }: { onPick: (s: string) => void; current: string }) {
  const { d, err } = useLoad(() => api.dividends(30), [])
  if (err) return <Msg>{err}</Msg>
  if (!d) return <Msg>Loading…</Msg>
  const rows = [...d.upcoming].sort((a: DividendRow, b: DividendRow) => Number(!!b.mine) - Number(!!a.mine))
  if (!rows.length) return <Msg>No dividends going XD in the next 30 days.</Msg>
  return <Pickable current={current} onPick={onPick} rows={rows.map(r => ({ symbol: r.symbol, sub: `${r.stage === 'xd' ? `XD ${r.xd.slice(5)}` : `paid ${r.payment?.slice(5)}`}${r.mine ? ' · yours' : ''}`,
    right: <span className="num text-fg">{r.dps.toFixed(2)}</span> }))} />
}

export function WidgetBody({ w, symbol, onPick }: { w: Widget; symbol: string; onPick: (s: string) => void }) {
  switch (w) {
    case 'chart': return <ChartW symbol={symbol} />
    case 'quote': return <QuoteW symbol={symbol} />
    case 'news': return <NewsW symbol={symbol} />
    case 'insiders': return <><InsiderCard symbol={symbol} /><p className="p-2 text-[11px] text-muted">Director dealings and ownership notices for {ticker(symbol)} (none shown when there have been none in two years).</p></>
    case 'peers': return <PeerTable symbol={symbol} />
    case 'watchlist': return <WatchlistW onPick={onPick} current={symbol} />
    case 'positions': return <PositionsW onPick={onPick} current={symbol} />
    case 'dividends': return <DividendsW onPick={onPick} current={symbol} />
    case 'timers': return <MarketTimers />
    case 'rates': return <RatesCard />
    case 'ask': return <AskPage />
  }
}
