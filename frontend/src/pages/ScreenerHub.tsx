// SCR: one screener with two tabs. "Candidates" is the evening ranking (the old SCR page, unchanged); "Custom screen"
// is your own screener (the old EQS page, with your saved screens). SCR, CAND, EQS and SCREEN, /eqs, G C and G X all
// land here on the right tab.
import { useSearchParams } from 'react-router-dom'
import { screenerTab, type ScreenerTab } from '../menu'
import Eqs from './Eqs'
import Screener from './Screener'

const TABS: { id: ScreenerTab; label: string; hint: string }[] = [
  { id: 'candidates', label: 'Candidates', hint: 'SCR · the liquid stocks ranked after the close' },
  { id: 'custom', label: 'Custom screen', hint: 'EQS · your own conditions over every listed stock' },
]

export default function ScreenerHub() {
  const [params, setParams] = useSearchParams()
  const tab = screenerTab(params.get('tab'))
  return (
    <>
      <div className="mx-auto max-w-[1700px] px-3 pt-3">
        <div role="tablist" aria-label="Screener" className="flex flex-wrap items-center gap-1 border-b border-line">
          <span className="mr-2 text-[12px] font-semibold uppercase tracking-wider text-amber">Screener</span>
          {TABS.map(t => (
            <button key={t.id} role="tab" aria-selected={tab === t.id} title={t.hint}
                    onClick={() => setParams(t.id === 'candidates' ? {} : { tab: t.id })}
                    className={`px-3 py-1 text-[11px] font-medium uppercase tracking-wide ${tab === t.id ? 'bg-amber text-black' : 'text-fg hover:bg-panel-3'}`}>
              {t.label}
            </button>
          ))}
        </div>
      </div>
      <div role="tabpanel">{tab === 'custom' ? <Eqs /> : <Screener />}</div>
    </>
  )
}
