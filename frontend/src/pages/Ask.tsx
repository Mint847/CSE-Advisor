// ASK: questions about your stocks and the market in plain English, answered by Claude using read-only look-ups of the
// app's own data. Answers are labelled as AI; the conversation stays in this browser tab only.
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, type LlmStatus } from '../api'
import { ErrorBox } from '../components/ui'

interface Turn { role: 'user' | 'assistant'; content: string; tools?: string[]; cost?: number }
const KEY = 'cse:ask'
const EXAMPLES = ['How are my positions doing?', 'Is COMB cheap compared with other banks?', 'Which of my stocks go ex-dividend soon?',
  'What did directors buy this month?', 'Are T-bills paying more than shares right now?']
const TOOL_WORD: Record<string, string> = { find_stock: 'found the stock', stock_overview: 'prices & verdicts', valuation_vs_peers: 'peers', dividends: 'dividends',
  director_dealings: 'director dealings', news: 'news', rates_outlook: 'rates', market_today: 'market today', my_positions: 'your positions' }

function load(): Turn[] {
  try { return JSON.parse(sessionStorage.getItem(KEY) || '[]') } catch { return [] }
}

export default function AskPage() {
  const [params, setParams] = useSearchParams()
  const [turns, setTurns] = useState<Turn[]>(load)
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [llm, setLlm] = useState<LlmStatus | null>(null)
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { api.llmStatus().then(setLlm).catch(() => {}) }, [busy])
  useEffect(() => { try { sessionStorage.setItem(KEY, JSON.stringify(turns.slice(-20))) } catch { /* private mode */ } end.current?.scrollIntoView({ block: 'end' }) }, [turns])

  const send = async (text: string) => {
    const question = text.trim()
    if (question.length < 3 || busy) return
    setBusy(true); setErr(null); setQ('')
    const history = turns.map(t => ({ role: t.role, content: t.content }))
    setTurns(t => [...t, { role: 'user', content: question }])
    try {
      const r = await api.ask(question, history)
      setTurns(t => [...t, { role: 'assistant', content: r.answer, tools: r.tools_used, cost: r.cost_usd }])
    } catch (e) { setErr(String((e as Error).message)) } finally { setBusy(false) }
  }
  useEffect(() => {                                  // "ASK <question>" from the command line
    const pre = params.get('q')
    if (pre) { setParams({}, { replace: true }); void send(pre) }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const off = llm && !llm.on
  return (
    <div className="mx-auto flex max-w-[900px] flex-col gap-2 px-3 py-3">
      <section className="card">
        <div className="panel-title flex-wrap"><h1 className="flex-1">ASK · Ask about your stocks <span className="font-normal normal-case text-muted">Claude, using the app's own figures</span></h1>
          {turns.length > 0 && <button className="btn !py-0 text-[11px]" onClick={() => setTurns([])}>New conversation</button>}</div>
        {off && <p className="px-3 py-2 text-[12px] text-warn">AI is off: {llm?.why_off}.</p>}
        <div className="space-y-2 p-3" aria-live="polite">
          {turns.length === 0 && <div className="text-[12px] text-muted">
            <p>Ask anything about your stocks, the CSE, dividends, director dealings or rates. Claude looks the figures up in this app (it can't trade or change anything) and says where they came from.</p>
            <div className="mt-2 flex flex-wrap gap-1.5">{EXAMPLES.map(x => <button key={x} className="chip border border-line bg-panel-2 !normal-case hover:text-amber" disabled={!!off || busy} onClick={() => send(x)}>{x}</button>)}</div>
          </div>}
          {turns.map((t, i) => t.role === 'user'
            ? <div key={i} className="ml-auto max-w-[85%] border border-line bg-panel-3 px-3 py-1.5 text-[13px] text-fg">{t.content}</div>
            : <div key={i} className="max-w-[95%] border border-line bg-panel-2 px-3 py-2">
                <div className="label mb-1">AI answer · check the figures</div>
                <p className="whitespace-pre-line text-[13px] leading-relaxed text-fg">{t.content}</p>
                {(t.tools?.length || t.cost != null) && <p className="mt-1 text-[10px] text-muted">{t.tools?.length ? `Looked up: ${[...new Set(t.tools)].map(x => TOOL_WORD[x] ?? x).join(', ')}` : 'No look-ups'}{t.cost != null ? ` · USD ${t.cost.toFixed(4)}` : ''}</p>}
              </div>)}
          {busy && <p className="text-[12px] text-amber">Looking it up…</p>}
          {err && <ErrorBox msg={err} />}
          <div ref={end} />
        </div>
        <form className="flex gap-2 border-t border-line p-2" onSubmit={e => { e.preventDefault(); void send(q) }}>
          <input className="input min-w-0 flex-1" placeholder={off ? 'AI is off' : 'Ask a question…'} value={q} maxLength={2000} disabled={!!off} onChange={e => setQ(e.target.value)} aria-label="Your question" />
          <button className="btn" disabled={busy || !!off || q.trim().length < 3}>Ask</button>
        </form>
      </section>
      <p className="px-1 text-[11px] text-muted">{llm ? `${llm.ask_model} · this month USD ${llm.spent_usd.toFixed(2)} of a USD ${llm.cap_usd} cap (all AI features together).` : ''} Answers can be wrong: they are AI, built only from this app's data. Not advice.</p>
    </div>
  )
}
