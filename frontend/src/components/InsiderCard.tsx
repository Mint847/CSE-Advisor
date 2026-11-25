// A stock's director dealings (last two years) and ownership notices, for DES and the quote card. Nothing shows when there
// are none. From the CSE's "Dealings by Directors" announcements, read for the whole market.
import { useEffect, useState } from 'react'
import { api, type InsiderCardData } from '../api'
import { Section } from './ui'

const lkr = (v: number) => `LKR ${Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: 0 })}`

export default function InsiderCard({ symbol }: { symbol: string }) {
  const [d, setD] = useState<InsiderCardData | null>(null)
  const [all, setAll] = useState(false)
  useEffect(() => { setD(null); api.insiderCard(symbol).then(setD).catch(() => {}) }, [symbol])
  if (!d || (!d.trades.length && !d.ownership.length)) return null
  const shown = all ? d.trades : d.trades.slice(0, 6)
  const net = (v: number) => <b className={v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : 'text-fg'}>{v > 0 ? 'bought ' : v < 0 ? 'sold ' : ''}{v ? lkr(v) : 'none'}</b>
  return (
    <Section title={<>Directors' dealings <span className="font-normal normal-case text-muted">net: 90 days {d.net_90 >= 0 ? '+' : '−'}{lkr(d.net_90)} · a year {d.net_365 >= 0 ? '+' : '−'}{lkr(d.net_365)}</span></>}>
      {d.trades.length > 0 && <>
        <p className="mb-1 text-[12px]">Directors, net: last 90 days {net(d.net_90)}; last year {net(d.net_365)}.</p>
        <div className="scroll-thin overflow-x-auto">
          <table className="bb-table num w-full text-[12px]" aria-label="Director dealings">
            <thead><tr><th className="text-left">Announced</th><th className="text-left">Director</th><th className="text-left">Side</th><th className="text-right">Shares</th><th className="text-right">Price</th><th className="text-right">Value</th></tr></thead>
            <tbody>{shown.map((t, i) => (
              <tr key={`${t.announcement_id}:${i}`}><td className="text-left">{t.announced}</td>
                <td className="max-w-[220px] truncate text-left" title={t.role ?? undefined}>{t.director}{t.own_account === false ? <span className="text-[10px] text-muted"> (related)</span> : ''}</td>
                <td className={`text-left ${t.side === 'buy' ? 'text-bull' : 'text-bear'}`}>{t.side === 'buy' ? 'Bought' : 'Sold'}</td>
                <td className="text-right">{t.qty.toLocaleString()}</td><td className="text-right">{t.price.toFixed(2)}</td><td className="text-right">{t.value.toLocaleString(undefined, { maximumFractionDigits: 0 })}</td></tr>
            ))}</tbody>
          </table>
        </div>
        {d.trades.length > 6 && <button className="btn mt-1 !py-0 text-[11px]" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${d.trades.length}`}</button>}
      </>}
      {d.ownership.length > 0 && (
        <ul className="mt-2 space-y-0.5 border-t border-line pt-2 text-[12px]">
          {d.ownership.map(o => <li key={o.announcement_id}><span className="num text-muted">{o.announced}</span> <span className="text-amber">{o.category.toLowerCase()}</span> {o.label ?? ''}
            {o.url && <a className="ml-1 text-[11px] text-muted hover:text-amber" href={`https://cdn.cse.lk/${o.url}`} target="_blank" rel="noreferrer noopener">document</a>}</li>)}
        </ul>
      )}
      <p className="mt-2 text-[11px] text-muted">From the CSE's "Dealings by Directors" announcements (the past year read once, then each evening). "Related" = not the director's own account. On the INSD page: what followed past insider buying.</p>
    </Section>
  )
}
