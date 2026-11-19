// The earnings signal in the stock header (click: the Fundamentals tab, where the full card is).
import { useEffect, useState } from 'react'
import { api, type EarnSignal } from '../api'

const TONE: Record<string, string> = { 'STRONG BEAT': 'text-bull', TURNAROUND: 'text-bull', BEAT: 'text-bull', 'IN LINE': 'text-muted', MISS: 'text-bear', LOSS: 'text-bear' }

export function EarningsChip({ symbol, onOpen }: { symbol: string; onOpen: () => void }) {
  const [s, setS] = useState<{ sig: EarnSignal; label: string } | null>(null)
  useEffect(() => {
    let live = true
    setS(null)
    api.earnings(symbol).then(d => { if (live && d.available && d.signal?.grade) setS({ sig: d.signal, label: d.latest!.label }) }).catch(() => { /* the header works without it */ })
    return () => { live = false }
  }, [symbol])
  if (!s) return null
  return (
    <button className={`chip bg-panel-3 ${TONE[s.sig.grade!] ?? 'text-fg'}`} onClick={onOpen}
            title={`Latest results (${s.label}): ${s.sig.label}. ${s.sig.grade_why ?? ''} Click for the earnings card.`}>
      EPS {s.sig.grade}{s.sig.valuation && s.sig.valuation !== 'N/A' ? ` · ${s.sig.valuation}` : ''}
    </button>
  )
}
