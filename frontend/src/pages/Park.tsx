// PARK: where to keep money for a while: T-bills / bonds, bank FDs (your rates), dividend shares and a fund, compared on
// the same amount and period after tax and after inflation. Figures to compare, not advice.
import { useCallback, useEffect, useState } from 'react'
import { api, type FdRate, type Park as PK } from '../api'
import { ErrorBox, Section, Spinner } from '../components/ui'

const lkr = (v: number) => `LKR ${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
const LABEL: Record<number, string> = { 3: '3 months', 6: '6 months', 12: '1 year', 36: '3 years' }

function Rates({ saved, onSaved }: { saved: PK['saved']; onSaved: () => void }) {
  const [fd, setFd] = useState<FdRate[]>(saved.fd)
  const [fund, setFund] = useState(saved.fund == null ? '' : String(saved.fund))
  const [msg, setMsg] = useState<string | null>(null)
  const save = async () => {
    try { await api.parkRates({ fd: fd.filter(x => x.bank && x.rate > 0), fund: fund ? Number(fund) : null }); setMsg('Saved'); onSaved() }
    catch (e) { setMsg(String((e as Error).message)) }
  }
  return (
    <div className="space-y-2 text-[12px]">
      <p className="text-muted">The app has no free source for banks' FD rates: type in the rates your banks offer you (% a year, before tax), and a fund's yield if you use one.</p>
      {fd.map((x, i) => (
        <div key={i} className="flex flex-wrap items-end gap-1.5">
          <label><span className="label">Bank</span><input className="input mt-0.5 block w-36" value={x.bank} maxLength={60} onChange={e => setFd(fd.map((y, j) => j === i ? { ...y, bank: e.target.value } : y))} /></label>
          <label><span className="label">Months</span><select className="input mt-0.5 block" value={x.months} onChange={e => setFd(fd.map((y, j) => j === i ? { ...y, months: Number(e.target.value) } : y))}>
            {[3, 6, 12, 24, 36, 60].map(m => <option key={m} value={m}>{m}</option>)}</select></label>
          <label><span className="label">Rate %</span><input className="input mt-0.5 block w-20" inputMode="decimal" value={x.rate || ''} onChange={e => setFd(fd.map((y, j) => j === i ? { ...y, rate: Number(e.target.value) } : y))} /></label>
          <button className="btn !py-0.5" onClick={() => setFd(fd.filter((_, j) => j !== i))} aria-label="Remove">✕</button>
        </div>
      ))}
      <div className="flex flex-wrap items-end gap-1.5">
        <button className="btn !py-0.5" onClick={() => setFd([...fd, { bank: '', months: 12, rate: 0 }])}>+ FD rate</button>
        <label className="ml-2"><span className="label">Fund yield % (after fees)</span><input className="input mt-0.5 block w-24" inputMode="decimal" value={fund} onChange={e => setFund(e.target.value)} /></label>
        <button className="btn !py-0.5" onClick={save}>Save</button>{msg && <span className="text-muted">{msg}</span>}
      </div>
    </div>
  )
}

export default function Park() {
  const [amount, setAmount] = useState(1_000_000)
  const [text, setText] = useState('1,000,000')
  const [months, setMonths] = useState(12)
  const [d, setD] = useState<PK | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const load = useCallback(() => api.park(amount, months).then(x => { setD(x); setErr(null) }).catch(e => setErr(String(e.message ?? e))), [amount, months])
  useEffect(() => { load() }, [load])
  return (
    <div className="mx-auto max-w-[1300px] space-y-2 px-3 py-3">
      <section className="card">
        <div className="panel-title"><h1 className="flex-1">PARK · Where to park money <span className="font-normal normal-case text-muted">after tax and inflation</span></h1></div>
        <div className="flex flex-wrap items-end gap-3 p-3 text-[12px]">
          <label><span className="label">Amount (LKR)</span><input className="input mt-0.5 block w-40" inputMode="numeric" value={text}
            onChange={e => setText(e.target.value)} onBlur={() => { const v = Number(text.replace(/,/g, '')); if (v > 0) { setAmount(v); setText(v.toLocaleString()) } }} /></label>
          <span className="flex gap-1" role="radiogroup" aria-label="For how long">{[3, 6, 12, 36].map(m => <button key={m} role="radio" aria-checked={months === m} className="btn !py-0.5 text-[11px]" onClick={() => setMonths(m)}>{LABEL[m]}</button>)}</span>
          {d?.cpi != null && <span className="text-muted">Inflation now: CCPI <b className="num text-fg">{d.cpi.toFixed(1)}%</b> ({d.cpi_date})</span>}
        </div>
      </section>
      {err && <ErrorBox msg={err} />}
      {!d ? <Spinner /> : <>
        <Section title={<>{lkr(d.amount)} for {LABEL[d.months]} <span className="font-normal normal-case text-muted">best after-tax rate first</span></>}>
          <div className="scroll-thin overflow-x-auto">
            <table className="bb-table num w-full text-[12px]" aria-label="Where to park money">
              <thead><tr><th className="text-left">Option</th><th className="text-right">Rate</th><th className="text-right">Tax</th><th className="text-right">After tax</th><th className="text-right">At the end</th>
                <th className="text-right">You earn</th><th className="text-right">After inflation</th></tr></thead>
              <tbody>{d.rows.map(r => (
                <tr key={r.label}>
                  <td className="text-left"><b className="text-fg">{r.label}</b><div className="text-[10px] text-muted">{r.source}</div></td>
                  <td className="text-right">{r.rate.toFixed(2)}%</td><td className="text-right text-muted">{r.tax_pct ? `${r.tax_pct}%` : 'none'}</td>
                  <td className="text-right"><b className="text-fg">{r.net.toFixed(2)}%</b></td><td className="text-right">{lkr(r.end)}</td><td className="text-right text-bull">{lkr(r.gain)}</td>
                  <td className={`text-right ${r.real == null ? 'text-muted' : r.real >= 0 ? 'text-bull' : 'text-bear'}`}>{r.real == null ? '–' : `${r.real >= 0 ? '+' : ''}${r.real.toFixed(2)}%`}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          <ul className="mt-2 space-y-1 text-[11px]">{d.rows.map(r => <li key={r.label}><b className="text-fg">{r.label}:</b> <span className="text-muted">risk: {r.risk}; getting it out: {r.access}{r.note ? `; ${r.note}` : ''}.</span></li>)}</ul>
          {d.missing_fd && <p className="mt-2 text-[12px] text-amber">No bank FD rate for {LABEL[d.months]} yet: add your bank's rate below to compare it.</p>}
          <p className="mt-2 text-[11px] text-muted">Up to a year: simple interest (how bills and FDs pay); 3 years: compounded yearly. "After inflation" = the after-tax rate less the latest CCPI inflation, assuming it stays the same. T-bill and bond interest is tax-free for individuals; FD interest has {d.fd_tax_pct}% withholding tax; dividends 15%. Not advice.</p>
        </Section>
        <Section title="Your rates"><Rates key={JSON.stringify(d.saved)} saved={d.saved} onSaved={load} /></Section>
      </>}
    </div>
  )
}
