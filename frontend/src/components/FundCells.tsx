// Earnings figures as table cells on CANDIDATES and All stocks: P/E, forward P/E, EPS growth on a year ago, and the results grade
// (the same figures as the EPS card on the Fundamentals tab). '–' when no quarterly EPS is known or the figure is not confirmed.
import type { EarnCompact } from '../api'

const GRADE_SHORT: Record<string, [string, string]> = {
  'STRONG BEAT': ['STRONG', 'text-bull'], TURNAROUND: ['TURN', 'text-bull'], BEAT: ['BEAT', 'text-bull'], 'IN LINE': ['IN LINE', 'text-muted'],
  MISS: ['MISS', 'text-bear'], LOSS: ['LOSS', 'text-bear'],
}

export const growthCell = (g: number | null | undefined) => g == null ? '–' : Math.abs(g) >= 10 ? (g > 0 ? '▲▲' : '▼▼') : `${g > 0 ? '+' : ''}${(g * 100).toFixed(0)}%`

export default function FundCells({ e, cls }: { e?: Partial<EarnCompact> | null; cls: string }) {
  const g = e?.grade ? GRADE_SHORT[e.grade] : null
  return (
    <>
      <td className={cls} title="Price / the last four quarters' EPS">{e?.pe == null ? '–' : e.pe.toFixed(4)}</td>
      <td className={cls} title="Price / forward TTM EPS (next quarter assumed to repeat the latest)">{e?.fwd_pe == null ? '–' : e.fwd_pe.toFixed(4)}</td>
      <td className={`${cls} ${e?.yoy_q == null ? '' : e.yoy_q > 0 ? 'text-bull' : e.yoy_q < 0 ? 'text-bear' : ''}`}
          title={e?.label ? `${e.label} EPS ${e.eps ?? ''} ${e.currency ?? 'LKR'} against the same quarter a year earlier` : undefined}>{growthCell(e?.yoy_q)}</td>
      <td className={cls} title={e?.signal ? `${e.label}: ${e.signal}` : 'not graded'}>{g ? <span className={g[1]}>{g[0]}</span> : <span className="text-muted">–</span>}</td>
    </>
  )
}
