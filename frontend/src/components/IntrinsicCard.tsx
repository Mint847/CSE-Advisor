// Intrinsic value on the Fundamentals tab: the model matched to the company's industry, bear / base / bull, the margin of
// safety, what the price assumes, a cost-of-equity x growth grid and what-if inputs (never saved). Display only.
import { useEffect, useState } from 'react'
import { api, fmt, type Intrinsic, type IntrinsicOverrides, type ValueStudyStats } from '../api'
import { cellShade, mosWords, rangeBar, rs } from './intrinsicView'
import { Ccy, ErrorBox, Section, Spinner, Stat } from './ui'

const GRADE_TEXT: Record<string, string> = { A: 'good inputs', B: 'fair inputs', C: 'rough: thin inputs' }

export default function IntrinsicCard({ symbol }: { symbol: string }) {
  const [v, setV] = useState<Intrinsic | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [o, setO] = useState<IntrinsicOverrides>({})
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [showMore, setShowMore] = useState(false)
  const [tested, setTested] = useState<ValueStudyStats | null>(null)

  useEffect(() => { api.valueStudy().then(x => setTested(x.result?.tests?.mos?.all ?? null)).catch(() => {}) }, [])
  useEffect(() => { setV(null); setO({}); setDraft({}); setErr(null) }, [symbol])
  useEffect(() => {
    let live = true
    setBusy(true)
    api.intrinsic(symbol, o).then(x => { if (live) { setV(x); setErr(null) } }).catch(e => live && setErr(String(e.message ?? e))).finally(() => live && setBusy(false))
    return () => { live = false }
  }, [symbol, o])

  if (err) return <Section title="Intrinsic value" className="lg:col-span-2"><ErrorBox msg={err} /></Section>
  if (!v) return <Section title="Intrinsic value" className="lg:col-span-2"><Spinner /></Section>
  const inp = v.inputs
  const what = Object.keys(o).length > 0

  const apply = () => {
    const n: IntrinsicOverrides = {}
    for (const k of ['erp', 'g1', 'tg', 'beta'] as const) {
      const t = (draft[k] ?? '').trim()
      if (t !== '' && Number.isFinite(Number(t))) n[k] = Number(t)
    }
    setO(n)
  }
  const reset = () => { setO({}); setDraft({}) }

  if (!v.available) {
    return (
      <Section title="Intrinsic value" className="lg:col-span-2">
        <p className="text-sm text-muted">No value yet: {v.reason}. It appears once the cash flow history or book value is in (TradingView fills most companies overnight).</p>
      </Section>
    )
  }
  const bar = rangeBar(v.price, v.bear!, v.base!, v.bull!)
  const mw = mosWords(v.mos_pct)
  const models = Object.entries(v.models).filter(([, m]) => m.value != null)
  const dcfUsed = !!v.models.dcf?.used                       // the growth, free cash flow and WACC inputs only matter to the DCF

  return (
    <Section className="lg:col-span-2"
      title={<>Intrinsic value<Ccy c="LKR" what="Values per share" /></>}
      right={<span className="text-xs text-muted" title={v.grade_why}>{v.grade ? `Grade ${v.grade} · ${GRADE_TEXT[v.grade]}` : ''}{busy ? ' · updating…' : ''}</span>}>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Intrinsic value (base)" value={fmt(v.base, 4)} sub={what ? 'what-if inputs' : 'per share'} />
        <Stat label="Bear / bull" value={<span>{fmt(v.bear, 4)} <span className="text-muted">/</span> {fmt(v.bull, 4)}</span>} sub="slower / faster growth, dearer / cheaper money" />
        <Stat label="Price" value={fmt(v.price, 4)} />
        <Stat label="Margin of safety" value={v.mos_pct != null ? `${v.mos_pct >= 0 ? '+' : ''}${fmt(v.mos_pct, 2)}%` : '–'} tone={mw.tone} sub={mw.text} />
      </div>

      <div className="mt-3" role="img" aria-label={`Bear ${fmt(v.bear, 4)}, base ${fmt(v.base, 4)}, bull ${fmt(v.bull, 4)}, price ${fmt(v.price, 4)}`}>
        <div className="relative h-3 bg-panel-2">
          <div className="absolute inset-y-0 bg-accent/25" style={{ left: `${bar.bear}%`, width: `${Math.max(0.5, bar.bull - bar.bear)}%` }} />
          <div className="absolute inset-y-[-3px] w-0.5 bg-accent" style={{ left: `${bar.base}%` }} />
          {bar.price != null && <div className="absolute top-1/2 h-4 w-1.5 -translate-x-1/2 -translate-y-1/2 bg-fg" style={{ left: `${bar.price}%` }} />}
        </div>
        <div className="mt-1 flex justify-between text-[11px] text-muted num">
          <span>bear {fmt(v.bear, 4)}</span><span>base {fmt(v.base, 4)}</span><span>bull {fmt(v.bull, 4)}</span>
        </div>
        <div className="text-[11px] text-muted">The shaded band runs bear to bull; the line is the base value; the dark mark is the price.</div>
      </div>

      {v.why_model && <p className="mt-3 text-sm"><b>Why this model:</b> {v.why_model}.</p>}
      {v.implied && <p className="mt-1 text-sm"><b>What the price assumes:</b> {v.implied.text}{inp && v.main_model === 'dcf' && v.implied.pct != null ? ` (the model uses ${fmt(inp.g1_pct, 2)}%)` : ''}.</p>}

      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[420px] text-sm">
          <thead><tr className="text-left text-xs text-muted"><th className="py-1 font-normal">Model</th><th className="pl-3 font-normal text-right">Bear</th><th className="pl-3 font-normal text-right">Base</th><th className="pl-3 font-normal text-right">Bull</th><th className="pl-3 font-normal text-right">Weight</th></tr></thead>
          <tbody>
            {models.map(([k, m]) => (
              <tr key={k} className={`border-t border-line ${m.used ? '' : 'text-muted'}`}>
                <td className="py-1">{m.label}{!m.used && <span className="text-[11px]"> (cross-check, not blended)</span>}</td>
                <td className="whitespace-nowrap pl-3 text-right num">{fmt(m.bear, 4)}</td><td className="whitespace-nowrap pl-3 text-right num">{fmt(m.value, 4)}</td><td className="whitespace-nowrap pl-3 text-right num">{fmt(m.bull, 4)}</td>
                <td className="whitespace-nowrap pl-3 text-right num">{m.used ? `${fmt(m.weight * 100, 0)}%` : '–'}</td>
              </tr>
            ))}
            <tr className="border-t border-line font-semibold"><td className="py-1">Blend</td><td className="whitespace-nowrap pl-3 text-right num">{fmt(v.bear, 4)}</td><td className="whitespace-nowrap pl-3 text-right num">{fmt(v.base, 4)}</td><td className="whitespace-nowrap pl-3 text-right num">{fmt(v.bull, 4)}</td><td /></tr>
          </tbody>
        </table>
      </div>

      {inp && (
        <div className="mt-3 bg-panel-2 p-3">
          <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
            <b className="text-sm">Assumptions</b>
            <span className="text-[11px] text-muted">change any of the four and press Apply to see the effect (this view only; nothing is saved)</span>
          </div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-3">
            <div>Risk-free <b className="num">{fmt(inp.rf_pct, 2)}%</b> <span className="text-[11px] text-muted">{inp.rf_source}{inp.rf_as_of ? `, ${inp.rf_as_of}` : ''}</span></div>
            <div>Beta <b className="num">{fmt(inp.beta, 4)}</b> <span className="text-[11px] text-muted">{inp.beta_raw != null && !what ? `raw ${fmt(inp.beta_raw, 4)}, Blume-adjusted · ` : ''}{inp.beta_source}</span></div>
            <div>Equity risk premium <b className="num">{fmt(inp.erp_pct, 2)}%</b></div>
            <div>Cost of equity <b className="num">{fmt(inp.ke_pct, 2)}%</b> <span className="text-[11px] text-muted">Rf + beta × ERP</span></div>
            {dcfUsed && <div>WACC <b className="num">{fmt(inp.wacc_pct, 2)}%</b> <span className="text-[11px] text-muted">debt {fmt(inp.debt_weight_pct, 1)}% at {fmt(inp.kd_pct, 2)}% before {fmt(inp.tax_pct, 0)}% tax</span></div>}
            {dcfUsed && <div>Growth, years 1-5 <b className="num">{fmt(inp.g1_pct, 2)}%</b> <span className="text-[11px] text-muted">{inp.g1_from.length ? 'median of ' + inp.g1_from.join(', ') : 'terminal rate (no history)'}</span></div>}
            <div>Terminal growth <b className="num">{fmt(inp.tg_pct, 2)}%</b> <span className="text-[11px] text-muted">after year 10</span></div>
            {dcfUsed && inp.base_fcff != null && <div>Base free cash flow <b className="num">{rs(inp.base_fcff)}</b> <span className="text-[11px] text-muted">{inp.fcff_years}-year average, before interest</span></div>}
            {inp.roe_pct != null && <div>Return on equity <b className="num">{fmt(inp.roe_pct, 2)}%</b> <span className="text-[11px] text-muted">{inp.roe_source}</span></div>}
            {inp.payout_pct != null && <div>Payout <b className="num">{fmt(inp.payout_pct, 1)}%</b></div>}
            {inp.nav != null && <div>NAV / share <b className="num">{fmt(inp.nav, 4)}</b>{inp.nav_as_of ? <span className="text-[11px] text-muted"> as at {inp.nav_as_of}</span> : null}</div>}
            {(dcfUsed || !!v.models.epv?.used) && inp.net_debt != null && <div>Net debt <b className="num">{rs(inp.net_debt)}</b></div>}
          </div>
          <div className="mt-3 flex flex-wrap items-end gap-2 text-sm">
            {([['erp', 'ERP %', inp.erp_pct], ['g1', 'Growth 1-5 %', inp.g1_pct], ['tg', 'Terminal %', inp.tg_pct], ['beta', 'Beta', inp.beta]] as const).filter(([k]) => k !== 'g1' || dcfUsed).map(([k, lab, cur]) => (
              <label key={k} className="flex flex-col text-[11px] text-muted">{lab}
                <input inputMode="decimal" className="w-24 border border-line bg-panel px-2 py-1 text-sm text-fg num" placeholder={fmt(cur, 2)}
                  value={draft[k] ?? ''} onChange={e => setDraft(d => ({ ...d, [k]: e.target.value }))} onKeyDown={e => { if (e.key === 'Enter') apply() }} />
              </label>
            ))}
            <button className="btn" onClick={apply} disabled={busy}>Apply</button>
            {what && <button className="btn" onClick={reset}>Reset</button>}
          </div>
        </div>
      )}

      <button className="mt-3 text-xs text-accent underline" onClick={() => setShowMore(x => !x)} aria-expanded={showMore}>
        {showMore ? 'Hide' : 'Show'} the sensitivity grid and reference values
      </button>
      {showMore && v.sensitivity && (
        <div className="mt-2 overflow-x-auto">
          <table className="w-full min-w-[420px] text-xs" aria-label="Value per share for each cost of equity (rows) and terminal growth (columns)">
            <thead><tr className="text-muted"><th className="p-1 text-left font-normal">Ke \ terminal g</th>{v.sensitivity.tg_pct.map(g => <th key={g} className="p-1 text-right font-normal num">{fmt(g, 1)}%</th>)}</tr></thead>
            <tbody>
              {v.sensitivity.rows.map((r, i) => (
                <tr key={r.ke_pct} className="border-t border-line">
                  <td className="p-1 num text-muted">{fmt(r.ke_pct, 1)}%</td>
                  {r.values.map((x, j) => {
                    const sh = cellShade(x, v.price)
                    const bg = sh >= 0 ? `color-mix(in srgb, var(--bull) ${Math.round(sh * 30)}%, transparent)` : `color-mix(in srgb, var(--bear) ${Math.round(-sh * 30)}%, transparent)`
                    return <td key={j} className={`p-1 text-right num ${i === 2 && j === 2 ? 'font-semibold underline' : ''}`} style={{ background: bg }}>{fmt(x, 4)}</td>
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <div className="mt-1 text-[11px] text-muted">Green cells are above today's price, red below; the underlined cell is the base case.</div>
          {v.references && (v.references.graham_number != null || v.references.graham_revised != null) && (
            <p className="mt-2 text-xs">Graham number <b className="num">{fmt(v.references.graham_number, 4)}</b> · Graham's revised formula <b className="num">{fmt(v.references.graham_revised, 4)}</b>. <span className="text-muted">{v.references.note}</span></p>
          )}
        </div>
      )}
      {v.notes.length > 0 && <ul className="mt-2 space-y-0.5 text-[11px] text-muted">{v.notes.map(n => <li key={n}>• {n}</li>)}</ul>}
      {tested?.spread != null && (
        <p className={`mt-2 text-[11px] ${tested.held ? 'text-muted' : 'text-amber'}`}>
          Tested: over {tested.years} years ({tested.from}–{tested.to}), stocks with the widest margin of safety on this kind of DCF did {tested.spread >= 0 ? '' : 'not '}beat
          those with the narrowest ({tested.spread >= 0 ? '+' : ''}{(tested.spread * 100).toFixed(1)} pp a year, t {tested.t ?? '–'}; {tested.held_out != null ? `${tested.held_out >= 0 ? '+' : ''}${(tested.held_out * 100).toFixed(1)} pp in ${tested.held_out_years?.[0]}–${tested.held_out_years?.[tested.held_out_years.length - 1]}` : ''}).
          {tested.held ? ' It held by the study\'s test.' : ' Not a reliable edge: a value to understand the company, not a timing signal.'} Quant Lab › Value &amp; cash flow has the detail.
        </p>
      )}
      <p className="mt-2 text-[11px] text-muted">{v.note}</p>
    </Section>
  )
}
