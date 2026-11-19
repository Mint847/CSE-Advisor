// FIL on a world stock (GLB): SEC filings (8-K items in words, insider trades, large holders) and the fundamentals table
// from the filings' XBRL data, annual and quarterly; other exchanges get TradingView's quarterly figures.
import { useEffect, useMemo, useState } from 'react'
import { api, type WorldFilings as WF, type WorldFundRow } from '../api'
import { f2 } from './EarningsCard'
import { ErrorBox, Section, Spinner } from './ui'
import { big } from '../pages/Global'

const pct = (v: number | null | undefined) => v == null ? '–' : `${(v * 100).toFixed(1)}%`
const KIND: Record<string, string> = { all: 'All', results: 'Results', reports: '10-K / 10-Q', insider: 'Insider (Form 4)', holders: 'Large holders', other: 'Other 8-K' }

function FundTable({ rows, labels, title }: { rows: WorldFundRow[]; labels: Record<string, string>; title: string }) {
  const keys = Object.keys(labels).filter(k => rows.some(r => (r as unknown as Record<string, unknown>)[k] != null))
  if (!rows.length) return null
  return (
    <div className="min-w-0">
      <div className="label mb-1">{title}</div>
      <div className="scroll-thin overflow-x-auto">
        <table className="bb-table num w-full text-[12px]" aria-label={title}>
          <thead><tr><th className="text-left">Period end</th>{keys.map(k => <th key={k} className="text-right">{labels[k]}</th>)}</tr></thead>
          <tbody>{rows.map(r => (
            <tr key={r.period_end}><td className="text-left">{r.period_end}</td>
              {keys.map(k => { const v = (r as unknown as Record<string, number | undefined>)[k]
                return <td key={k} className="text-right" title={r._derived?.includes(k) ? 'Fourth quarter: the year minus the first three quarters (there is no 10-Q for it)' : undefined}>
                  {v == null ? '–' : k === 'eps' ? v.toFixed(2) : big(v)}{r._derived?.includes(k) && <sup className="text-muted">Δ</sup>}</td> })}
            </tr>
          ))}</tbody>
        </table>
      </div>
    </div>
  )
}

export default function WorldFilings({ symbol }: { symbol: string }) {
  const [d, setD] = useState<WF | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [kind, setKind] = useState('all')
  useEffect(() => { setD(null); setErr(null); api.worldFilings(symbol).then(setD).catch(e => setErr(String(e.message ?? e))) }, [symbol])
  const shown = useMemo(() => (d?.filings ?? []).filter(f => kind === 'all' || (kind === 'results' && f.results) || (kind === 'reports' && /^(10-[KQ]|20-F)/.test(f.form))
    || (kind === 'insider' && f.insider) || (kind === 'holders' && /13[DG]/.test(f.form)) || (kind === 'other' && f.form.startsWith('8-K') && !f.results)), [d, kind])
  if (err) return <ErrorBox msg={err} />
  if (!d) return <Spinner label="Reading the filings…" />
  const fu = d.fundamentals, ra = fu?.ratios, ins = d.insiders
  return (
    <div className="space-y-2">
      {d.notes.length > 0 && <div className="card px-2.5 py-1.5 text-[12px] text-warn">{d.notes.map(n => <p key={n}>{n}</p>)}</div>}
      {fu && (
        <Section title={<>Fundamentals <span className="ml-2 font-normal normal-case text-muted">{fu.source === 'sec' ? 'as filed with the SEC (XBRL)' : 'TradingView'} · {fu.currency}{d.fiscal_year_end ? ` · year ends ${d.fiscal_year_end.slice(0, 2)}/${d.fiscal_year_end.slice(2)}` : ''}</span></>}>
          <div className="space-y-3">
            {ra && (
              <div className="flex flex-wrap gap-1.5 text-[12px]">
                {([['Revenue (TTM)', big(ra.revenue_ttm)], ['Net income (TTM)', big(ra.net_income_ttm)], ['Net margin', pct(ra.net_margin)], ['Return on equity', pct(ra.roe)],
                   ['Debt / equity', f2(ra.debt_to_equity)], ['Price / sales', f2(ra.ps)], ['Price / book', f2(ra.pb)], ['Cash flow / profit', f2(ra.cfo_to_profit)]] as [string, string][])
                  .filter(([, v]) => v !== '–').map(([k, v]) => <span key={k} className="chip bg-panel-3 !h-auto !normal-case !font-normal">{k}&nbsp;<b className="text-fg num">{v}</b></span>)}
                {ra.as_of && <span className="self-center text-[11px] text-muted">balance sheet as at {ra.as_of}</span>}
              </div>
            )}
            <FundTable rows={fu.quarters} labels={fu.labels} title="Quarters" />
            <FundTable rows={fu.years} labels={fu.labels} title="Years" />
            {fu.quarters.some(r => r._derived?.length) && <p className="text-[11px] text-muted">Δ = the fourth quarter, worked out as the year minus the first three (companies file no 10-Q for it).</p>}
          </div>
        </Section>
      )}
      {ins && (
        <Section title="Insider trades">
          {ins.source === 'finnhub' ? (
            <div className="text-[12px]">
              <p>Last {ins.days} days, open-market only: <b className="text-bull">{ins.buys} buy{ins.buys === 1 ? '' : 's'}</b> ({big(ins.buy_value)} USD) · <b className="text-bear">{ins.sells} sale{ins.sells === 1 ? '' : 's'}</b> ({big(ins.sell_value)} USD)</p>
              {ins.people.length > 0 && <ul className="mt-1 space-y-0.5 text-[11px]">{ins.people.map(p => <li key={p.name}>{p.name}: <span className={p.net >= 0 ? 'text-bull' : 'text-bear'}>{p.net >= 0 ? 'bought' : 'sold'} {big(Math.abs(p.net))}</span></li>)}</ul>}
              <p className="mt-1 text-[11px] text-muted">From Finnhub (Form 4 filings). Option exercises, gifts and tax withholding are left out. Planned sales (10b5-1) count as sales.</p>
            </div>
          ) : <p className="text-[12px]">{ins.forms} insider filings (Form 4) since {ins.since}; filter the list below by “Insider”. With a Finnhub key the buys and sells are added up here.</p>}
        </Section>
      )}
      {d.us && d.filings.length > 0 && (
        <Section title={<>SEC filings {d.sic && <span className="ml-2 font-normal normal-case text-muted">{d.sic}</span>}</>}
          right={d.sec_url && <a className="pr-2 text-[11px] text-amber hover:underline" href={d.sec_url} target="_blank" rel="noreferrer">all on sec.gov ↗</a>}>
          <div className="mb-2 flex flex-wrap gap-1" role="radiogroup" aria-label="Filing type">
            {Object.entries(KIND).map(([k, l]) => <button key={k} role="radio" aria-checked={kind === k} className="btn !py-0 text-[11px]" onClick={() => setKind(k)}>{l}</button>)}
          </div>
          <div className="scroll-thin overflow-x-auto">
            <table className="bb-table w-full text-[12px]">
              <thead><tr><th className="text-left">Filed</th><th className="text-left">Form</th><th className="text-left">What</th></tr></thead>
              <tbody>{shown.map(f => (
                <tr key={f.url + f.form + f.date}>
                  <td className="num whitespace-nowrap">{f.date}</td>
                  <td className="whitespace-nowrap"><a className="text-amber hover:underline" href={f.url} target="_blank" rel="noreferrer">{f.form}</a></td>
                  <td className="!whitespace-normal">{f.label}{f.items.length > 0 && <span className={f.results ? 'text-bull' : 'text-muted'}>: {f.items.join(', ')}</span>}{f.report_date && <span className="text-muted"> · for {f.report_date}</span>}</td>
                </tr>
              ))}
              {shown.length === 0 && <tr><td colSpan={3} className="p-3 text-center text-muted">None of this type among the latest filings.</td></tr>}</tbody>
            </table>
          </div>
        </Section>
      )}
      <p className="text-[11px] text-muted">SEC EDGAR is the US regulator's own free database; companies listed elsewhere (Korea, Japan…) don’t file there. Figures as filed, not adjusted. Not advice.</p>
    </div>
  )
}
