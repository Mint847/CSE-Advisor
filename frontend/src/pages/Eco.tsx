// ECO, the Sri Lanka economy page (Bloomberg ECO / ECST style): headline tiles that each open their chart or page, the
// release table with surprises, the IMF programme, ratings and dollar bonds, the economy's own series, and what has (and
// hasn't) been measured to move the CSE. Everything here is already stored; this page only gathers it. Display only.
import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type Driver, type EcoLink, type EcoPage, type EcoTile, type EconData } from '../api'
import { useSession } from '../auth/session'
import { ImfSection, IndicatorTiles, IsbSection, ReleaseTable } from '../components/EconSections'
import { ErrorBox, Section, Sparkline, Spinner } from '../components/ui'

const TONE: Record<string, string> = { good: 'text-bull', bad: 'text-bear' }

function Tile({ t }: { t: EcoTile }) {
  const inner = (
    <>
      <div className="flex items-baseline justify-between gap-2">
        <span className="truncate text-[11px] text-muted" title={t.label}>{t.label}</span>
        {t.date && <span className="num shrink-0 text-[10px] text-muted">{t.date}</span>}
      </div>
      <div className="flex items-end justify-between gap-2">
        <div className="min-w-0">
          <b className="num block truncate text-[15px] text-fg" title={t.text}>{t.text}</b>
          {t.change_text && <span className={`num text-[11px] ${t.tone ? TONE[t.tone] : 'text-muted'}`}>{t.change_text}</span>}
        </div>
        {t.spark.length > 1 && <Sparkline data={t.spark} w={76} h={24} />}
      </div>
      <div className="truncate text-[10px] text-muted" title={t.note}>{t.note}</div>
    </>
  )
  const cls = 'block min-w-0 border border-line bg-panel-2 px-2 py-1.5 hover:border-amber focus-visible:border-amber'
  return <Link to={t.to} className={cls} aria-label={`${t.label}: ${t.text}`}>{inner}</Link>
}

function LinkRow({ x }: { x: EcoLink }) {
  return (
    <li className="py-1">
      <div className="flex flex-wrap items-baseline gap-x-2">
        {x.to ? <Link to={x.to} className="text-amber hover:underline">{x.name ?? x.label}</Link> : <b className="text-fg">{x.name ?? x.label}</b>}
        {x.n != null && <span className="text-[11px] text-muted">n = {x.n}</span>}
        {x.together_words && <span className="chip !normal-case text-muted" title="Did it move in the same week / month as the ASPI?">together: {x.together_words}</span>}
        {x.ahead_words && <span className={`chip !normal-case ${x.ahead === 'held' ? 'text-amber' : 'text-muted'}`} title="Did its move come before the ASPI's?">ahead: {x.ahead_words}</span>}
      </div>
      <div className="text-[12px] text-muted">{x.text}</div>
    </li>
  )
}

function Drivers() {
  const [d, setD] = useState<Driver[] | null>(null)
  const [open, setOpen] = useState(false)
  useEffect(() => { if (open && !d) api.drivers().then(x => setD(x.drivers)).catch(() => setD([])) }, [open, d])
  return (
    <details className="mt-2 text-[12px]" onToggle={e => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary className="cursor-pointer text-amber">Sector drivers: tea, tourists, cars, remittances, exports… (each against its sector's shares)</summary>
      {!d ? <Spinner /> : (
        <ul className="mt-1 divide-y divide-line">{d.filter(x => x.available).map(x => (
          <li key={x.id} className="py-1"><Link to="/drivers" className="text-amber hover:underline">{x.label}</Link>
            <div className="text-muted">{x.words}</div></li>
        ))}</ul>
      )}
    </details>
  )
}

function Moved({ l }: { l: EcoPage['links'] }) {
  return (
    <Section title={<>What has moved the CSE <span className="font-normal normal-case text-muted">measured on past prices{l.period ? `, ${l.period}` : ''}, with how many cases</span></>}>
      <div className="grid gap-3 lg:grid-cols-2 [&>*]:min-w-0">
        <div>
          <div className="label mb-1">World markets and the rupee against the ASPI</div>
          {l.series.length === 0 ? <p className="text-[12px] text-muted">The study hasn't run on this machine yet.</p>
            : <ul className="divide-y divide-line">{l.series.map(x => <LinkRow key={x.key} x={x} />)}</ul>}
        </div>
        <div>
          <div className="label mb-1">Shocks and rate decisions</div>
          <ul className="divide-y divide-line">{[...l.events, ...l.rates].map(x => <LinkRow key={x.key} x={x} />)}</ul>
          {l.factors.length > 0 && (
            <>
              <div className="label mb-1 mt-2">Single stocks (factor study)</div>
              <ul className="divide-y divide-line">{l.factors.map(x => <LinkRow key={x.key} x={x} />)}</ul>
            </>
          )}
          <Drivers />
        </div>
      </div>
      <p className="mt-2 text-[11px] text-muted">{l.note} Release surprises: see "What the ASPI did after past surprises" under the release table.</p>
    </Section>
  )
}

export default function Eco() {
  const admin = useSession().profile?.admin ?? true
  const [p, setP] = useState<EcoPage | null>(null)
  const [d, setD] = useState<EconData | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const load = useCallback(() => {
    api.eco().then(setP).catch(e => setErr(String(e.message ?? e)))
    api.econ().then(setD).catch(e => setErr(String(e.message ?? e)))
  }, [])
  useEffect(() => { load() }, [load])
  if (err) return <div className="p-3"><ErrorBox msg={err} /></div>
  if (!p) return <Spinner label="Reading the economy…" />
  return (
    <div className="mx-auto max-w-[1700px] space-y-2 px-3 py-3">
      <section className="card">
        <div className="panel-title"><h1 className="flex-1">ECO · Sri Lanka economy <span className="font-normal normal-case text-muted">the figures that move rates, the rupee and the CSE, in one place</span></h1>
          <Link to="/rates" className="text-[12px] text-amber hover:underline">RATE for the detail</Link></div>
        <div className="grid grid-cols-2 gap-1.5 p-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6" role="list" aria-label="Economy tiles">
          {p.tiles.map(t => <div role="listitem" key={t.id} className="min-w-0"><Tile t={t} /></div>)}
        </div>
        <p className="px-3 pb-2 text-[11px] text-muted">Green / red: good / bad news for the economy where that is clear (a weaker rupee, higher inflation or fuel prices are red). Click a tile for its chart or page.</p>
      </section>
      {!d ? <Spinner label="Reading the releases…" /> : (
        <>
          <ReleaseTable d={d} />
          <div className="grid gap-2 xl:grid-cols-2 [&>*]:min-w-0">
            <ImfSection d={d} admin={admin} onChanged={load} />
            <Section title={<>Credit ratings <span className="font-normal normal-case text-muted">Sri Lanka's sovereign rating, latest first</span></>}>
              {p.ratings.length === 0 ? <p className="text-[12px] text-muted">None stored yet.</p> : (
                <table className="bb-table w-full text-[12px]" aria-label="Rating history">
                  <thead><tr><th className="text-left">Date</th><th className="text-left">Agency</th><th className="text-left">Rating</th><th className="text-left">Outlook</th><th className="text-left">Action</th></tr></thead>
                  <tbody>{p.ratings.map(r => (
                    <tr key={r.id}><td className="num text-left text-muted">{r.date}</td><td className="text-left">{r.agency}</td>
                      <td className="text-left"><b className="text-fg">{r.rating}</b>{r.scale === 'lc' && <span className="text-[10px] text-muted"> local</span>}</td>
                      <td className="text-left text-muted">{r.outlook ?? '–'}</td>
                      <td className={`text-left ${r.action === 'upgrade' ? 'text-bull' : r.action === 'downgrade' ? 'text-bear' : 'text-muted'}`}>{r.action ?? '–'}</td></tr>
                  ))}</tbody>
                </table>
              )}
              <p className="mt-1 text-[11px] text-muted">Read from headlines (S&P, Moody's, Fitch); the admin can add or hide one on RATE.</p>
            </Section>
          </div>
          <IsbSection d={d} />
          <IndicatorTiles d={d} />
        </>
      )}
      <Moved l={p.links} />
    </div>
  )
}
