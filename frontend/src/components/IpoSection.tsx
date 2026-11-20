// GLB page: upcoming and recent IPOs (big deals and your watch list), the watch list editor, and the world stocks' report
// calendar. IPO dates slip and deals get pulled: everything before pricing is "expected".
import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type IpoList, type IpoRow, type WorldCalRow } from '../api'
import { when } from './Inbox'
import { Ccy, ErrorBox } from './ui'
import { big, worldUrl } from '../pages/Global'

const usd = (v: number | null | undefined) => v == null ? '–' : `$${big(v)}`
const STATUS: Record<IpoRow['status'], string> = { filed: 'filed', expected: 'expected', priced: 'priced', trading: 'trading', withdrawn: 'withdrawn' }

function range(r: IpoRow) {
  if (r.price != null) return <b className="text-fg">${r.price.toFixed(2)}</b>
  if (r.price_low != null) return <span>${r.price_low.toFixed(2)}–${r.price_high?.toFixed(2)}</span>
  return <span className="text-muted">not set</span>
}

export function IpoStrip({ ipos }: { ipos: IpoRow[] }) {
  if (!ipos.length) return null
  return (
    <span className="flex min-w-0 flex-wrap items-center gap-x-3 text-[11px]">
      <a href="#ipos" className="label hover:text-amber">Next IPOs</a>
      {ipos.map(r => <span key={r.key} className="whitespace-nowrap"><b className="text-amber">{r.symbol ?? r.name}</b> <span className="text-muted">{r.date ?? r.status}{r.deal_usd ? ` · ${usd(r.deal_usd)}` : ''}</span></span>)}
    </span>
  )
}

export function WorldCalendar() {
  const [rows, setRows] = useState<WorldCalRow[] | null>(null)
  useEffect(() => { api.worldCalendar(30).then(r => setRows(r.rows)).catch(() => setRows([])) }, [])
  if (!rows) return null
  return (
    <section className="card mt-2">
      <div className="panel-title"><h2 className="flex-1">Reports due · next 30 days <span className="font-normal normal-case text-muted">GLB stocks; times in Colombo</span></h2></div>
      {rows.length === 0 ? <p className="p-3 text-[12px] text-muted">No GLB stock reports in the next 30 days (dates appear once TradingView has them).</p> : (
        <div className="scroll-thin overflow-x-auto">
          <table className="bb-table w-full text-[12px]">
            <thead><tr><th className="text-left">Date</th><th className="text-left">Stock</th><th className="text-left">When</th><th className="text-right">EPS estimate<Ccy c="USD" what="Estimates" /></th><th className="text-right">Revenue estimate</th></tr></thead>
            <tbody>{rows.map(r => (
              <tr key={r.symbol}>
                <td className="num whitespace-nowrap">{r.date}{r.days === 0 ? <b className="ml-1 text-amber">today</b> : r.days === 1 ? <span className="ml-1 text-amber">tomorrow</span> : null}</td>
                <td><Link to={`${worldUrl(r.symbol)}?tab=earn`} className="font-semibold text-amber hover:underline">{r.ticker}</Link> <span className="text-muted">{r.name}</span></td>
                <td className="whitespace-nowrap">{r.when}{r.colombo && <span className="text-muted"> · about {r.colombo}</span>}</td>
                <td className="text-right num">{r.eps_est != null ? r.eps_est.toFixed(4) : '–'}</td>
                <td className="text-right num">{r.rev_est != null ? big(r.rev_est) : '–'}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  )
}

export default function IpoSection({ admin }: { admin: boolean }) {
  const [d, setD] = useState<IpoList | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => api.ipos().then(x => { setD(x); setErr(null) }).catch(e => setErr(String(e.message ?? e))), [])
  useEffect(() => { load() }, [load])
  const add = async () => {
    if (!name.trim()) return
    setBusy(true)
    try { await api.ipoWatchAdd(name.trim()); setName(''); await load() } catch (e) { setErr(String((e as Error).message)) } finally { setBusy(false) }
  }
  const run = async () => { setBusy(true); try { await api.ipoRun(); await load() } catch (e) { setErr(String((e as Error).message)) } finally { setBusy(false) } }
  return (
    <section className="card mt-2" id="ipos">
      <div className="panel-title flex-wrap">
        <h2 className="flex-1">IPOs <span className="font-normal normal-case text-muted">deals of {d ? usd(d.min_deal_usd) : '…'} or more, and every name on your watch list · alerts at each stage (inbox + Telegram)</span></h2>
        {admin && <button className="btn !py-0.5" disabled={busy} onClick={run} title="Read the IPO calendar and the SEC filings now">{busy ? 'Checking…' : 'Check now'}</button>}
      </div>
      {err && <div className="p-2"><ErrorBox msg={err} /></div>}
      {d && (
        <div className="space-y-3 p-3">
          {(!d.sources.finnhub || !d.sources.sec) && (
            <p className="border border-warn/60 px-2 py-1.5 text-[12px] text-warn" role="status">
              {!d.sources.finnhub && <>The IPO calendar (every big US IPO, its price range and date) needs a free Finnhub key: FINNHUB_API_KEY in backend/.env. </>}
              {!d.sources.sec && <>The early warning for watched names (their S-1 filings, weeks ahead) needs SEC_CONTACT (your email) in backend/.env. </>}
              Then restart the app.
            </p>
          )}
          <div>
            <div className="label mb-1">Upcoming</div>
            {d.upcoming.length === 0 ? <p className="text-[12px] text-muted">None found yet.</p> : (
              <div className="scroll-thin overflow-x-auto">
                <table className="bb-table w-full text-[12px]">
                  <thead><tr><th className="text-left">Expected</th><th className="text-left">Company</th><th className="text-left">Ticker</th><th className="text-right">Price / range</th><th className="text-right">Size</th><th className="text-left">Status</th></tr></thead>
                  <tbody>{d.upcoming.map(r => (
                    <tr key={r.key}>
                      <td className="num whitespace-nowrap">{r.date ?? <span className="text-muted">not set</span>}</td>
                      <td className="!whitespace-normal">{r.name}{r.watched && <span className="chip ml-1 border border-amber/60 text-amber">watch list</span>}
                        {r.last_filing && <span className="block text-[10px] text-muted">{r.last_filing} filed {r.last_filing_date}{r.first_filed && r.first_filed !== r.last_filing_date ? ` · first filing ${r.first_filed}` : ''}{r.sec_url && <> · <a className="text-amber hover:underline" href={r.sec_url} target="_blank" rel="noreferrer">SEC</a></>}</span>}</td>
                      <td className="whitespace-nowrap">{r.symbol ? <b className="text-amber">{r.symbol}</b> : '–'} <span className="text-[10px] text-muted">{r.exchange ?? ''}</span></td>
                      <td className="text-right num">{range(r)}</td>
                      <td className="text-right num">{usd(r.deal_usd)}{r.shares ? <span className="block text-[10px] text-muted">{(r.shares / 1e6).toFixed(1)}M shares</span> : null}</td>
                      <td>{STATUS[r.status]}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            )}
          </div>
          {d.recent.length > 0 && (
            <div>
              <div className="label mb-1">Recently listed</div>
              <div className="scroll-thin overflow-x-auto">
                <table className="bb-table w-full text-[12px]">
                  <thead><tr><th className="text-left">First trade</th><th className="text-left">Company</th><th className="text-right">IPO price</th><th className="text-right">First open</th><th className="text-right">First close</th></tr></thead>
                  <tbody>{d.recent.map(r => (
                    <tr key={r.key}>
                      <td className="num">{r.date ?? '–'}</td>
                      <td>{r.glb ? <Link className="text-amber hover:underline" to={worldUrl(r.glb)}>{r.name}</Link> : r.name} <span className="text-[10px] text-muted">{r.glb ?? r.symbol}</span></td>
                      <td className="text-right num">{r.price != null ? `$${r.price.toFixed(2)}` : '–'}</td>
                      <td className="text-right num">{r.first_open != null ? `$${r.first_open.toFixed(2)}` : '–'}{r.price && r.first_open ? <span className={`ml-1 ${r.first_open >= r.price ? 'text-bull' : 'text-bear'}`}>{((r.first_open / r.price - 1) * 100).toFixed(1)}%</span> : null}</td>
                      <td className="text-right num">{r.first_close != null ? `$${r.first_close.toFixed(2)}` : '–'}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            </div>
          )}
          {d.smaller.length > 0 && <p className="text-[11px] text-muted">Smaller IPOs in the next two weeks (no alerts): {d.smaller.map(r => `${r.name} (${r.date}, ${usd(r.deal_usd)})`).join(' · ')}</p>}
          <div>
            <div className="label mb-1">Your IPO watch list <span className="font-normal normal-case text-muted">any IPO by these names alerts, whatever its size; their SEC filings are searched daily</span></div>
            <div className="flex flex-wrap items-center gap-1.5">
              {d.watch.map(w => (
                <span key={w.id} className="chip border border-line bg-panel-2 !normal-case !font-medium">{w.name}
                  {admin && <button className="ml-1 text-muted hover:text-bear" aria-label={`Remove ${w.name} from the IPO watch list`} onClick={async () => { await api.ipoWatchDelete(w.id); load() }}>✕</button>}</span>
              ))}
              {admin && (
                <form className="flex items-center gap-1" onSubmit={e => { e.preventDefault(); add() }}>
                  <input className="input w-36 !py-0.5 text-[12px]" value={name} onChange={e => setName(e.target.value)} placeholder="Company name" aria-label="Company to watch for an IPO" />
                  <button className="btn !py-0.5 text-[11px]" disabled={busy || !name.trim()}>Watch</button>
                </form>
              )}
            </div>
          </div>
          <p className="text-[11px] text-muted">From Finnhub’s IPO calendar{d.sources.calendar_at ? ` (read ${when(d.sources.calendar_at + 'Z')})` : ''} and SEC filings{d.sources.sec_at ? ` (searched ${when(d.sources.sec_at + 'Z')})` : ''}; the first trade from TradingView, after which the stock is added to GLB › New listings. Alerts: filed → price range → this week → the day before → priced → first trade. Dates slip and deals get pulled. Not advice.</p>
        </div>
      )}
    </section>
  )
}
