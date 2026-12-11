import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { TF_LABEL, TIMEFRAMES, api, fmt, fmtBig, isIntraday, type AlertRule, type Candles, type EngineMask, type SecDetail, type SecNews, type SecStats, type StockEvents, type Timeframe } from '../api'
import PriceChart, { COMPARE_COLORS, eventsShown, type ChartHandle, type CompareLine, type ScaleMode } from '../chart/PriceChart'
import type { DrawKind } from '../chart/drawings'
import DrawingSettings from '../components/DrawingSettings'
import DrawingsPanel from '../components/DrawingsPanel'
import { CompareLegend, CompareMenu, DrawBar, exportPng } from '../components/ChartTools'
import { AlertDialog } from '../components/AlertForm'
import { EventDetail } from '../components/EventCards'
import { ErrorBox, Spinner } from '../components/ui'
import { useDrawings, useStockPrefs } from '../prefs'

/** The kinds of alert an index, currency or commodity takes: checked on the daily close after the evening update. */
export const SEC_ALERT_KINDS = ['price_above', 'price_below', 'day_up', 'day_down']
const SEC_TABS = [
  { id: 'des', code: 'DES', label: 'Description' },
  { id: 'news', code: 'NEWS', label: 'Headlines' },
] as const
type SecTab = (typeof SEC_TABS)[number]['id']
const NO_PATTERNS: never[] = []
const NO_ENGINES: EngineMask = { original: false, analyst: false, smc: false }
const NOOP = () => {}
const CLS_TONE: Record<string, string> = { Index: 'bg-amber text-black', Curncy: 'bg-yellow text-black', Comdty: 'bg-panel-3 text-fg' }

const pct = (x: number | null | undefined) => x == null ? <span className="text-muted">–</span>
  : <span className={x >= 0 ? 'text-bull' : 'text-bear'}>{x >= 0 ? '+' : ''}{x.toFixed(2)}%</span>

/** An index, a currency or a commodity loaded like a security: /sec/ASPI, /sec/USDLKR, /sec/BRENT (ASPI <GO>, USDLKR GP).
 * The chart, the drawing tools, compare and price alerts; no engines (they were built for CSE stocks). */
export default function Security() {
  const { code: rawCode = '' } = useParams()
  const code = rawCode.toUpperCase()
  const symbol = '^' + code
  const [params, setParams] = useSearchParams()
  const go = useNavigate()
  const [info, setInfo] = useState<SecDetail | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [candles, setCandles] = useState<Candles | null>(null)
  const [cErr, setCErr] = useState<string | null>(null)
  const [evs, setEvs] = useState<StockEvents | null>(null)
  const [selEvent, setSelEvent] = useState<string | null>(null)
  const [evWindow, setEvWindow] = useState(5)
  const { prefs, update } = useStockPrefs(symbol)
  const dr = useDrawings(symbol)
  const [tool, setTool] = useState<DrawKind | null>(null)
  const [drawColor, setDrawColor] = useState('#ffa028')
  const [drawList, setDrawList] = useState(false)
  const [editing, setEditing] = useState<string | null>(null)
  const [rules, setRules] = useState<AlertRule[]>([])
  const [alertDlg, setAlertDlg] = useState(false)
  const chartHandle = useRef<ChartHandle | null>(null)
  const order = useRef<string[] | null>(null)
  const [cmpData, setCmpData] = useState<Record<string, { label: string; points: { time: string; value: number }[] }>>({})

  const tabParam = params.get('tab')
  const tab: SecTab = SEC_TABS.some(t => t.id === tabParam) ? tabParam as SecTab : 'des'
  const tfParam = params.get('tf') as Timeframe | null
  const intraOk = !!info?.tv
  const tfs = TIMEFRAMES.filter(t => intraOk || !isIntraday(t))
  const tf: Timeframe = tfParam && TIMEFRAMES.includes(tfParam) && (intraOk || !isIntraday(tfParam)) ? tfParam : '1D'
  const setQuery = (patch: Record<string, string | null>) => setParams(prev => {
    const n = new URLSearchParams(prev)
    for (const [k, v] of Object.entries(patch)) { if (v == null) n.delete(k); else n.set(k, v) }
    return n
  }, { replace: true })
  const setTf = (t: Timeframe) => setQuery({ tf: t === '1D' ? null : t })

  useEffect(() => {
    let alive = true
    setInfo(null); setErr(null)
    api.sec(code).then(r => { if (alive) setInfo(r) }).catch(e => { if (alive) setErr(String(e.message ?? e)) })
    return () => { alive = false }
  }, [code])
  const loadCandles = useCallback(() => api.secCandles(code, tf).then(c => { setCandles(c); setCErr(null) }).catch(e => setCErr(String(e.message ?? e))), [code, tf])
  useEffect(() => { setCandles(null); loadCandles() }, [loadCandles])
  useEffect(() => {
    let alive = true
    setSelEvent(null)
    api.secEvents(code, tf).then(r => { if (alive) setEvs(r) }).catch(() => { if (alive) setEvs(null) })
    return () => { alive = false }
  }, [code, tf])
  const loadRules = useCallback(() => {
    api.alerts().then(d => setRules(d.rules.filter(r => r.symbol === symbol))).catch(() => {})
  }, [symbol])
  useEffect(() => { loadRules() }, [loadRules])

  const cmpIds = useMemo(() => (prefs.compare ?? []).filter(x => x !== symbol).slice(0, 3), [prefs.compare, symbol])
  useEffect(() => {
    if (!cmpIds.length) { setCmpData({}); return }
    let alive = true
    api.compare(cmpIds).then(r => { if (alive) setCmpData(r.series) }).catch(() => {})
    return () => { alive = false }
  }, [cmpIds])
  const compareLines: CompareLine[] = useMemo(() => tf !== '1D' ? [] : cmpIds.filter(id => cmpData[id]?.points.length)
    .map(id => ({ id, label: cmpData[id].label, color: COMPARE_COLORS[cmpIds.indexOf(id)], dash: cmpIds.indexOf(id) as 0 | 1 | 2, points: cmpData[id].points })), [cmpIds, cmpData, tf])
  const shownEvents = useMemo(() => eventsShown(evs?.events ?? [], prefs.layers), [evs, prefs.layers])
  const selEv = evs?.events.find(e => e.id === selEvent) ?? null

  // keys (when not typing): 1-7 timeframes · C line · L log · [ ] previous / next instrument · drawing tools as on a stock
  const step = async (dir: 1 | -1) => {
    if (!order.current) { try { order.current = (await api.secList()).rows.map(r => r.code) } catch { order.current = [] } }
    const list = order.current
    if (!list.length) return
    const next = list[(list.indexOf(code) + dir + list.length) % list.length]
    go(`/sec/${next}?${params.toString()}`)
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLElement && e.target.closest('input, textarea, select, [contenteditable="true"]')) return
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'z') { e.preventDefault(); dr.undo(); return }
      if (e.ctrlKey || e.metaKey || e.altKey) return
      const k = e.key
      const tools: Record<string, DrawKind> = { h: 'hline', t: 'trend', b: 'rect', n: 'text', r: 'ray', v: 'vline', f: 'fib', k: 'channel', m: 'range' }
      if (/^[1-7]$/.test(k)) { const t = TIMEFRAMES[+k - 1]; if (tfs.includes(t)) { e.preventDefault(); setTf(t) } }
      else if (k === 'c' || k === 'C') update({ chartStyle: prefs.chartStyle === 'line' ? 'candles' : 'line' })
      else if (k === 'l' || k === 'L') update({ scale: prefs.scale === 'log' ? 'normal' : 'log' })
      else if (k === '[' || k === ']') { e.preventDefault(); step(k === ']' ? 1 : -1) }
      else if (tools[k.toLowerCase()]) setTool(tools[k.toLowerCase()])
      else if (k === 'o' || k === 'O') dr.setMineOnly(!dr.mineOnly)
      else if (k === 'Escape') { if (editing) setEditing(null); else if (tool) setTool(null); else dr.select(null) }
      else if ((k === 'Delete' || k === 'Backspace') && dr.selected) { e.preventDefault(); dr.remove(dr.selected) }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  if (err) return (
    <div className="p-3">
      <ErrorBox msg={err} />
      <Link to="/market" className="mt-3 inline-block text-amber">← MKT &lt;GO&gt;</Link>
    </div>
  )

  const q = info?.quote
  const st = info && 'last' in info.stats ? info.stats as SecStats : null
  const drawRules = rules.filter(r => r.kind === 'drawing')
  const alertedIds = new Set(drawRules.filter(r => r.active).map(r => String(r.params.drawing)))
  const activeAlerts = rules.filter(r => r.active).length
  const editDrawing = editing ? dr.drawings.find(x => x.id === editing) ?? null : null
  const mine = dr.mineOnly
  const layers = prefs.layers
  const lineOnly = info?.line_only ?? false
  const nd = 2

  return (
    <div className="mx-auto max-w-[1700px] px-3 py-2">
      <header className="card mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-1.5">
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
          <h1 className="text-[15px] font-semibold tracking-wide text-amber">{code}</h1>
          {info && <span className={`chip ${CLS_TONE[info.cls] ?? 'bg-panel-3 text-muted'}`} title={`${info.cls_label}: type ${code} ${info.cls.toUpperCase()} GP in the command line`}>{info.cls.toUpperCase()}</span>}
          <span className="truncate text-[12px] text-muted">{info?.name}</span>
          {info?.unit && <span className="chip bg-panel-3 text-muted">{info.unit}</span>}
          {info?.monthly && <span className="chip bg-panel-3 text-muted" title="A monthly average price (World Bank): one point a month, no daily bars">MONTHLY</span>}
        </div>
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 num">
          <b className="text-[20px] text-fg">{fmt(q?.close, nd)}</b>
          {q?.change_pct != null && <span className={`text-[13px] ${q.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}>{q.change_pct >= 0 ? '▲ +' : '▼ '}{q.change_pct.toFixed(2)}%</span>}
          {q && <span className="text-[11px] text-muted">{q.source === 'TradingView' ? `TradingView${q.delay_min ? `, delayed ${q.delay_min} min` : ''}` : `last close ${q.date ?? ''}`}</span>}
          <button className="chip border border-amber/60 text-amber hover:bg-amber hover:text-black" onClick={() => setAlertDlg(true)}
                  title="A price level or a day move, checked on the daily close after the evening update">
            + Alert{activeAlerts > 0 && <b className="ml-0.5">{activeAlerts}</b>}
          </button>
        </div>
      </header>

      {st && (
        <div className="card mb-2 flex flex-wrap gap-x-5 gap-y-1 px-3 py-1.5 text-[12px] num">
          <span><span className="label mr-1">1W</span>{pct(st.w1)}</span>
          <span><span className="label mr-1">1M</span>{pct(st.m1)}</span>
          <span><span className="label mr-1">3M</span>{pct(st.m3)}</span>
          <span><span className="label mr-1">1Y</span>{pct(st.y1)}</span>
          <span><span className="label mr-1">YTD</span>{pct(st.ytd)}</span>
          <span><span className="label mr-1">52W</span>{fmt(st.lo52, nd)} – {fmt(st.hi52, nd)}</span>
          <span className="text-muted">{st.bars.toLocaleString()} {info?.monthly ? 'months' : 'days'} since {st.first}</span>
        </div>
      )}

      <div className="mb-2 flex flex-wrap items-center gap-1">
        <div className="flex" role="radiogroup" aria-label="Timeframe">
          <span className="btn btn-menu !pr-1.5"><span className="key">1)</span></span>
          {tfs.map(t => <button key={t} role="radio" aria-checked={tf === t} className="btn !border-l-0 !px-2" onClick={() => setTf(t)}>{TF_LABEL[t]}</button>)}
        </div>
        {!lineOnly && (
          <div className="flex" role="radiogroup" aria-label="Chart style">
            <span className="btn btn-menu !pr-1.5"><span className="key">2)</span></span>
            {(['candles', 'line'] as const).map(c => <button key={c} role="radio" aria-checked={prefs.chartStyle === c} className="btn !border-l-0 !px-2"
                                                    onClick={() => update({ chartStyle: c })}>{c === 'line' ? 'Line' : 'Candles'}</button>)}
          </div>
        )}
        <div className="flex" role="radiogroup" aria-label="Price scale">
          <span className="btn btn-menu !pr-1.5"><span className="key">3)</span>Scale</span>
          {([['normal', 'Normal'], ['log', 'Log'], ['pct', '%']] as [ScaleMode, string][]).map(([m, l]) => (
            <button key={m} role="radio" aria-checked={(prefs.scale ?? 'normal') === m} className="btn !border-l-0 !px-2" onClick={() => update({ scale: m })}>{l}</button>
          ))}
        </div>
        <CompareMenu value={cmpIds} onChange={v => update({ compare: v })} enabled={tf === '1D'} />
        <DrawBar tool={tool} setTool={setTool} color={drawColor} setColor={setDrawColor} selected={dr.selected} count={dr.drawings.length}
                 onDelete={() => dr.selected && dr.remove(dr.selected)} onUndo={dr.undo} canUndo={dr.canUndo} onClear={dr.clear}
                 onRecolor={c => dr.selected && dr.recolor(dr.selected, c)}
                 mineOnly={dr.mineOnly} onMineOnly={() => dr.setMineOnly(!dr.mineOnly)} onList={() => setDrawList(true)}
                 onEdit={() => dr.selected && setEditing(dr.selected)}
                 sets={dr.sets} active={dr.active} onSwitchSet={id => { setEditing(null); dr.switchTo(id) }} onAddSet={dr.addSet}
                 onRenameSet={dr.renameSet} onDeleteSet={id => { setEditing(null); dr.deleteSet(id) }} />
        <button className="btn btn-menu" title="Save the chart as a PNG image" onClick={() => {
          const day = candles?.bars.at(-1)?.time.slice(0, 10) ?? ''
          exportPng(chartHandle.current, `${code} · ${TF_LABEL[tf]} · ${day}${info?.name ? ' · ' + info.name : ''}`, `${code}_${TF_LABEL[tf]}_${day}.png`)
        }}><span className="key">0)</span>PNG</button>
        <span className="ml-auto hidden text-[11px] text-muted xl:inline">keys: 1-7 timeframe · C line · L log · [ ] prev/next · H T R V B N F K M draw · O mine only</span>
      </div>

      <section className="card">
        <div className="scroll-thin flex items-center gap-1 overflow-x-auto border-b border-line px-2 py-1">
          <span className="label shrink-0 pr-1">GP · {code}</span>
          {cmpIds.length > 0 && (tf === '1D'
            ? <CompareLegend main={code} items={cmpIds.map(id => ({ id, label: cmpData[id]?.label ?? id, error: !!cmpData[id] && !cmpData[id].points.length }))}
                             onRemove={id => update({ compare: cmpIds.filter(x => x !== id) })} />
            : <span className="shrink-0 border-r border-line pr-2 text-[11px] text-warn">comparison: daily chart only</span>)}
          {mine && (
            <span className="chip shrink-0 border border-amber/60 bg-amber/10 !normal-case !font-medium text-amber">
              Mine only: your {dr.drawings.length} drawing{dr.drawings.length === 1 ? '' : 's'} in “{dr.activeName}”
              <button className="ml-1 underline hover:text-fg" onClick={() => dr.setMineOnly(false)}>show all (O)</button>
            </span>
          )}
          {lineOnly && <span className="text-[11px] text-muted">{info?.monthly ? 'monthly average price: a line, one point a month' : 'worked out from two other series: a line of daily closes'}</span>}
        </div>
        <div className="relative h-[62vh] min-h-[400px]">
          {editDrawing && (
            <DrawingSettings d={editDrawing} symbol={symbol} canAlert closeOnly rules={drawRules.filter(r => String(r.params.drawing) === editDrawing.id)}
                             onChange={patch => dr.update(editDrawing.id, patch)} onClose={() => setEditing(null)} onAlertsChanged={loadRules} />
          )}
          {cErr ? <p className="p-4 text-[12px] text-warn">{cErr}</p>
            : candles && candles.bars.length === 0 ? <p className="p-4 text-[12px] text-muted">No prices stored yet. The history is fetched on the first visit and every evening; try again in a minute.</p>
            : candles ? <PriceChart candles={candles} analysis={null} visible={NO_PATTERNS} layers={layers} engineMask={NO_ENGINES} highlightId={null} onSelect={NOOP} quote={null} focus={null}
                                    chartStyle={lineOnly ? 'line' : prefs.chartStyle} scaleMode={prefs.scale ?? 'normal'} compare={compareLines}
                                    drawings={dr.drawings} tool={tool} drawColor={drawColor} selectedDrawing={dr.selected}
                                    onDrawings={(next, sel) => { dr.commit(next, sel); setTool(null) }} onSelectDrawing={dr.select}
                                    alertedDrawings={alertedIds} onEditDrawing={setEditing} handleRef={chartHandle}
                                    events={mine ? undefined : shownEvents} selectedEvent={selEvent} onSelectEvent={setSelEvent} eventWindow={evWindow} />
            : <Spinner label={info ? "Loading chart…" : "Loading chart… (the first visit fetches its history from TradingView: up to about 15 seconds)"} />}
        </div>
      </section>

      {selEv && <div className="mt-2"><EventDetail m={selEv} window={evWindow} setWindow={setEvWindow} onClose={() => setSelEvent(null)}
                                                   onOpen={o => go(`/stock/${encodeURIComponent(o)}`)} /></div>}

      <nav className="scroll-thin mt-3 flex gap-px overflow-x-auto border-b border-line" role="tablist">
        {SEC_TABS.map(t => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} className="tab" onClick={() => setQuery({ tab: t.id === 'des' ? null : t.id })}>
            <span className="text-amber">{t.code}</span> <span className="hidden sm:inline">{t.label}</span>
          </button>
        ))}
      </nav>
      <div className="py-3">
        {!info ? <Spinner /> : tab === 'news' ? <SecHeadlines code={code} /> : <SecDescription d={info} />}
      </div>

      {alertDlg && <AlertDialog symbol={symbol} price={q?.close ?? null} only={SEC_ALERT_KINDS} label={code}
                                onClose={() => setAlertDlg(false)} onChanged={loadRules} />}
      {drawList && (
        <DrawingsPanel drawings={dr.drawings} setName={dr.activeName} selected={dr.selected} alerted={alertedIds}
                       onSelect={d => { dr.select(d.id); chartHandle.current?.scrollTo(d.p1) }} onUpdate={dr.update}
                       onRemove={id => {
                         dr.remove(id)
                         Promise.all(drawRules.filter(r => String(r.params.drawing) === id).map(r => api.deleteAlert(r.id))).then(loadRules).catch(() => {})
                       }}
                       onEdit={id => { dr.select(id); setEditing(id); setDrawList(false) }} onClose={() => setDrawList(false)} />
      )}
    </div>
  )
}

function SecDescription({ d }: { d: SecDetail }) {
  const m = d.market
  return (
    <div className="grid gap-2 lg:grid-cols-2 [&>*]:min-w-0">
      <div className="card p-2.5 text-[12px]">
        <div className="label pb-1">What it is</div>
        <p><b className="text-fg">{d.name}</b> · {d.cls_label} · {d.unit}{d.tv ? <> · prices from TradingView (<span className="num">{d.tv}</span>)</> : d.monthly ? ' · World Bank monthly average' : ' · worked out from other stored series'}</p>
        <div className="label pb-1 pt-2">What it touches on the CSE</div>
        <p className="leading-relaxed">{d.touches}</p>
        {d.industries.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1">
            {d.industries.map(i => <span key={i} className="chip bg-panel-3 text-muted">{i}</span>)}
          </div>
        )}
      </div>
      <div className="card p-2.5 text-[12px]">
        <div className="label pb-1">Measured link to the ASPI</div>
        {d.link?.text ? (
          <>
            <p className="leading-relaxed">{d.link.text}</p>
            <p className="mt-1 text-[11px] text-muted">From the app's macro study{d.link.period ? ` (${d.link.period})` : ''}{d.link.date ? `, run ${d.link.date}` : ''}. A past link, not a forecast; display only, it doesn't change any signal.</p>
          </>
        ) : <p className="text-muted">Not measured: the macro study has no line for {d.code}. Use compare (ASPI) on the chart to look for yourself.</p>}
        {m && (
          <>
            <div className="label pb-1 pt-2">Last session · {m.date}</div>
            <div className="grid grid-cols-2 gap-x-4 gap-y-0.5 num sm:grid-cols-3">
              <span><span className="text-muted">Turnover</span> {fmtBig(m.turnover)}</span>
              <span><span className="text-muted">Trades</span> {m.trades?.toLocaleString() ?? '–'}</span>
              <span><span className="text-muted">Market P/E</span> {fmt(m.per)}</span>
              <span><span className="text-muted">Up</span> <span className="text-bull">{m.advancers ?? '–'}</span></span>
              <span><span className="text-muted">Down</span> <span className="text-bear">{m.decliners ?? '–'}</span></span>
              <span><span className="text-muted">Foreign net</span> {m.foreign_buy != null && m.foreign_sell != null ? fmtBig(m.foreign_buy - m.foreign_sell) : '–'}</span>
            </div>
          </>
        )}
      </div>
    </div>
  )
}

function SecHeadlines({ code }: { code: string }) {
  const [n, setN] = useState<SecNews | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { setN(null); api.secNews(code).then(setN).catch(e => setErr(String(e.message ?? e))) }, [code])
  if (err) return <ErrorBox msg={err} />
  if (!n) return <Spinner />
  return (
    <div className="card p-2.5 text-[12px]">
      <p className="pb-1.5 text-[11px] text-muted">Stored headlines of the last 120 days whose title names {code}{n.words.length ? ` (${n.words.join(', ')})` : ''}. A keyword match: some may be about something else.</p>
      {n.items.length === 0 ? <p className="text-muted">No matching headlines.</p> : (
        <ul className="divide-y divide-line">
          {n.items.map(h => (
            <li key={h.link} className="flex gap-2 py-1">
              <span className="w-[88px] shrink-0 text-[11px] text-muted num">{h.published?.slice(0, 10) ?? ''}</span>
              <a href={h.link} target="_blank" rel="noreferrer" className="min-w-0 hover:text-amber">{h.title}</a>
              <span className="ml-auto shrink-0 text-[11px] text-muted">{h.source}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
