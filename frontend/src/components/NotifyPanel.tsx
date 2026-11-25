// SET: phone notifications (turn on for this device, test, which channel the alerts use) and the AI spending status.
import { useCallback, useEffect, useState } from 'react'
import { api, type LlmStatus, type NotifyStatus } from '../api'
import { currentSubscription, isIos, standalone, support, turnOff, turnOn } from '../push'
import { ErrorBox, Section } from './ui'

const MODE_WORDS: Record<string, string> = {
  telegram: 'Telegram only (no phone has turned notifications on yet)',
  both: 'Phone notifications and Telegram, for the first week',
  push: 'Phone notifications; Telegram only if no phone gets a message',
}

export default function NotifyPanel({ admin }: { admin: boolean }) {
  const [st, setSt] = useState<NotifyStatus | null>(null)
  const [llm, setLlm] = useState<LlmStatus | null>(null)
  const [here, setHere] = useState<boolean | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => {
    api.notifyStatus().then(setSt).catch(e => setErr(String(e.message ?? e)))
    api.llmStatus().then(setLlm).catch(() => {})
    currentSubscription().then(s => setHere(!!s)).catch(() => setHere(false))
  }, [])
  useEffect(() => { load() }, [load])
  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true); setErr(null); setMsg(null)
    try { await fn(); setMsg(done); load() } catch (e) { setErr(String((e as Error).message)) } finally { setBusy(false) }
  }
  const sup = support()
  const trialLeft = st?.state.mode === 'both' && st.state.trial_from
    ? Math.max(0, st.trial_days - Math.floor((Date.now() - new Date(st.state.trial_from + 'Z').getTime()) / 86_400_000)) : null
  return (
    <Section title="Phone notifications & AI">
      <div className="grid gap-4 lg:grid-cols-2 [&>*]:min-w-0">
        <div className="space-y-2 text-[12px]">
          <div className="label">This device</div>
          {sup === 'not-installed-ios' && <p className="text-warn">On iPhone or iPad, open the app from its home-screen icon (Share → Add to Home Screen in Safari), then come back here. Notifications don't work in a Safari tab. iOS 16.4 or newer is needed.</p>}
          {sup === 'no-sw' && <p className="text-warn">This browser can't receive notifications (or the app isn't opened over https).</p>}
          {sup === 'denied' && <p className="text-warn">Notifications are blocked for this app. {isIos() ? 'On iPhone: Settings → Notifications → CSE Advisor → Allow.' : 'Allow them in the browser\'s site settings.'}</p>}
          {sup === 'ok' && (here
            ? <p>Notifications are <b className="text-bull">on</b> for this device.</p>
            : <p>Notifications are off on this device{isIos() && standalone() ? ' (home-screen app: ready)' : ''}.</p>)}
          <div className="flex flex-wrap gap-1.5">
            {sup === 'ok' && !here && <button className="btn" disabled={busy} onClick={() => act(turnOn, 'Notifications turned on. Send a test to check.')}>Turn on notifications</button>}
            {here && <button className="btn" disabled={busy} onClick={() => act(async () => { const r = await api.pushTest(); if (!r.ok) throw new Error('The test didn\'t reach any device.') }, 'Test sent: it should appear in a few seconds.')}>Send a test</button>}
            {here && <button className="btn" disabled={busy} onClick={() => act(turnOff, 'Notifications turned off for this device.')}>Turn off here</button>}
          </div>
          {msg && <p className="text-bull">{msg}</p>}
          {err && <ErrorBox msg={err} />}
          {st && st.devices.length > 0 && (
            <ul className="space-y-0.5 text-muted">{st.devices.map(d => <li key={d.id}>• {(d.device ?? 'device').replace(/^Mozilla\/5\.0 \(([^)]*)\).*/, '$1').slice(0, 60)} · last delivered {d.last_ok ? new Date(d.last_ok + 'Z').toLocaleString('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : 'not yet'}{d.fails ? ` · ${d.fails} failed` : ''}</li>)}</ul>
          )}
        </div>
        <div className="space-y-2 text-[12px]">
          <div className="label">Where alerts go</div>
          {st && <p><b className="text-fg">{MODE_WORDS[st.state.mode] ?? st.state.mode}</b>{trialLeft != null ? ` · Telegram steps back in about ${trialLeft} day${trialLeft === 1 ? '' : 's'} if every notification gets through` : ''}{st.state.forced ? ' (set by hand)' : ''}.</p>}
          {admin && st && <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="Where alerts go">
            {([['auto', 'Automatic'], ['both', 'Both'], ['push', 'Phone only'], ['telegram', 'Telegram only']] as const).map(([m, l]) =>
              <button key={m} role="radio" aria-checked={m === 'auto' ? !st.state.forced : st.state.forced === true && st.state.mode === m} className="btn !py-0 text-[11px]" disabled={busy}
                onClick={() => act(() => api.notifyMode(m), 'Saved.')}>{l}</button>)}
          </div>}
          <p className="text-muted">Automatic: phone and Telegram together for a week; if every notification gets through, Telegram then only steps in when no phone takes a message.{st && !st.telegram ? ' Telegram isn\'t set up on this server.' : ''}</p>
          <div className="label mt-3">AI (morning brief summary, Ask, news reader)</div>
          {llm && <p>{llm.on ? <b className="text-bull">On</b> : <b className="text-warn">Off</b>}{llm.why_off ? `: ${llm.why_off}` : ''}. This month: <b className="num">USD {llm.spent_usd.toFixed(2)}</b> of a <b className="num">USD {llm.cap_usd}</b> cap
            {llm.by_purpose?.length ? <span className="text-muted"> ({llm.by_purpose.map(p => `${p.purpose} ${p.calls} call${p.calls === 1 ? '' : 's'}, USD ${p.usd.toFixed(2)}`).join('; ')})</span> : ''}.</p>}
          <p className="text-muted">The cap is in backend/config/settings.yaml (llm.monthly_cap_usd); the API key goes in backend/.env as ANTHROPIC_API_KEY. At the cap, AI stops until the 1st and the brief goes out without its summary.</p>
        </div>
      </div>
    </Section>
  )
}
