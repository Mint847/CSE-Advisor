// Typed client for the FastAPI backend. Every call carries the signed-in user's ID token (when sign-in is on).
import { authHeader } from './auth/session'

export type Direction = 'bullish' | 'bearish' | 'neutral'
export type Status = 'forming' | 'confirmed' | 'failed' | 'expired'
export type Verdict = 'BUY' | 'WATCH' | 'AVOID' | 'HOLD' | 'TRIM' | 'SELL'

export interface Pt { time: string; price: number }
export interface Pattern {
  id: string; type: string; name: string; category: string; tier: number
  direction: Direction; status: Status; start: string; end: string; end_index: number
  anchors: (Pt & { label?: string })[]
  lines: { from: Pt; to: Pt; role: string; style: 'solid' | 'dashed' | 'dotted'; pane?: string; label?: string; dir?: 'up' | 'down' }[]
  zones: { t1: string; t2: string; low: number; high: number; role: string; label?: string }[]
  markers: { time: string; position: 'aboveBar' | 'belowBar' | 'inBar'; shape: 'circle' | 'square' | 'arrowUp' | 'arrowDown'; text: string }[]
  levels: Record<string, number>
  confidence: number; priority: number; priority_tier: 'high' | 'medium' | 'low'
  reliability: Record<string, unknown>; explanation: string
  context: Record<string, unknown> & { age_bars?: number }
  bars: string[]
  engine?: Engine
}
export type Engine = 'original' | 'analyst' | 'smc'
/** Which engines' drawings are shown on the chart. */
export type EngineMask = Record<Engine, boolean>
export const ALL_ENGINES: EngineMask = { original: true, analyst: true, smc: true }
export interface SmcEvent { kind: 'bos' | 'choch'; dir: 'up' | 'down'; level: number; date: string }
export interface SmcRange { dir: 'up' | 'down'; low: number; high: number; eq: number; pos: number; ote_low: number; ote_high: number; zone: 'discount' | 'premium'; in_ote: boolean }
export interface SmcContext {
  bias: string; last: SmcEvent | null; htf_bias: string; htf_last: SmcEvent | null; range: SmcRange | null; htf_range: SmcRange | null
  obs: { dir: 'up' | 'down'; low: number; high: number; status: string; touches: number; date: string; swept: boolean; fvg: boolean }[]
  fvgs: { dir: 'up' | 'down'; low: number; high: number; status: string; date: string }[]
  sweeps: { side: 'buy' | 'sell'; level: number; date: string }[]
  liquidity_above: number[]; liquidity_below: number[]
}
export interface Zone { price: number; low: number; high: number; touches: number; last_touch: string; first_touch: string; volume_share: number; strength: number; kind: 'support' | 'resistance'; flip?: { from: string; to: string; date: string; text: string } | null }
export interface Cluster { low: number; high: number; center: number; score: number; sources: string[]; kinds: string[]; side: string }
export interface Fib { direction: 'up' | 'down'; scale: string; move_pct: number; retracement_now: number; low: { time: string; price: number }; high: { time: string; price: number }; levels: { ratio: number; price: number }[]; extensions: { ratio: number; price: number }[] }
export interface CorpAction { id: number; kind: string; ex_date: string | null; ratio_new: number | null; ratio_old: number | null; price: number | null; listing_date: string | null; trading_date?: string | null; factor: number | null; terp?: number | null; cum_price: number | null; applied: boolean; reason?: string; manual: boolean; ignore: boolean }
export interface Signals {
  extension: { flag: boolean; extreme: boolean; pct_above_ema21: number | null; atr_above_ema21: number | null; rsi: number | null; rsi_max15?: number }
  momentum: { rsi: number | null; rsi_ma: number | null; cross_above_50: string | null; cross_below_50: string | null; above_rsi_ma: boolean; oversold_turn: boolean; overbought_turn: boolean }
  volume: { high_volume_streak: number; down_volume_rising: boolean; volume_trend: string; highest_since_peak: boolean; peak_date: string; block_trade_days: string[] }
  volatility: { guard: boolean; reasons: string[]; notes?: string[] }
  drawdown: { peak: number; peak_date: string; pct: number; cooling_off: boolean }
  today_vap?: { total_volume: number; top: { price: number; volume: number; share: number; trades: number }; rows: { price: number; volume: number; share: number; trades: number }[]; date?: string }
}
export interface Pool { price: number; kind: string; time: string | null; source: string }
export interface VolumeProfile { bins: { low: number; high: number; volume: number; share: number; in_value_area: boolean }[]; poc: number | null; va_low: number | null; va_high: number | null; hvn: number[]; lvn: number[]; lookback: number }
export interface Target { label: string; price: number; pct: number; net_pct: number; source: string }
export interface Plan {
  setup: string; setup_name: string; triggered: boolean; trigger: number | null
  buy_zone: { low: number; high: number }; ideal: number; ideal_note: string; max_chase: number
  stop: number; stop_steps: string[]; stop_pct: number; stop_net_pct: number
  targets: Target[]; reward_risk: number; cost_per_side_pct: number; actionable: boolean
  size: { qty: number; value: number; risk_lkr: number; qty_by_risk: number; qty_by_cap: number; qty_by_liquidity: number; binding: string; days_to_exit: number | null; capital: number; risk_pct: number }
  atr: number; close: number; time_stop_weeks: number; trailing: { method: string }
  entry_label?: string | null; why?: string | null; zone_sources?: string[] | null
}
export interface Reason { text: string; factor: string; strength: number; pattern_id?: string }
export interface PriceRow { label: string; price: string; how: string; pct?: number | null; net_pct?: number | null }
export interface Explanation {
  summary: string; reasons_for: Reason[]; reasons_against: Reason[]
  buy_prices: PriceRow[]; sell_prices: PriceRow[]; sizing: string | null
  scenarios: { name: string; text: string }[]; invalidation: string[]; watch_next: string[]; changes: string[]
  score_breakdown: { label: string; score: number | null; weight: number; contribution: number; available: boolean }[]
  ladder?: { side: 'support' | 'resistance'; low: number; high: number; score: number; sources: string[]; scenario: string }[]
  standing_note?: string
  entries?: { label: string; setup: string; zone: string; limit: number; trigger: number | null; stop: number; targets: number[]; rr: number; actionable: boolean; triggered: boolean; why: string | null; sources: string[] | null }[]
}
export interface PositionReview { action: Verdict; reasons: string[]; entry: number; quantity: number; close: number; pl_lkr: number; pl_pct: number; suggested_stop: number | null; chandelier: number; target: number | null }
export interface Corporate { phase: string | null; notes: string[]; score_adjustment: number; terp_today?: number; pre_rights_equivalent?: number; actions: CorpAction[]; events: { kind: string; date: string; label: string }[] }
/** One engine's output (Original, Analyst or SMC); all have the same shape. */
export interface EngineRec {
  engine?: Engine; label?: string
  verdict: Verdict; score: number; plan: Plan | null; checklist: { label: string; passed: boolean; value: string }[]
  explanation: Explanation; position_review: PositionReview | null; close: number; date: string
  red_flags: { category: string; title: string; date: string }[]; fundamental_flags?: string[]
  entries?: Plan[]; setups?: { kind: string; triggered: boolean; pattern_name: string }[]
  signals?: Signals; adjustments?: { points: number; reason: string }[]; corporate?: Corporate; smc?: SmcContext
}
export interface Agreement { state: 'agree' | 'mixed' | 'differ'; text: string }
export interface Recommendation {
  original: EngineRec; analyst: EngineRec | null; smc?: EngineRec | null; agreement: Agreement | null; close: number; date: string
  news?: { score: number | null; detail: string }; market?: { score: number | null; regime: string; detail: string }
  catalysts?: CatalystsCompact | null
  relative_strength?: RelativeStrength | null
}
/** The live price against the stored daily analysis (patterns and plans the session has already overtaken). */
export interface LiveStatus { state: string; text: string; level?: number | null }
export interface LiveOverlay {
  price?: number; time?: string; date?: string; open?: number; high?: number; low?: number; change_pct?: number
  patterns?: Record<string, LiveStatus>; plans?: Record<string, LiveStatus>; summary?: string[]
}
export interface RelativeStrength { vs_aspi: Record<string, number>; vs_sector: Record<string, number>; label: 'leader' | 'laggard' | 'in line' | 'n/a'; text: string }

/* ---- Catalysts (news, results, events) */
export type Overall = 'Supportive' | 'Neutral' | 'Cautious'
export interface ScoreRow { signal: string; reading: string; direction: -1 | 0 | 1; why: string; weight: number }
export interface CalendarRow { date: string; kind: string; title: string; detail: string; days: number }
export interface ResultsDue { period_end: string; expected: string; window: [string, string]; days: number; lag_days: number; history_lags: number[]; status: 'expected' | 'overdue'; basis: string }
export interface ResultRow { period_end: string; revenue: number | null; net_profit: number | null; eps: number | null; profit_yoy_pct: number | null; source: string; needs_review: boolean; checks?: string[] | null; url?: string | null }
export interface Reaction { session: string; r0: number; r5: number; x0?: number; x5?: number; complete: boolean }
/** The event layer (backend event_lens.py): one dated event on a stock's chart, with why it is linked to the stock,
 *  what the price did afterwards against the ASPI, and what usually follows. Display only. */
export type EventFamily = 'company' | 'rates' | 'macro' | 'policy' | 'future'
export interface EventMark {
  id: string; family: EventFamily; kind: string; scope: 'company' | 'sector' | 'market'
  at: string; timed: boolean; session: string | null; time: string
  title: string; detail: string; url: string | null; source: string; importance: number; tone: number | null; letter: string
  link: { basis: 'direct' | 'measured' | 'industry' | 'driver' | 'llm' | 'you' | 'rules' | 'market'; text: string }
  realized: { session: string; done: number; r0?: number; x0?: number; r5?: number; x5?: number; r20?: number; x20?: number; so_far?: { sessions: number; r: number; x?: number } } | null
  expected?: { dir: 'up' | 'down' | 'none' | 'unknown'; text: string; n: number; basis: 'this_stock' | 'pooled' | 'rule' | 'llm' | 'none' } | null
  window?: { from: string; to: string } | null; future: boolean; others?: string[]; grade?: string | null
  route_family?: EventFamily; stage?: 'proposed' | 'enacted'; policy_id?: string; basket?: { label: string; x5?: number | null; n: number } | null
}
export interface RoutedStats { n: number; events?: number; mean?: number; hit?: number; t?: number | null; first_half?: number | null; second_half?: number | null }
export interface RoutedStudy {
  made: string; train: [string, string]; test: [string, string]; stocks: number; caveats: string[]
  families: { family: string; label: string; events: number; linked_stocks?: number; in_sample?: boolean
    horizons: Record<string, { linked: RoutedStats; linked_abs: number | null; others_abs: number | null }> }[]
}
export interface StockEvents { symbol: string; tf: string; events: EventMark[]; families: Record<string, number>; asof: string }

export interface CatalystsCompact { overall: Overall; total: number; reasons: string[]; risk_lines: string[]; next: CalendarRow[]; results_due: ResultsDue | null; latest_results: ResultRow | null }
export interface Catalysts {
  currency?: string; symbol: string; asof: string; close: number | null
  scorecard: { overall: Overall; total: number; rows: ScoreRow[]; reasons: string[]; note: string }
  calendar: CalendarRow[]; results_due: ResultsDue | null; risk_lines: string[]; results: ResultRow[]
  dividends: { ttm_dps: number | null; ttm_yield_pct: number | null; history: { dps: number; xd: string | null; payment: string | null; fy: string | null; final: boolean }[]
    xd_drops: { xd: string; dps: number; drop: number; drop_vs_dps_pct: number; yield_pct: number }[] }
  insiders: { d90: InsiderWindow; d365: InsiderWindow; unknown_direction: number
    recent: { date: string; director: string; role: string | null; net_value: number; trades: { side: string; date: string | null; qty: number; price: number; value: number }[] }[] }
  headlines: { n30: number; tone30: number | null; items: Headline[] }
  announcements: { id: number; date: string | null; title: string; subject: string | null; summary: string | null; category: string | null; sentiment: number | null; materiality: number | null; reaction: Reaction | null }[]
  reaction_stats: { kind: string; n: number; median_day_pct: number | null; median_5d_excess_pct: number | null; pct_positive_5d: number | null; readable: boolean; note?: string }[]
  events: { kind: string; when: string; title: string; detail?: string; reaction: Reaction | null }[]
  corporate: { phase: string | null; notes: string[] }
}
export interface InsiderWindow { days: number; notices: number; buys: number; sells: number; net_value: number }
export interface Headline {
  source: string; title: string; link: string; published: string | null; tone: number | null; symbols?: string[]
  kind?: 'local' | 'company' | 'macro' | 'global'; read_by?: 'Claude' | 'keywords'; category?: string | null; theme?: string | null
  sl_market_tone?: number | null; reason?: string | null; counted?: boolean
}

/* ---- Portfolio */
export interface PortfolioFigures { cost: number; market_value?: number; unrealised_net?: number; unrealised_net_pct?: number; realised_net?: number; realised_net_pct?: number; stop?: number; pl_at_stop?: number; drop_to_stop_pct?: number }
export interface Portfolio {
  open_positions: number; invested: number; market_value: number; unrealised_net: number; unrealised_net_pct: number | null; realised_net: number
  risk_to_stops: number; positions_without_stop: string[]; largest: { symbol: string; value: number; pct: number | null } | null
  by_stock: { symbol: string; value: number; pct: number | null }[]; by_sector: { sector: string; value: number; pct: number | null }[]
  fee_pct_per_side: number; fees_paid?: number; fees_to_sell_open?: number; rows: Record<string, PortfolioFigures>
  capital?: number; invested_pct_of_capital?: number; risk_to_stops_pct_of_capital?: number; cash_estimate?: number
}
export interface Liquidity {
  grade: string; grade_notes: string[]; median_turnover_60: number; avg_turnover_20: number; adv_volume_20: number
  days_traded_pct: number; amihud: number | null; spread_est_pct: number | null
  flow: { score: number; label: string; up_down_volume_ratio: number; obv_slope_norm: number; ad_slope_norm: number; turnover_5_vs_20: number; turnover_20_vs_60: number; price_change_5d_pct: number; price_change_20d_pct: number; avg_trade_size: { last5: number; last20: number } | null }
  regime: string; regime_text: string; timeline: { state: string; start: string; end: string }[]
  turnover_series: { time: string; value: number }[]
}
export interface Trend { state: string; direction: number; score: number; quality: number; weekly: number; votes: { method: string; vote: number; detail: string }[]; atr: number; rsi: number | null; regression: { slope_pct_per_bar: number; r2: number } }
/** Chart timeframes. 1D/1W use the stored nightly analysis; the intraday ones run the engines on demand. */
export type Timeframe = '1m' | '5m' | '15m' | '1h' | '4h' | '1D' | '1W'
export const TIMEFRAMES: Timeframe[] = ['1m', '5m', '15m', '1h', '4h', '1D', '1W']
export const TF_LABEL: Record<Timeframe, string> = { '1m': '1M', '5m': '5M', '15m': '15M', '1h': '1H', '4h': '4H', '1D': '1D', '1W': '1W' }
export const isIntraday = (tf: string) => tf === '1m' || tf === '5m' || tf === '15m' || tf === '1h' || tf === '4h'
export type ChartStyle = 'candles' | 'line'
export interface Coverage { bars: number; tf: string; tv?: { from: string; to: string; bars: number }; cse?: { from: string; to: string; bars: number } }
export interface SectorToday { code: string; name: string; date: string | null; value: number | null; change_pct: number | null }
export interface Analysis {
  symbol: string; name: string; date: string; created_at: string | null; verdict: Verdict; score: number; logo: string | null
  tf?: Timeframe; time?: string; coverage?: Coverage | null; error?: string; elapsed_ms?: number
  daily?: { date: string | null; verdicts: { original: Verdict | null; analyst: Verdict | null; smc: Verdict | null } | null }
  sector?: SectorToday | null
  verdict_analyst?: Verdict | null; score_analyst?: number | null
  verdict_smc?: Verdict | null; score_smc?: number | null
  patterns: Pattern[]; levels: { zones: Zone[]; volume_profile: VolumeProfile; pools: Pool[]; pivots: { time: string; price: number; kind: string }[]
    fib?: Fib | null; anchored_profile?: VolumeProfile & { anchor?: string }; confluence?: { zone1: Cluster | null; zone2: Cluster | null; sell_zones: Cluster[] }
    events?: { kind: string; date: string; label: string }[]; ma?: Record<string, unknown> }
  liquidity: Liquidity; trend: Trend; recommendation: Recommendation
}

/** The three engines' results; older analyses lack the later engines. */
export function engines(a: Analysis): { orig: EngineRec; anly: EngineRec | null; smc: EngineRec | null; agreement: Agreement | null } {
  const r = a.recommendation as Recommendation & Partial<EngineRec>
  if (r && 'original' in r && r.original) return { orig: r.original, anly: r.analyst ?? null, smc: r.smc ?? null, agreement: r.agreement ?? null }
  return { orig: r as unknown as EngineRec, anly: null, smc: null, agreement: null }
}
export interface Bar { time: string; open: number; high: number; low: number; close: number; volume: number; est: boolean }
export interface LinePoint { time: string; value: number }
export interface Candles { symbol: string; timeframe: string; bars: Bar[]; indicators: Record<string, LinePoint[]>; adjusted?: boolean; events?: { time: string; kind: string; applied: boolean; factor: number | null; text: string }[]; coverage?: Coverage | null }
export interface SectorRow { code: string; name: string; index_name: string | null; value: number | null; change: number | null; change_pct: number | null; turnover: number | null; trades: number | null; watchlist: string[] }
export interface Mover { symbol: string; price?: number | null; change_pct?: number | null; trades?: number | null; volume?: number | null; turnover?: number | null }
export interface MarketData {
  regime: { score: number | null; regime: string; detail: string; factors: string[] }; open: boolean
  series: { time: string; aspi: number | null; spsl20: number | null; turnover: number | null; advancers: number | null; decliners: number | null
    foreign_buy?: number | null; foreign_sell?: number | null; foreign_trades?: number | null; per?: number | null; pbv?: number | null; dy?: number | null; market_cap?: number | null }[]
  sectors?: { date: string | null; rows: SectorRow[] }
  movers?: { gainers?: Mover[]; losers?: Mover[]; active?: Mover[]; updated?: string }
}
export interface WatchItem {
  symbol: string; name: string; logo: string | null; price: number | null; change_pct: number | null; sparkline: number[]; sector?: string | null
  verdict: Verdict | null; score: number | null; analysis_date: string | null; trend: string | null
  liquidity_grade: string | null; liquidity_regime: string | null
  top_pattern: { name: string; direction: Direction; status: Status; priority: number } | null
  plan: PlanSummary | null
  summary: string | null
  verdict_analyst?: Verdict | null; score_analyst?: number | null; plan_analyst?: PlanSummary | null
  zone1?: Cluster | null; summary_analyst?: string | null; agreement?: Agreement | null
  verdict_smc?: Verdict | null; score_smc?: number | null; plan_smc?: PlanSummary | null; summary_smc?: string | null
}
export interface PlanSummary { ideal: number; stop: number; actionable: boolean; zone: { low: number; high: number }; trigger: number | null; t1: number | null; label?: string | null; rr?: number | null }
export interface Quote { symbol: string; time: string; last_trade: string; open: number; high: number; low: number; close: number; prev_close: number | null; change: number | null; change_pct: number | null; volume: number | null; turnover: number | null; trades: number | null }
export interface FundRow { id?: number; period_end: string; period_type: 'Q' | 'FY'; source?: string; needs_review?: boolean; detail?: FundDetail | null; revenue?: number | null; gross_profit?: number | null; operating_profit?: number | null; net_profit?: number | null; eps?: number | null; total_assets?: number | null; total_liabilities?: number | null; total_equity?: number | null; current_assets?: number | null; current_liabilities?: number | null; total_debt?: number | null; finance_cost?: number | null; operating_cash_flow?: number | null; dividend_per_share?: number | null; shares_outstanding?: number | null; one_off_income?: number | null }
export interface Fundamentals {
  currency?: string; name: string; has_data: boolean; detail?: string; basis: string | null; score: number | null
  market: { price: number; market_cap: number | null; shares: number | null; high_52w: number | null; low_52w: number | null; ytd_high: number | null; ytd_low: number | null; all_time_high: number | null; ytd_turnover: number | null; foreign_pct: number | null }
  ratios: Record<string, number | null>; components?: { name: string; score: number; reason: string }[]; flags: string[]
  periods: FundRow[]; valuation_band?: { low: number; mid: number; high: number; method: string }
  relative?: { pe_vs_market_pct?: number; pbv_vs_market_pct?: number; market_pe: number; market_pbv: number; market_as_of?: string | null }
  /** Where each ratio came from and how fresh it is: the newest net assets per share, the quarter the EPS runs to, notes when something is skipped. */
  ratio_meta?: { margin_source?: string; ttm_as_of?: string; eps_source?: string; nav_as_of?: string; nav_source?: string | null; nav_note?: string; old_basis_note?: string }
  /** TradingView's ratios the statements never gave (display only, never scored), as at a quarter. */
  tv_ratios?: { debt_to_equity: number | null; current_ratio: number | null; cfo_to_profit: number | null; as_of: string } | null
  /** Revenue and net profit by quarter for the chart (every company, from the quarterly history). */
  quarterly_series?: { period_end: string; revenue: number | null; net_profit: number | null; eps: number | null }[]
  /** The checked quarterly figures, newest first: the ones the earnings card, the P/E and the chart use. */
  checked_quarters?: { period_end: string; revenue: number | null; net_profit: number | null; eps: number; nav_per_share: number | null
    nav_source: string | null; source: 'tv' | 'pdf' | 'manual'; status: string; check: string | null; released_at: string | null; url: string | null }[]
  price_live?: boolean
  reports: { id: number; kind: string; title: string; url: string; period: string | null; filed: string | null }[]
  next_reports?: { quarterly: ResultsDue | null; annual: (ResultsDue & { year_ended: boolean }) | null }
  beta: { aspi: number | null; spsl20: number | null }
  review?: FundRow[]
  auto?: Record<string, { source: string; detail: FundDetail | null }>
  market_valuation?: { per: number | null; pbv: number | null; date: string } | null
}
export interface FundDetail { report_id?: number; title?: string; url?: string; column?: string | null; evidence?: Record<string, string>; checks?: string[]; comparative?: boolean; confirmed?: boolean; nav_per_share?: number | null }
/** One cash flow period (amounts in LKR, outflows negative). type: Q one quarter, YTD as printed, FY a full year, TTM last 12 months. */
export interface CashFlowRow { period_end: string; type: 'Q' | 'YTD' | 'FY' | 'TTM'; months: number | null; cfo: number | null; cfi: number | null; cff: number | null
  capex: number | null; fcf: number | null; dividends_paid: number | null; net_change: number | null; source: 'pdf' | 'derived' | 'tv' | 'manual'
  status: 'verified' | 'unverified' | 'mismatch'; entity: string | null; check: string | null; tv: Record<string, number> | null; evidence: Record<string, string> | null; report_id: number | null }
export type FlowVerdict = 'positive' | 'negative' | 'normal' | 'normal for this industry' | 'not meaningful' | 'watch' | 'neutral'
/** The DES "Cash flows" card (display only: not in the fundamental score or BUY/HOLD). */
export interface CashFlowReading {
  symbol: string; industry: string | null; sector: string | null; available: boolean; note: string; sources_note: string
  profile: { key: string; label: string; why: string }
  ttm: { cfo: number | null; cfi: number | null; cff: number | null; capex: number | null; fcf: number | null; dividends_paid: number | null
    period_end: string; basis: string; sources: string[]; verified: boolean } | null
  flows?: { key: 'cfo' | 'cfi' | 'cff' | 'fcf'; label: string; value: number; sign: string; verdict: FlowVerdict; text: string; industry: string }[]
  stage?: { key: string; label: string; text: string; note: string | null }
  ratios?: { cfo_to_profit: number | null; fcf_yield_pct: number | null; capex_to_cfo: number | null; dividend_cover_fcf: number | null; fcf_5y: number | null
    fcf_to_profit_5y: number | null; capex_to_revenue_pct?: number | null; fcf_margin_pct?: number | null }
  vs_industry?: { group: string; by: string; peers: number; median: Record<string, number>; n: Record<string, number>; words: string[] } | null
  overall?: { label: string; tone: 'bull' | 'bear' | null; text: string }
  flags: string[]; quarters: CashFlowRow[]; years_cf: CashFlowRow[]
  years: { fy_end: string; revenue: number | null; net_income: number | null; fcf: number | null; ebitda: number | null; total_debt: number | null; dps: number | null }[]
  fy_end: string | null; statements_unread?: number
  /** the four periods the card offers (2 Dec 2026), each with its exact dates and how it was worked out */
  periods?: Partial<Record<CashPeriodKey, CashPeriod | null>>
  default_period?: CashPeriodKey | null
  quarterly?: { period_end: string; cfo: number | null; cfi: number | null; cff: number | null; fcf: number | null; source: string
    cfo_12m: number | null; cfo_last_year: number | null; cfo_change: number | null; mixed_basis: boolean }[]
  annual?: { fy_end: string; cfo: number | null; cfi: number | null; cff: number | null; capex: number | null; fcf: number | null
    dividends_paid: number | null; net_income: number | null; source: string | null; restated: boolean }[]
  vs_tradingview?: { period: string; period_end: string; key: 'cfo' | 'cfi' | 'cff'; label: string; statement: number; tradingview: number
    diff_pct: number | null; band: 'matches' | 'differs' | 'differs a lot' }[]
  freshness?: { report: string | null; posted: string | null; path: string | null
    next: { period: string; expected: string; deadline: string; overdue: boolean } | null }
  bank?: BankReading | null
}
export type CashPeriodKey = 'ttm' | 'ytd' | 'quarter' | 'fy'
export interface CashPeriod {
  label: string; from: string; to: string; months: number; how: string; source: string; status: string | null
  cfo: number | null; cfi: number | null; cff: number | null; capex: number | null; fcf: number | null; dividends_paid: number | null
  net_change: number | null; borrowing_raised: number | null; cash_end: number | null
  report: string | null; posted: string | null; path: string | null; restated: string[]
  parts: { sign: '+' | '−'; what: string; cfo: number | null; cfi: number | null; cff: number | null; report: string | null; posted: string | null; restated?: boolean }[]
  flows?: CashFlowReading['flows']; stage?: { key: string; label: string; text: string } | null
  vs_last_year?: { period_end: string; cfo: number | null; cfi: number | null; cff: number | null; fcf: number | null; source: string }
  mixed_basis?: boolean
}
export interface BankReading {
  available: boolean; as_at: string | null; loans: number | null; deposits: number | null; loans_to_deposits: number | null; entity?: string | null
  growth: Partial<Record<'12m' | 'ytd' | 'quarter', { since: string; loans_pct: number | null; deposits_pct: number | null }>>
  borrowing_12m: number | null; borrowing_ytd: number | null; dividends_12m: number | null; cash_end: number | null
  history: { period_end: string; loans: number | null; deposits: number | null }[]; words: string[]; statements_needed: boolean
}
export interface IntrinsicModel { label: string; value: number | null; bear: number | null; bull: number | null; weight: number; used: boolean }
/** The DES "Intrinsic value" card: the model matched to the industry, its inputs, scenarios and sensitivity (display only). */
export interface Intrinsic {
  symbol: string; price: number | null; profile: string; available: boolean; reason?: string; note: string; asof: string
  industry: string | null; sector: string | null
  base?: number; bear?: number; bull?: number; mos_pct?: number; verdict?: 'below' | 'lower half' | 'upper half' | 'above'
  main_model?: 'dcf' | 'ri' | 'nav' | 'ddm' | 'epv'; why_model?: string; weights: Record<string, number>
  models: Record<string, IntrinsicModel>
  inputs?: { rf_pct: number; rf_source: string; rf_as_of: string | null; beta_raw: number | null; beta: number; beta_source: string; erp_pct: number
    ke_pct: number; kd_pct: number; wacc_pct: number; debt_weight_pct: number; tax_pct: number; g1_pct: number; g1_from: string[]; tg_pct: number
    payout_pct: number | null; roe_pct: number | null; roe_source: string; net_debt: number | null; total_debt: number | null; cash: number | null
    shares: number; market_cap: number | null; nav: number | null; nav_as_of: string | null; eps_ttm: number | null; dividend_12m: number | null
    fcff_years: number; base_fcff: number | null; fcf_ttm: number | null }
  sensitivity?: { tg_pct: number[]; rows: { ke_pct: number; values: (number | null)[] }[] }
  implied?: { what: string; pct: number | null; text: string }
  references?: { graham_number: number | null; graham_revised: number | null; note: string }
  grade?: 'A' | 'B' | 'C'; grade_why?: string; notes: string[]
  /** What bear / bull change against the base: growth years 1-5, cost of equity and terminal growth, in percentage points. */
  scenario?: { g1_pp: number; ke_pp: number; tg_pp: number }
}
/** Fiscal-year view of a company's quarters (Fundamentals: year so far, quarters by year, records, margins). Changes are fractions. */
export type FiscalMetric = 'net_income' | 'revenue' | 'eps'
export interface FiscalCell { period: string; label: string; value: number; change: number | null; source: string; derived: boolean; unconfirmed: boolean }
/** `total` is the audited annual-report figure when there is one (`total_source` 'annual'), else the four quarters' sum (`q_sum`). */
export interface FiscalYear { fy: string; y_end: number; quarters: (FiscalCell | null)[]; complete: boolean; total: number | null; change: number | null
  q_sum: number | null; annual: number | null; total_source: 'annual' | 'quarters' | null; annual_gap: number | null }
export interface FiscalGrid { metric: FiscalMetric; label: string; q_months: string[]; years: FiscalYear[]; all_years: number }
export interface FiscalProgress { fy: string; quarters_done: number; done: number[]; span: string; ytd: number; gaps: boolean; last_fy: string | null
  ly_same: number | null; change: number | null; ly_total: number | null; of_last: number | null; needs: number | null; ly_rest: number | null
  needs_vs_ly_rest: number | null; pace_seasonal: number | null; pace_simple: number | null; status: 'ahead' | 'behind' | 'beaten' | 'complete' | null; text: string[]
  ly_total_source: 'annual' | 'quarters' | null; ly_q_sum: number | null; ly_gap: number | null }
export interface FiscalRecords { metric: FiscalMetric; since: string; quarters: number
  record_quarter: { label: string; value: number; is_latest: boolean }; latest: { label: string; value: number; rank: number; of: number }
  best_same_quarter: { label: string; value: number; is_latest: boolean; fq: number; of: number }
  record_year: { fy: string; value: number; is_latest: boolean } | null
  streak_up: number; streak_down: number; grew_last8: number; last8_of: number }
export interface FiscalMarginPoint { period: string; label: string; margin: number; derived: boolean }
export interface FiscalMargins { points: FiscalMarginPoint[]; average: number; latest: number; latest_label: string; vs_average_pp: number; year_ago: number | null
  best: { label: string; margin: number }; worst: { label: string; margin: number }; note: string | null }
export interface FiscalMetricView { grid: FiscalGrid; progress: FiscalProgress | null; records: FiscalRecords | null; warning?: string | null }
export interface Fiscal { symbol: string; fy_end_month: number; fy_assumed: boolean; quarters: number; q_months: string[]
  metrics: Partial<Record<FiscalMetric, FiscalMetricView>>; margins: FiscalMargins | null; data_notes: string[]; reason?: string }
export interface IntrinsicOverrides { erp?: number; g1?: number; tg?: number; beta?: number }
export interface ValueStudyStats { years: number; n: number; from?: number; to?: number; groups?: { group: string; mean: number }[]; spread?: number; t?: number | null
  hit_years?: number; early?: number | null; held_out?: number; held_out_years?: number[]; by_year?: Record<string, number>; held?: boolean }
/** Quant Lab › Value: margin of safety and cash flow readings against the next 12 months' return vs the ASPI. */
export interface ValueStudy { made: string; observations: number; companies: number; years: number[]; round_trip_cost: number
  tests: Record<string, { label: string; all: ValueStudyStats; liquid: ValueStudyStats }>; verdict: string[]; caveats: string[] }
export interface AnnouncementRow { id: number; date: string | null; title: string; body: string | null; category: string | null; sentiment: number | null; materiality: number | null }
/** A split, bonus or rights issue recorded after the buy date; for a split/bonus, the quantity and price in today's shares. */
export interface CorpHint { id: number; kind: string; ex_date: string; ratio: string | null; share_multiplier: number | null; text: string; suggest?: { quantity: number; entry_price: number } }
export interface CostInfo { per_side_pct: number; slippage_pct: number; parts: { label: string; pct: number }[] }
export interface PositionRow { id: number; symbol: string; entry_date: string; entry_price: number; quantity: number; stop: number | null; target: number | null; closed: boolean; exit_date: string | null; exit_price: number | null; notes: string | null; price: number | null; review: PositionReview | null; verdict: Verdict | null; review_analyst?: PositionReview | null; verdict_analyst?: Verdict | null; review_smc?: PositionReview | null; verdict_smc?: Verdict | null; warnings?: ExitWarning[]; corp_since_entry?: CorpHint[]; review_updating?: boolean }
export interface ExitWarning { kind: 'pattern' | 'trend'; id: string | null; title: string; text: string; crossed_today?: boolean }
/** One year of daily prices: volatility, Sharpe, beta to the ASPI and the worst fall (same maths as the QNT tab). */
export interface QuantCols { vol: number | null; sharpe: number | null; beta: number | null; mdd: number | null }
export interface ScreenerRow {
  symbol: string; name: string; close: number | null; chg1d: number | null; ret20: number | null; ret60: number | null; ret120: number | null
  rs120: number | null; dist52: number | null; ext20: number | null; trendup: boolean; above50: boolean; turn: number | null; rs_rank: number | null
  qualifies: boolean; hits: number; missing: string[]; reason: string; on_watchlist: boolean; quant?: QuantCols | null; earn?: EarnCompact | null
}
export interface ScreenerData {
  run: { date: string; created_at: string; rows: ScreenerRow[]; meta: { rule: string; tested: string; checked: number; failed: string[]; liquid: number; qualifying: number
    min_median_turnover_lkr: number; aspi_ret120: number | null; breadth_above50: number | null; last_bar: string; full_recheck: boolean; seconds: number } } | null
  progress: { running: boolean; done: number; total: number; phase: string }
  enabled: boolean
}
export interface JournalStats { group: string; calls: number; entered: number; n20: number; mean20: number | null; win20: number | null; n60: number; mean60: number | null; win60: number | null
  plan_n: number; target_first: number | null; stop_first: number | null; plan_mean_net: number | null; reference: { n: number; plan_target_first: number; plan_stop_first: number; mean_net: number } | null }
export interface JournalRow { id: number; symbol: string; date: string; engine: 'original' | 'analyst' | 'smc'; verdict: Verdict; setup: string | null; triggered: boolean; close: number
  plan: { zl: number; zh: number; ideal: number; stop: number; t1: number | null }; rule_ok: boolean | null
  outcome: { entered: boolean; entry_px: number | null; r5?: number | null; r20?: number | null; r40?: number | null; r60?: number | null; plan?: string; plan_net?: number } | null }
export interface JournalData { total: number; scored: number; since: string | null; groups: JournalStats[]; recent: JournalRow[] }
export interface WatchList { id: number; name: string; count: number }
export interface ListsInfo { lists: WatchList[]; portfolio: number; max_lists: number }
export interface AllStock {
  symbol: string; name: string; price: number | null; change_pct: number | null; volume: number | null; turnover: number | null
  trades: number | null; market_cap: number | null; traded: string | null; sector?: string | null; industry?: string | null
  lists: number[]; held: boolean; candidate: { qualifies: boolean; hits: number; rs_rank: number | null } | null; quant?: QuantCols | null; earn?: EarnCompact | null
  /** The S&P/CSE-style sector code (BNK, DF, CG …; OTH = unclassified): sectors.py, display only. */
  cse_sector?: string
  iv?: { base: number | null; grade: string | null; stage: string | null; fcf_yield: number | null; model: string | null; price: number | null } | null
}
export interface SectorIndex { value: number | null; change_pct: number | null; date: string | null; turnover?: number | null; live?: boolean }
export interface SectorSummary {
  code: string; name: string; count: number; index: SectorIndex | null; up: number; down: number; flat: number
  median_change: number | null; turnover: number; market_cap: number | null; median_pe: number | null; median_iv_mos: number | null
  best: { symbol: string; change_pct: number } | null; worst: { symbol: string; change_pct: number } | null; tracked: number
}
export interface SectorWatch {
  verdict: Verdict | null; score: number | null; verdict_analyst: Verdict | null; score_analyst: number | null; verdict_smc: Verdict | null
  score_smc: number | null; agreement: Agreement | null; trend: string | null; liquidity_grade: string | null
  top_pattern: { name: string; direction: string; status: string; priority: number } | null; plan: PlanSummary | null; analysis_date: string | null
}
export type SectorStock = AllStock & { iv_mos: number | null; tracked: boolean; watch?: SectorWatch }
export interface SectorViewData { sector: SectorSummary; rows: SectorStock[]; sectors: { code: string; name: string }[] }
export interface HeatStock { symbol: string; name: string; price: number; change_pct: number; turnover: number; market_cap: number; sector: string; industry: string | null; mine: boolean }
export interface Heatmap { stocks: HeatStock[]; meta_age_days: number | null; indices: { code: string; name: string; change_pct: number | null; value: number | null }[]; indices_date: string | null }
export interface FeedItem { type: 'announcement' | 'headline'; id: string; at: string | null; title: string; source: string; symbols: string[]; category: string | null; tone: number | null; importance: number | null; link: string | null; detail: string | null }
export interface Feed { count: number; items: FeedItem[]; names: Record<string, string> }
export interface CalEvent { symbol: string; date: string; kind: string; title: string; detail: string; days: number; sessions?: number | null; mine: boolean }
export interface Calendar { today: string; events: CalEvent[]; names: Record<string, string> }
export interface KeyStats {
  price: number | null; prev_close: number | null; day_low: number | null; day_high: number | null; hi_52w: number | null; lo_52w: number | null; pos_52w: number | null
  pct_from_high: number | null; hi_ytd: number | null; lo_ytd: number | null; hi_all: number | null; lo_all: number | null; volume_ytd: number | null; volume_12m: number | null
  turnover_ytd: number | null; market_cap: number | null; market_cap_pct: number | null; foreign_pct: number | null; shares_issued: number | null; par: number | null
  sector: string | null; industry: string | null; isin: string | null
}
export interface QuoteCard { quote: AllStock; stats: KeyStats; lists: number[]; held: boolean; tracked: boolean }
/* ---- Indices, currencies and commodities as securities (/sec/ASPI, USDLKR GP) */
export type SecClass = 'Index' | 'Curncy' | 'Comdty'
export interface SecInfo {
  code: string; symbol: string; cls: SecClass; cls_label: string; name: string; unit: string; tv: string | null; line_only: boolean; monthly: boolean
  touches: string; industries: string[]; close?: number; date?: string; change_pct?: number | null
}
export interface SecStats { last: number; date: string; w1: number | null; m1: number | null; m3: number | null; y1: number | null; ytd: number | null; hi52: number | null; lo52: number | null; first: string; bars: number }
export interface SecDetail extends SecInfo {
  quote: { close: number | null; date: string | null; change_pct: number | null; source: string; delay_min: number | null }
  stats: SecStats | Record<string, never>
  link: { verdict: string | null; text: string | null; period: string | null; date: string | null } | null
  market: { date: string; turnover: number | null; trades: number | null; advancers: number | null; decliners: number | null; foreign_buy: number | null; foreign_sell: number | null; per: number | null } | null
}
export interface SecNews { code: string; words: string[]; items: { source: string; title: string; link: string; published: string | null; tone: number | null; kind: string | null }[] }

/* ---- Sri Lanka economy beyond rates (Phase C): releases and surprises, indicators, liquidity, fuel / power / tax */
export interface EconRelease {
  id: string; kind: string; label: string; unit: string; title: string; date: string; at: string | null; actual: number
  previous: number | null; forecast: number | null; expected: number | null; basis: 'consensus' | 'previous' | 'none'
  surprise: number | null; z: number | null; size: 'big' | 'notable' | 'small' | null; n_history: number; source: string
}
export interface EconUpcoming { id: string; kind: string; label: string; date: string; at: string | null; previous: number | null; forecast: number | null; basis: string }
export interface EconIndicator { symbol: string; code: string; label: string; unit: string; period: string; date: string; value: number; previous: number | null; spark: number[] }
export type EconPts = [string, number][]
export interface EconData {
  releases: EconRelease[]; upcoming: EconUpcoming[]; indicators: EconIndicator[]; taxes: EconIndicator[]
  liquidity: { excess: EconPts; call: EconPts; interbank: EconPts; srr: EconPts; slfr: EconPts; opr: EconPts; m0: EconIndicator | null; note: string }
  valuation: { points: { date: string; pe: number; ey: number; tbill: number; spread: number }[]; last: { date: string; pe: number; ey: number; tbill: number; spread: number; text: string } | null; since: string | null; note: string }
  admin: { fuel: { date: string; grade: string; label: string; change: number; title: string; source: string }[]; power: { date: string; change: number; title: string; source: string }[]
    prices: Record<string, { label: string; price: number; date: string }>; next_fuel_review: string; note: string }
  surprise_note: string
  imf: ImfStatus
  isb: IsbView
  ratings: RatingRow[]
}
export interface EcoTile { id: string; label: string; value: number | null; text: string; date?: string | null; change?: number | null; change_text?: string | null
  tone?: 'good' | 'bad' | null; to: string; note: string; spark: number[] }
export interface EcoLink { key: string; label?: string; name?: string; n?: number; text: string; to?: string; together?: string; together_words?: string
  ahead?: string; ahead_words?: string; clear?: number; tested?: number; chance?: number }
export interface EcoPage { tiles: EcoTile[]; asof: string; ratings: RatingRow[]
  links: { series: EcoLink[]; events: EcoLink[]; rates: EcoLink[]; factors: EcoLink[]; note: string; period?: string | null } }
export interface ImfEvent { id: string; kind: 'imf_mission' | 'imf_sla' | 'imf_board' | 'imf_setback' | 'imf_sched'; label: string; date: string; title: string
  amount: number | null; review: string | null; end: boolean; source: string }
export interface ImfStatus {
  programme: { name: string; approved: string; months: number; ends: string; size: string }
  stage: string | null; last: Record<string, ImfEvent | null>; next: { date: string; basis: 'set' | 'announced' | 'estimate'; note: string } | null
  timeline: ImfEvent[]; count: number
}
export interface IsbBond { isin: string; coupon: number; maturity: string; label: string; tv?: string; price: number | null; date?: string; day?: number | null
  m1?: number | null; first?: number; first_date?: string; hi52?: number; lo52?: number; stale?: boolean; spark?: number[] }
export interface IsbView { bonds: IsbBond[]; asof: string | null; shock_pts: number; note: string
  index: { level: number; day_pts: number; n: number; m1_pct: number | null; points: { date: string; level: number }[] } | null }
export interface EconStudyRow { kind: string; label: string; side: 'above' | 'below' | 'in line'; n: number; r0: number | null; r5: number | null; r20: number | null; n_r0: number; n_r5: number; n_r20: number }

export interface GlobalQuote {
  close: number | null; change_pct: number | null; change?: number | null; open?: number | null; high?: number | null; low?: number | null
  volume?: number | null; avg_volume_30d?: number | null; market_cap?: number | null; currency?: string | null; sector?: string | null; industry?: string | null
  hi_52w?: number | null; lo_52w?: number | null; perf_w?: number | null; perf_1m?: number | null; perf_3m?: number | null; perf_ytd?: number | null; perf_1y?: number | null
  pe?: number | null; div_yield?: number | null; delay_min?: number | null; name?: string | null; stored?: boolean
  /** The currency of market cap and TradingView's other single figures (USD for Korean stocks, whose prices are in KRW). */
  figures_currency?: string | null
  /** US pre-market / after-hours change (%), and when the live watcher last read this quote (UTC ISO). */
  pre_change?: number | null; post_change?: number | null; live_at?: string | null
}
export interface GlobalHeadline { title: string; link: string; outlet: string | null; published: string | null; tone: number | null; market: boolean }
export interface GlobalRow {
  symbol: string; ticker: string; exchange: string; name: string; group: string; currency: string | null; quote: GlobalQuote | null; spark: number[]
  analysis: { date: string; verdict: Verdict; score: number; verdict_analyst: Verdict | null; score_analyst: number | null; verdict_smc: Verdict | null; score_smc: number | null } | null
  move: { date: string; pct: number; headline: GlobalHeadline | null } | null
  headline: GlobalHeadline | null
  earn?: WorldEarnBrief | null
}
/** The GLB list's earnings columns (no network: from the stored TradingView figures). */
export interface WorldEarnBrief {
  currency?: string | null; figures_currency?: string | null; next: string | null; next_time: 'amc' | 'bmo' | null; next_colombo: string | null; days: number | null; pe: number | null; fwd_pe: number | null
  surprise: number | null; rev_surprise: number | null; grade: string | null; period: string | null; reported: string | null
}
export interface GlobalList { rows: GlobalRow[]; groups: string[]; move_pct: number; run: { at: string; ok: boolean } | null; running: boolean; ipos?: IpoRow[]
  live?: { at: string | null; error: string | null } }
export interface WorldNext { date: string; time: 'amc' | 'bmo' | null; when: string; at_utc: string | null; colombo: string | null; eps_est: number | null; rev_est: number | null; est_currency: string; days: number }
export interface WorldQuarter {
  period: string; label: string; eps: number; yoy: number | null; revenue: number | null; net_income: number | null; rev_yoy: number | null
  eps_actual: number | null; eps_estimate: number | null; eps_surprise: number | null; revenue_actual: number | null; revenue_estimate: number | null
  rev_surprise: number | null; est_currency: string | null; reported_at: string | null; reported_colombo: string | null; report_time: string | null
  sec_eps: number | null; sec_form: string | null; source: string
}
export interface WorldEarnings {
  available: boolean; reason?: string; symbol: string; name: string; currency?: string | null; trade_currency?: string | null
  price?: { price: number | null; as_of: string | null }
  card?: { complete: boolean; reason?: string; periods?: string[]; ttm: number; fwd_ttm: number; ttm_prev: number | null; qoq: number | null; yoy_q: number | null; yoy_ttm: number | null; pe: number | null; fwd_pe: number | null }
  quarters?: WorldQuarter[]; card_quarters?: WorldQuarter[]; latest?: WorldQuarter
  signal?: { gradable: boolean; grade: string | null; grade_why?: string; why?: string; valuation: string | null; valuation_why?: string; reaction: string | null; reaction_why?: string; rank: number | null; label: string | null; notes: string[]; basis?: 'estimate' | 'year_ago' }
  grid?: { label: string; per: number; value: number; increase: number }[]
  next: WorldNext | null
  peers?: { sector: string | null; pe: number | null; fwd_pe: number | null; n: number | null } | null
  ratios?: { pe: number | null; fwd_pe: number | null; ps: number | null; net_margin: number | null; roe: number | null; debt_to_equity: number | null; market_cap: number | null; dividend_yield: number | null; eps_ttm: number | null; revenue_ttm: number | null; net_income_ttm: number | null }
  analysts?: { rating: string | null; mark: number | null; target: number | null; target_currency?: string; upside: number | null }
  notes?: string[]; sec?: boolean; updated_at?: string | null
  /** TradingView's single figures (market cap, TTM revenue / profit, estimates, target): USD for Korean stocks. */
  figures_currency?: string | null
}
export interface RateEventRow {
  id: string; kind: 'decision' | 'cpi' | 'ncpi' | 'gdp' | 'crr'; date: string; at: string | null; title: string
  actual: number | null; previous: number | null; forecast: number | null; days: number
  change_bp?: number | null; surprise_bp?: number | null; text?: string; verb?: string
}
export interface CurvePoint { maturity: string; years: number; mid: number; bid: number; ask: number; prev_mid: number | null }
export interface Curve { date: string; session: 'open' | 'close'; points: CurvePoint[] }
/** The government bond curve (lk_curve.py): every listed bond's ICE price on TradingView, smoothed to fixed maturities. */
export interface YcPoint { tenor: string; label: string; years: number; yield: number }
export interface YcRow {
  tenor: string; label: string; years: number; yield: number; source: 'fit' | 'auction'; source_date?: string; zero_price: number
  ch_w1: number | null; ch_m1: number | null; ch_m6: number | null; ch_y1: number | null; vs_policy_bp: number | null
  duration: number; up_100: number; up_50: number; down_50: number; down_100: number
}
export interface YcBond { isin: string; coupon: number; maturity: string; years: number; price: number; ytm: number; stale: boolean; fit_gap_bp: number | null }
export interface YcSpread { key: string; label: string; bp: number; shape: 'normal' | 'flat' | 'inverted' | null; ch_m1: number | null; trend: 'steepening' | 'flattening' | null }
export interface YcHistoryRow { year: number; date: string; partial: boolean; values: Record<string, number | null>; spread_10_2: number | null }
export interface YcPeer { cc: string; name: string; symbol: string; yield: number; date: string; ch_m1: number | null; lk_spread_bp: number | null }
export interface YieldCurve {
  date: string
  curves: { now: { date: string; points: YcPoint[] }; w1?: { date: string; points: YcPoint[] }; m1?: { date: string; points: YcPoint[] }
            m6?: { date: string; points: YcPoint[] }; y1?: { date: string; points: YcPoint[] } }
  table: YcRow[]; spreads: YcSpread[]; matrix: { tenors: string[]; rows: (number | null)[][] }; bonds: YcBond[]
  dealer: (Curve & { gap_bp: number | null }) | null; policy: { value: number; date: string } | null
  fit: { rms_bp: number; n: number; dropped: number } | null; line: [number, number][]
  quality: { bonds: number; stale: number; ice_date: string; dealer_date: string | null }
  history: YcHistoryRow[]; spread_series: [string, number][]; peers: YcPeer[]
}
export interface RatingRow { id: number; agency: string; date: string; rating: string; scale: 'fc' | 'lc'; outlook: string | null; action: string | null
  title: string | null; url: string | null; source: 'headline' | 'manual' }
export interface Ratings { latest: RatingRow[]; history: RatingRow[] }
export interface RateRow { code: string; label: string; value: number; as_of: string; d1: number | null; w1: number | null; m1: number | null; since_decision: number | null }
export interface StudyCell { n: number; median?: number; mean?: number; up?: number; few?: boolean }
export interface RatesStudy {
  by_kind: Record<'hike' | 'cut' | 'hold', Record<string, Record<string, StudyCell>>>
  by_surprise: Record<'surprise' | 'expected', Record<string, Record<string, StudyCell>>>
  recent: { date: string; kind: string; change_bp: number; rate: number; surprise: boolean | null; returns: Record<string, Record<string, number>> }[]
  series: Record<string, string>; horizons: number[]; counts: Record<string, number>; since: string | null; run_at: string
  available: Record<string, [string, string]>
}
export interface Rates {
  opr: { value: number; as_of: string } | null; last_decision: RateEventRow | null; next_decision: RateEventRow | null
  cpi: { value: number; as_of: string; real_rate: number | null } | null; usdlkr: { value: number; as_of: string } | null
  table: RateRow[]; charts: Record<string, [string, number][]>; labels: Record<string, string>; policy_all: [string, number][]
  curves: { now: Curve | null; week?: Curve | null; month?: Curve | null; decision?: Curve | null }
  decisions: RateEventRow[]; upcoming: RateEventRow[]; releases: RateEventRow[]; study: RatesStudy | null
  mine_since_decision: { symbol: string; change: number; as_of: string }[]
  headlines: { title: string; link: string; outlet: string | null; published: string | null }[]
  sources: { feed: string | null; calendar: string | null; policy: string | null; monthly?: string | null }; years: number
  watch?: RatesWatch
  outlook: RatesOutlook | null; vs_bills: RatesVsBills | null; auctions: RatesAuctions | null; monthly: RatesMonthly | null
  sensitivity: RatesSensitivity | null
  yield_curve?: YieldCurve | null; ratings?: Ratings | null
  curve_load?: { text: string | null; at: string | null; bonds: number; prices: number } | null
}
export type PricingVerdict = 'hike' | 'cut' | 'none' | 'unknown'
/** What the rates watcher is doing: times are UTC ISO without a zone. */
export interface RatesWatch {
  feed_every_minutes: number; release_every_minutes: number; hours: string; weekends: boolean; in_hours: boolean
  last: { feed: string | null; calendar: string | null; policy: string | null; monthly?: string | null }
  errors: Record<string, { since: string; at: string; error: string }>
  due: { id: string; kind: string; label: string; date: string }[]
}
export interface RatesPricingLeg {
  date: string; spread_bp: number; usual_bp: number | null; excess_bp: number | null; n: number; stale: boolean; verdict: PricingVerdict
  settling: boolean; yield: number | null; history: [string, number][]
}
export interface RatesOutlook {
  pricing: { m12: RatesPricingLeg | null; m3: RatesPricingLeg | null; verdict: PricingVerdict; words: string; text: string; threshold_bp: number }
  inflation: { value: number; date: string; target: number; band: number; zone: 'above' | 'below' | 'inside'; gap_pp: number; move_3m: number | null
    trend: 'rising' | 'falling' | 'steady' | null; real_rate: number | null; opr: number | null; text: string; history: [string, number][] } | null
  stance: { label: 'Tightening' | 'Easing' | 'On hold'; score: number; lean: string | null; parts: { factor: string; sign: number; text: string }[]
    history?: { kind: string; n: number; median: number; up: number | null; few: boolean | null; text: string } }
  preview: { date: string; days: number; forecast: number | null; now: number | null; verdict: PricingVerdict; stance: string; text: string } | null
}
export interface RatesGap { pe: number; earnings_yield: number; dividend_yield: number | null; dividend_yield_net: number | null; bill: number; bill_net: number; gap_pp: number; dy_gap_pp: number | null }
export interface RatesVsBills {
  now: RatesGap | null; text?: string; pe_source: string | null; pe_date: string | null; bill_label: string | null; bill_date: string | null
  tbill_tax_pct: number; dividend_tax_pct: number
  history: [string, number, number, number][]; aspi: [string, number][]; bills: Record<string, [string, number][]>
  portfolio?: { yield: number; value: number; income: number; dividend_net: number; vs_bill_pp: number | null; blr: number | null
    stocks: { symbol: string; yield: number | null }[] } | null
}
export interface RatesAuction {
  date: string; offered: number | null; sold: number | null; ratio: number | null
  tenors: Record<string, { yield: number | null; change_bp: number | null; offered: number | null; sold: number | null }>
}
export interface RatesAuctions {
  rows: RatesAuction[]; last: RatesAuction | null; weak_pct: number; text: string | null; n_all: number
  after: Record<'weak' | 'normal', { n: number; median_bp: number | null; up: number | null }>
}
export interface RatesMonthlyCard { label: string; unit: string; value: number; date: string; change_3m: number | null; what: string; points: [string, number][] }
export interface RatesMonthly { blr: RatesMonthlyCard | null; psc: RatesMonthlyCard | null; m2: RatesMonthlyCard | null; fer: RatesMonthlyCard | null; notes: string[] }
export interface RateSensRow {
  symbol: string; why: 'yours' | 'bank' | 'finance'; name: string | null; sector: string | null; industry: string | null; debt_to_equity: number | null
  beta: number | null; se: number | null; t: number | null; n: number; r2: number | null; clear: boolean; words: string
  after: Record<'hike' | 'cut', { n: number; median: number | null }> | null
}
export interface RatesSensitivity {
  run_at: string; since: string; rate: string; rows: RateSensRow[]; decisions: { hike: number; cut: number }
  market: { beta: number; se: number; t: number | null; n: number; words: string } | null
}
/** One market's session for the GLB timers (UTC ISO times; the browser does the ticking). */
export interface WorldSession {
  market: string; label: string; zone: string; status: 'open' | 'lunch' | 'pre' | 'post' | 'closed' | 'holiday'; local_time: string; day: string
  open_at: string | null; close_at: string | null; breaks: [string, string][]; next_open_at: string | null; last_close_at: string | null
  early_close: string | null; holidays_known: boolean; pre_at?: string; post_until?: string
  segments: { start: string; end: string; kind: 'regular' | 'pre' | 'post' }[]
}
export interface WorldMarket {
  market: string; label: string; status: 'open' | 'lunch' | 'pre' | 'post' | 'closed' | 'holiday'; open: boolean; local_time: string
  next_change: string | null; next_what: 'opens' | 'closes' | 'reopens' | null; next_colombo: string | null; early_close: string | null; holidays_known: boolean
}
export interface WorldFiling { form: string; label: string; date: string; report_date: string | null; items: string[]; results: boolean; url: string; insider: boolean }
export interface WorldFundRow { period_end: string; revenue?: number; net_income?: number; eps?: number; cfo?: number; cash?: number; debt?: number; equity?: number; assets?: number; _derived?: string[] }
export interface WorldFilings {
  symbol: string; name: string; us: boolean; sec_enabled: boolean; finnhub_enabled: boolean; cik?: number; sec_url?: string; sic?: string | null; fiscal_year_end?: string | null
  filings: WorldFiling[]
  fundamentals: { source: 'sec' | 'tradingview'; currency: string | null; labels: Record<string, string>; quarters: WorldFundRow[]; years: WorldFundRow[]
    ratios: { revenue_ttm?: number | null; net_income_ttm?: number | null; cfo_ttm?: number | null; net_margin: number | null; roe: number | null; debt_to_equity: number | null; ps: number | null; pb: number | null; cfo_to_profit: number | null; as_of: string | null; market_cap: number | null } } | null
  insiders: { source: 'finnhub'; days: number; buys: number; buy_value: number; sells: number; sell_value: number; people: { name: string; net: number }[] } | { source: 'sec'; forms: number; since: string } | null
  notes: string[]
}
export interface WorldCalRow extends WorldNext { symbol: string; ticker: string; name: string }
export interface IpoRow {
  key: string; name: string; symbol: string | null; exchange: string | null; status: 'filed' | 'expected' | 'priced' | 'trading' | 'withdrawn'; date: string | null
  price_low: number | null; price_high: number | null; price: number | null; shares: number | null; deal_usd: number | null; first_filed: string | null
  last_filing: string | null; last_filing_date: string | null; watched: boolean; qualifies: boolean; first_open: number | null; first_close: number | null
  glb: string | null; sources: string[]; sec_url: string | null
}
export interface IpoList { upcoming: IpoRow[]; recent: IpoRow[]; smaller: IpoRow[]; watch: { id: number; name: string }[]; min_deal_usd: number
  sources: { finnhub: boolean; sec: boolean; calendar_at: string | null; sec_at: string | null } }
export interface GlobalMoveRow { date: string; pct: number; checked: boolean; headlines: GlobalHeadline[] }
export interface GlobalNews { symbol: string; name: string; aliases: string[]; move_pct: number; moves: GlobalMoveRow[]; recent: GlobalHeadline[]; searching: boolean }
export interface GlobalQuoteCard { symbol: string; name: string; group: string; aliases: string[]; quote: GlobalQuote | null }
export interface QPoint { time: string; value: number }
type QFigs = Record<string, unknown> & { missing?: Record<string, string> }
/** DVD: one cash dividend (XD = ex-dividend date: buy before it to get the dividend). */
export interface DividendRow {
  symbol: string; xd: string; payment: string | null; dps: number; label: string | null; announced: string | null; announcement_id: number
  name?: string | null; sector?: string | null; price?: number | null; yield?: number | null; mine?: boolean
  sessions_to_xd?: number | null; last_cum_day?: string | null; stage?: 'xd' | 'payment'
}
export interface DividendRank {
  symbol: string; name: string | null; sector: string | null; industry: string | null; price: number | null; ttm_dps: number | null; count: number
  yield: number | null; last_xd: string | null; next_xd: string | null
}
export interface XdStudy { n: number; median_ratio: number | null; share_full: number | null
  each?: { symbol: string; xd: string; dps: number; before: number; after: number; drop: number; ratio: number; div_pct: number }[] }
export interface Dividends {
  upcoming: DividendRow[]; ranking: DividendRank[]; study: XdStudy; days: number; tax_pct: number
  backfill: { done: number; of: number; finished: boolean }; polled: string | null; dividends_stored: number
}
export interface IncomeRow { symbol: string; xd: string; payment: string | null; dps: number; label: string | null; shares: number; gross: number; tax: number; net: number
  status: 'paid' | 'expected' | 'received' | 'not_received'; edited: boolean }
export interface ProfitRow { period: string; realised: number; dividends: number; total: number }
export interface Income {
  ledger: IncomeRow[]; tax_pct: number; fee_pct_per_side: number
  profit: { months: ProfitRow[]; years: ProfitRow[]; unrealised: number; open_cost: number }
  cash: { since: string; deposits: number; withdrawals: number; buys: number; sales: number; dividends: number; balance: number
    moves: { id: number; date: string; kind: 'deposit' | 'withdrawal'; amount: number; note: string | null }[] } | null
  totals: { this_year: number; last_12m: number; all_time: number; expected: number }
}
/** INSD: one director's trade, from a "Dealings by Directors" announcement. */
export interface InsiderTrade { symbol: string; announced: string; date: string; director: string; role: string | null; own_account: boolean | null
  side: 'buy' | 'sell'; qty: number; price: number; value: number; announcement_id: number; mine?: boolean }
export interface InsiderRank { symbol: string; name: string | null; sector: string | null; bought: number; sold: number; net: number; buyers: number; sellers: number
  trades: number; last: string; of_mcap: number | null; mine?: boolean }
export interface OwnershipNote { symbol: string; announced: string; kind: string; category: string; label: string | null; url: string | null; announcement_id: number; mine?: boolean }
export interface InsiderStudyCell { n: number; median: number | null; beat: number | null }
export interface Insiders {
  ranking: InsiderRank[]; latest: InsiderTrade[]; ownership: OwnershipNote[]; days: number
  study: { horizons: number[]; min_net: number; events: number; buy: Record<string, InsiderStudyCell>; sell: Record<string, InsiderStudyCell> }
}
export interface InsiderCardData { symbol: string; trades: InsiderTrade[]; net_90: number; net_365: number; ownership: OwnershipNote[] }
export interface CrossingRow { symbol: string; name: string | null; sector: string | null; date: string; shares: number; trades: number | null; value: number
  share_of_volume: number | null; of_mcap: number | null; close: number; mine: boolean; vs_usual: number | null; unusual: boolean }
export interface Flows {
  crossings: { day: string | null; rows: CrossingRow[]; week: { symbol: string; name: string | null; value: number; shares: number; days: number; mine: boolean }[]
    history_days: number; week_from?: string | null }
  foreign: { points: { date: string; buy: number | null; sell: number | null; net: number; net_20: number }[]; last: { date: string; buy: number | null; sell: number | null; net: number; net_20: number } | null
    net_5: number | null; net_20: number | null }
  unusual_mult: number
}
export interface PeerRow { symbol: string; name: string | null; sector: string | null; industry: string | null; price: number | null; mcap: number | null
  pe?: number | null; pbv?: number | null; dy?: number | null; roe?: number | null; eps_growth?: number | null; de?: number | null; ret_1y?: number | null
  rate_beta?: number | null; rate_clear?: boolean; nav_as_of?: string }
export interface Peers {
  available: boolean; reason?: string; symbol?: string; group?: string; by?: 'industry' | 'sector'; rows?: PeerRow[]
  median?: Record<string, number>; best?: Record<string, string>; worst?: Record<string, string>; rank?: Record<string, { better_than: number; of: number }>
  me?: PeerRow; words?: string[]
}
export interface DriverLink { n: number; r: number | null; clear: boolean; from?: string; to?: string }
export interface Driver {
  id: string; label: string; code: string; unit: string; change: 'mom' | 'yoy'; basket_label: string; why: string; available: boolean
  value?: number; date?: string; change_now?: number | null; change_date?: string | null; points?: [string, number][]; basket_points?: [string, number][]
  basket_members?: number; basket_3m?: number | null; basket_12m?: number | null; same?: DriverLink; next?: DriverLink; words?: string
}
export interface FxRow { code: string; name: string; unit: string; group: 'fx' | 'com'; touches: string; value: number; date: string
  d1: number | null; m1: number | null; y1: number | null; points: [string, number][] }
export interface ParkRow { kind: 'gov' | 'fd' | 'shares' | 'mine' | 'fund'; label: string; rate: number; tax_pct: number; net: number; end: number; gain: number
  real: number | null; source: string; risk: string; access: string; note: string | null }
export interface FdRate { bank: string; months: number; rate: number }
export interface Park { amount: number; months: number; rows: ParkRow[]; cpi: number | null; cpi_date: string | null; saved: { fd: FdRate[]; fund: number | null }
  fd_tax_pct: number; tenors: number[]; missing_fd: boolean }
export interface LlmStatus { key: boolean; cap_usd: number; spent_usd: number; left_usd: number; on: boolean; brief_model: string; ask_model: string
  why_off: string | null; by_purpose?: { purpose: string; calls: number; usd: number }[] }
export interface NotifyStatus {
  state: { mode: 'telegram' | 'both' | 'push'; forced?: boolean; trial_from?: string; last_push?: string; last_fail?: string; switched?: string }
  devices: { id: number; device: string | null; created: string; last_ok: string | null; fails: number }[]; telegram: boolean; trial_days: number
}
export interface BriefData {
  day: string; built_at: string
  world?: { rows: { code: string; name: string; value: number; date: string; chg: number | null }[]; moves: { symbol: string; name: string; pct: number; date: string }[] } | null
  cse?: { date: string; aspi: number; chg: number | null; advancers: number | null; decliners: number | null; turnover: number | null; foreign_net: number | null } | null
  rates?: { stance: string; lean: string | null; bills: string; cpi: number | null; auction: string | null; next_decision: string | null } | null
  economy?: { text: string } | null
  mine?: { announcements: { symbol: string; title: string; category: string | null }[]; headlines: { symbols: string[]; title: string; outlet: string }[]
    alerts: { symbol: string | null; kind: string; text: string }[]; alerts_count: number } | null
  today?: { xd: { symbol: string; dps: number; xd: string; sessions: number }[]; paid: { symbol: string; dps: number }[]
    results: { symbol: string; label: string | null; expected: string }[]; rates: { kind: string; date: string; forecast: number | null }[] } | null
  yesterday?: { dealings: InsiderTrade[]; dealings_mine: InsiderTrade[]; crossings: { symbol: string; value: number; share_of_volume: number | null; mine: boolean }[]; crossing_day: string | null } | null
  opens?: { market: string; label: string; status: string; open_at: string | null; close_at: string | null }[] | null
}
export interface Brief { day: string; built_at: string; data: BriefData; ai_text: string | null; ai_note: string | null; short: string; days: string[] }
export interface AskAnswer { answer: string; tools_used: string[]; cost_usd: number; rounds: number }
export interface PortfolioQuant {
  curve: { available: boolean; reason?: string; start?: string; money_in?: number; money_out?: number; dividends?: number; skipped?: string[]
    entry_estimated?: string[]; fee_pct_per_side?: number; figures?: QFigs; relative?: QFigs; aspi_figures?: QFigs; tbill_return?: number | null
    charts?: { portfolio: QPoint[]; aspi: QPoint[]; tbill?: QPoint[]; drawdown: QPoint[]; pnl: QPoint[]; value: QPoint[]; monthly: QuantReport['charts']['monthly'] } }
  risk: { available: boolean; reason?: string; total_value?: number; sessions?: number; from?: string; to?: string; volatility?: number; beta?: number | null
    diversification_ratio?: number | null; var95_lkr?: number; cvar95_lkr?: number; var95_pct?: number; cvar95_pct?: number; any_thin?: boolean
    rows?: { symbol: string; label: string; value: number; weight: number; volatility: number; risk_share: number; thin: boolean; share_no_trade: number | null }[]
    correlation?: { labels: string[]; matrix: number[][] }
    stress?: { horizon: string; sessions: number; from: string; to: string; aspi: number; portfolio_pct: number; portfolio_lkr: number; beta_pct: number; beta_lkr: number; estimated: string[] }[] }
  rate: QuantReport['meta']['rate']; sessions_per_year: number; gs_quant: string
}
export interface ListBasket {
  id: number; name: string; available: boolean; reason?: string; symbols?: string[]; missing?: string[]; too_new?: string[]; start?: string; end?: string
  limited_by?: string | null; rebalance_day_range?: [number, number]; figures?: QFigs; hold_figures?: QFigs; aspi_figures?: QFigs; relative?: QFigs
  charts?: { basket: QPoint[]; hold: QPoint[]; aspi: QPoint[] }
}
export interface LabParam { key: string; label: string; default: number; min: number; max: number; step: number }
export interface LabRuleDef { type: string; label: string; help: string; params: LabParam[] }
export type LabLeaf = { type: string } & Record<string, number | string>
export type LabRule = LabLeaf | { op: 'all' | 'any'; rules: LabRule[] } | { op: 'not'; rule: LabRule }
export interface LabExit { hold_days?: number | null; stop_pct?: number | null; target_pct?: number | null; trail_pct?: number | null; rule?: LabRule | null }
export interface LabSpec { name?: string; symbols?: string[]; years: number | 'all'; capital: number; max_positions: number; basis: 'total' | 'price'; slippage_pct: number; entry: LabRule; exit: LabExit }
export interface LabCatalog {
  rules: LabRuleDef[]; presets: { id: string; name: string; blurb: string; spec: Partial<LabSpec> }[]
  defaults: { capital: number; years: number; basis: 'total' | 'price'; max_positions: number; slippage_pct: number; brokerage_pct: number }
  stocks: { symbol: string; label: string; name: string | null; sessions: number }[]; max_symbols: number
}
type LabFigs = Record<string, number | string | null | Record<string, string>> & { missing?: Record<string, string> }
export interface LabResult {
  spec: LabSpec & { name: string; symbols: string[] }
  meta: { universe: string[]; start: string; end: string; sessions: number; sessions_per_year: number; rate: QuantReport['meta']['rate']; hold_stocks: number; of_stocks: number
    brokerage_pct: number; slippage_pct: number; entry_text: string; exit_text: string; seconds: number; gs_quant: string }
  parity: { ok: boolean; max_rel_diff: number; sessions_compared: number; engine_trades: number; own_trades: number; fills_differing: number }
  charts: { strategy: QPoint[]; hold: QPoint[]; aspi: QPoint[]; cash: QPoint[]; drawdown: QPoint[]; invested: QPoint[] }
  figures: LabFigs; hold_figures: LabFigs; aspi_figures: LabFigs; relative: LabFigs
  stats: { trades: number; open_at_end: number; wins: number; win_rate: number | null; avg_win: number | null; avg_loss: number | null; profit_factor: number | null
    avg_sessions: number | null; best: number | null; worst: number | null; exposure: number | null; turnover_per_year: number | null
    brokerage: number; slippage: number; interest: number; min_cash: number; overdrawn_days: number }
  trades: { rows: { stock: string; in: string; out: string | null; sessions: number | null; qty: number; ret: number; pnl: number; costs: number; why: string }[]; total: number; shown: number }
  halves: { name: string; from: string; to: string; total_return: number; sharpe: number | null; hold_total_return: number | null; hold_sharpe: number | null; trades: number }[]
  luck: { runs: number; total: { median: number; p5: number; p95: number; beat: number | null }; sharpe?: { median: number; p5: number; p95: number; beat: number; runs: number }
    bins: { from: number; to: number; count: number }[] } | null
  dividends: { left_out?: Record<string, number> }
  summary: string[]
}
export interface LabRun { id: string; status: 'running' | 'done' | 'error'; progress: number; stage: string; cached: boolean; elapsed: number; error?: string; result?: LabResult }
export interface LabSaved { name: string; spec: LabSpec; saved_at: string }
type LabFigs2 = Record<string, number | string | null | Record<string, string>> & { missing?: Record<string, string> }
export interface EventCatalog {
  company_kinds: { id: string; label: string; count: number }[]; shock_sources: { id: string; label: string }[]; world_stocks: { id: string; label: string }[]
  stocks: { id: string; label: string }[]; before: number; after: number; min_n: number
}
export type EventSpec = { kind: 'company'; event: string; symbols: string[]; adjust: 'market' | 'none' }
  | { kind: 'shock'; source: string; direction: 'down' | 'up' | 'abs'; threshold_pct: number; response: string; adjust: 'market' | 'none' }
export interface EventStudy {
  available: boolean; reason?: string; notes?: string[]
  meta: { title: string; response: string; adjusted: boolean; n_events?: number; n_dates?: number; before?: number; after?: number; min_n?: number; start?: string; end?: string; reacts?: string }
  path?: { day: number; mean: number | null; se: number | null; n: number }[]
  horizons?: { sessions: number; mean: number | null; median: number | null; positive: number | null; t: number | null; n: number }[]
  pre?: { mean: number | null; t: number | null; n: number }
  table?: { stock: string; date: string; day0: number | null; car5: number | null; car20: number | null }[]
  summary?: string[]
}
export interface CorrOptions { indices: { id: string; label: string }[]; sectors: { id: string; label: string }[]; cse: { id: string; label: string }[]; world: { id: string; label: string }[]; max: number }
export interface CorrResult {
  ids: string[]; labels: string[]; thin: boolean[]; cse: boolean[]; matrix: (number | null)[][]; n: number[][]; significant: boolean[][]
  pairs: { a: string; b: string; r: number; n: number; t: number | null; significant: boolean }[]; missing: string[]; window: string; freq: string; start: string; end: string; notes: string[]
  rolling?: { a: string; b: string; window: number; points: QPoint[] }
}
export interface BasketResult {
  available: boolean; reason?: string; name: string; symbols?: string[]; missing?: string[]; too_new?: string[]; start?: string; end?: string; limited_by?: string | null
  weights?: { symbol: string; weight: number }[]; weights_note?: string | null; rebalance?: string; rebalance_day_range?: [number, number] | null
  figures?: LabFigs2; hold_figures?: LabFigs2; aspi_figures?: LabFigs2; relative?: LabFigs2; charts?: { basket: QPoint[]; hold: QPoint[]; aspi: QPoint[] }
}
export interface CoverageEntry { module: string; status: 'used' | 'recreated' | 'not_possible' | 'not_applicable' | 'plumbing'; what: string; where: string | null; stage: string | null; why: string | null }
export interface MarketRisk {
  available: boolean; reason?: string; as_of?: string; sessions_per_year?: number; summary?: string[]
  volatility?: { now: number; percentile: number; regime: 'calm' | 'normal' | 'stormy'; median: number; window: number; recent: number | null; points: QPoint[] }
  drawdown?: { now: number; max_1y: number | null; points: QPoint[] }
  year?: Record<string, number | null>
  correlation?: Record<string, { label: string; now: number; all: number; points: QPoint[] }>
}
export interface EqsField { id: string; label: string; kind: 'num' | 'text' | 'bool'; unit: string; group: string; help: string; ops: string[] }
export type EqsValue = number | string | boolean | (number | string)[]
export interface EqsFilter { field: string; op: string; value: EqsValue }
export interface EqsSpec { name?: string; filters: EqsFilter[]; sort: { field: string; dir: 'asc' | 'desc' }; limit: number }
export interface EqsCatalog { fields: EqsField[]; presets: { id: string; name: string; blurb: string; spec: Partial<EqsSpec> }[]; max_filters: number; max_rows: number }
export interface EqsResult {
  spec: EqsSpec; total: number; matched: number; shown: number; columns: string[]; notes: string[]
  rows: { symbol: string; name: string | null; sector: string | null; mine: boolean; held: boolean; values: Record<string, number | string | boolean | null> }[]
}
export interface EarnQuarter {
  period: string; label: string; fiscal: string; eps: number; source: 'tv' | 'pdf' | 'manual'; status: 'verified' | 'unverified'
  check: string | null; released_at: string | null; url: string | null; net_income: number | null; revenue: number | null; yoy: number | null
}
export interface EarnSignal {
  gradable: boolean; grade: string | null; grade_why?: string; valuation: string | null; valuation_why?: string; reaction: string | null
  reaction_why?: string; rank: number | null; label: string | null; notes: string[]; why?: string
}
export interface EarnCard {
  complete: boolean; reason?: string; periods?: string[]; eps?: number[]; ttm: number; fwd_ttm: number; ttm_prev: number | null
  qoq: number | null; yoy_q: number | null; yoy_ttm: number | null; year_ago: number | null; previous: number; pe: number | null; fwd_pe: number | null
}
export interface Earnings {
  currency?: string; symbol: string; name: string; sector: string | null; available: boolean; reason?: string
  fy_end_month?: number; fy_assumed?: boolean; price?: { price: number; as_of: string; source: string } | null
  latest?: EarnQuarter; quarters?: EarnQuarter[]; card?: EarnCard; card_quarters?: EarnQuarter[]
  peers?: { sector: string | null; sector_median: number | null; sector_n: number; market_median: number | null; market_pe: number | null; ref_pe: number | null; ref_label: string }
  grid?: { label: string; per: number; value: number; increase: number }[]
  /** what the value table is based on (4 Dec 2026): the forward or last 12 months' EPS, book value for a loss-maker, or
   *  nothing (grid_note says why) */
  grid_basis?: 'forward' | 'ttm' | 'book' | null; grid_note?: string | null
  book_grid?: { label: string; per: number; value: number; increase: number }[]
  pe_history?: { points: { period: string; label: string; ttm: number; price: number | null; pe: number | null; loss: boolean }[]
    median: number | null; now: number | null; basis: string }
  extras?: { revenue_yoy: number | null; margin: number | null; margin_year_ago: number | null; earnings_yield: number | null; tbill_pct: number | null
    nav?: { value: number; as_of: string; source: string | null } | null; pbv?: number | null
    peg: number | null; consistency: { up: number; of: number }; seasonality: { ratio: number; years: number; warning?: string; note?: string } | null
    dividend_12m: number | null; dividend_yield: number | null }
  reaction?: { base: number; base_date: string; now: number; change: number | null; sessions: number; volume_ratio: number | null } | null
  signal?: EarnSignal; quality?: string[]; summary?: string[]
  pending_statement?: { period: string; label: string; fiscal: string; url: string; released_at: string | null; why: string }
}
/** The few earnings figures tables show (All stocks, candidates, Results, EQS). */
export interface EarnCompact {
  currency?: string; period: string; label: string; eps: number; ttm: number | null; fwd_ttm: number | null; pe: number | null; fwd_pe: number | null
  yoy_q: number | null; qoq: number | null; yoy_ttm: number | null; grade: string | null; valuation: string | null; reaction: string | null
  signal: string | null; rank: number | null; released_at: string | null; status: string; change_since: number | null
}
/** RES: one statement (company + quarter) posted lately, with the card figures and the signal. */
export interface StatementRow {
  symbol: string; name: string | null; sector: string | null; period: string; label: string; released_at: string | null; url: string; read: string | null
  versions: number; mine: boolean; eps: number | null; ttm?: number | null; fwd_ttm?: number | null; pe?: number | null; fwd_pe?: number | null
  yoy_q?: number | null; qoq?: number | null; yoy_ttm?: number | null; grade: string | null; valuation?: string | null; rank?: number | null; status: string | null
  reaction?: string | null; change_since?: number | null; volume_ratio?: number | null; waiting?: boolean; note?: string
}
export interface ResultDue { symbol: string; period: string; label: string; fiscal: string; expected: string; deadline: string; basis: string; days: number; overdue: boolean; mine: boolean }
export interface StudyStats { n: number; mean?: number; median?: number; hit?: number; net_mean?: number; net_hit?: number; t?: number | null; first_half?: number; second_half?: number; dates?: number }
export type StudyRow = { group: string } & Record<string, StudyStats | string>
export interface EarningsStudy {
  made: string; events: number; companies: number; from: string; to: string; horizons: number[]; round_trip_cost: number; min_turnover: number
  all: Record<string, StudyStats>; by_grade: StudyRow[]; by_grade_liquid: StudyRow[]; by_valuation: StudyRow[]; strong_by_valuation: StudyRow[]
  strong_by_moved: StudyRow[]; top_signal: Record<string, StudyStats>; top_signal_liquid: Record<string, StudyStats>; verdict: string[]; caveats: string[]
  sample: { symbol: string; period: string; released: string; grade: string; valuation: string; gap: number | null; x20: number | null; liquid: boolean }[]
}
export interface QuantReport {
  meta: {
    symbol: string; label: string; kind: 'cse' | 'world' | 'index'; currency: string; window: string; basis: 'total' | 'price'
    bench: { id: string; label: string }; benchmarks: { id: string; label: string }[]; sessions_per_year: number
    rate: { rate_pct: number; as_of: string | null; source: string; stale: boolean }
    dividends: { count: number; from: string | null; applies: boolean; left_out?: number; approx?: number }
    thin: { share_no_trade: number | null; thin: boolean; limit?: number }; start: string | null; end: string | null; gs_quant: string
  }
  figures: Record<string, number | string | null | { month: string; return: number } | Record<string, string>> & { missing: Record<string, string> }
  relative: Record<string, number | null | Record<string, string>> & { missing: Record<string, string> }
  charts: {
    versus?: { available: boolean; reason?: string; start?: string; end?: string; days?: number; stock?: QPoint[]; bench?: QPoint[]; stock_end?: number | null; bench_end?: number | null }
    drawdown: QPoint[]; rolling_vol?: QPoint[]; rolling_beta?: QPoint[]; rolling_corr?: QPoint[]; zscore?: QPoint[]
    histogram: { bins: { from: number; to: number; count: number }[]; var95?: number; mean?: number; n?: number }
    monthly: { years: { year: number; months: Record<string, number>; year_return: number | null; partial: boolean }[]
      seasonal: { month: number; average: number | null; years: number; positive: number | null; t: number | null }[] }
    decomposition: { available: boolean; reason?: string; trend?: QPoint[]; adjusted?: QPoint[]; price?: QPoint[] }
    regression?: { available: boolean; reason?: string; frequency?: string; observations?: number; r_squared?: number; rows?: { factor: string; coefficient: number; t: number }[] }
  }
  summary: string[]
}
export interface AllStocksData { lists: WatchList[]; count: number; rows: AllStock[] }
export interface HealthSource { key: string; label: string; as_of: string | null; stale: boolean; kind: 'session' | 'days' | 'time'; note?: string | null; optional?: boolean }
export interface StepResult { ok: boolean; s?: number; error?: string; n?: number; failed?: Record<string, string>; failed_feeds?: string[] }
export interface Health {
  status: 'ok' | 'partial' | 'stale' | 'failed'; session: string; expected: string; running: boolean; stale: string[]; sources: HealthSource[]
  run: { run_date: string | null; ok: boolean; at: string | null; late: boolean; attempts: number; failed_steps: string[]; analysed?: number | null
    steps?: Record<string, StepResult>; errors?: Record<string, string> | null; late_note?: string | null; message?: string | null }
  spikes?: { count: number; items: { symbol: string; date: string; close: number; neighbours: number[] }[] }
}
export interface Overnight { notes: { series: string; text: string }[]; note: string }
export interface Regime { state: 'risk_on' | 'risk_off' | 'mixed' | 'unknown'; label?: string; text: string; facts: string[]; note?: string; breadth?: number | null; overnight?: Overnight | null }
export interface WorldSeries {
  code: string; name: string; unit: string; last: number; date: string; chg1d: number | null; chg1w: number | null; chg1m: number | null
  spark?: number[]; link: string | null; verdict: 'held' | 'one_half' | 'weak' | 'none' | null
}
export interface FeedState { checked: string; ok: boolean; items: number; last_ok: string | null; error: string | null }
export interface World {
  series: WorldSeries[]; overnight: Overnight | null; news: Headline[]
  study: { date: string | null; period: string | null; events: Record<string, Record<string, number | string | null>> | null }
  feeds: { feeds: Record<string, FeedState>; not_used: { name: string; note: string }[] }
  reader: { enabled: boolean; model: string; usage: { date: string; headlines: number; input_tokens: number; output_tokens: number; calls: number; errors: number; total_input_tokens?: number; total_output_tokens?: number } | null }
  news_tone: { n: number; read: number; tone: number | null; themes: Record<string, number> }
}
export interface CatalogEntry { name: string; tier: number; enabled: boolean; base_reliability: number; category: string; type: string; engine?: Engine }

// writes still on their way to the server (preferences are saved in the background): signing out asks first
let writesInFlight = 0
export const hasUnsyncedChanges = () => writesInFlight > 0

export interface AlertRule { id: number; symbol: string; kind: string; params: Record<string, number | string>; text: string; active: boolean; once: boolean; created_at: string; last_fired: string | null; fired_count: number }
export interface AlertKind { label: string; when: 'live' | 'eod'; fields: Record<string, string> }
export interface InboxEvent {
  id: number; symbol: string | null; kind: string; text: string; read: boolean; alert_id: number | null; at: string
  /** The inbox heading: positions | signals | price | results | news | other. */
  category?: string
  /** On your lists or held (or one of your own rules); false = a market-wide result for a company you don't follow. */
  mine?: boolean
  /** Structured details (results: label, eps, yoy_q, pe, grade, valuation, reaction, rank, needs_check, why, url...). */
  data?: Record<string, unknown> | null
  /** 'lk' = a Sri Lankan stock (or Sri Lankan rates / news), 'world' = a world (GLB) stock or IPO (4 Dec 2026) */
  market?: InboxMarket
  /** needs attention: a high-priority breakout, a stop / target hit, a position review, a verdict change, your price rule */
  high?: boolean
}
export type InboxScope = 'mine' | 'market' | 'breakouts' | 'all'
export type InboxMarket = 'lk' | 'world' | 'both'
export interface Inbox { unread: number; unread_mine?: number; unread_market?: number; unread_breakouts?: number; scope?: InboxScope; events: InboxEvent[]
  market?: InboxMarket; high?: boolean
  /** unread in this tab for each market (ignoring the market switch), for the switch's own numbers */
  markets?: Record<InboxMarket, number>
  unread_high?: number }
/** One breakout-watcher level (breakouts/levels.py) with how far the price is from it now. */
export interface WatchLevel {
  id: string; scenario: 'pattern' | 'smc' | 'level' | 'trendline'; kind: string; name: string; dir: 'up' | 'down'; price: number; tf: string
  target?: number | null; invalidation?: number | null; also?: string[]; distance_pct: number | null; distance_atr: number | null; broken: boolean | null
}
export interface BreakoutEventRow {
  id: number; symbol?: string; market?: string; stage: string; dir: 'up' | 'down'; scenario: string; kind: string; name: string; level: number; price: number
  rvol: number | null; volume_ok?: boolean; priority: 'high' | 'normal'; day: string; at: string; r1?: number | null; r5: number | null; r20?: number | null
  data?: Record<string, unknown> | null
}
export interface StockLevels {
  symbol: string; market: 'cse' | 'glb' | null; date: string | null; atr: number | null; avg_vol: number | null; source: string | null
  price: number | null; levels: WatchLevel[]; events: BreakoutEventRow[]
}
export interface BreakoutStudy {
  made: string; breaks: number; stocks: number; from: string; to: string; round_trip_cost: number; held_out_from: string; verdict: string[]; caveats: string[]
  groups: { scenario: string; kind: string; dir: string; vol: string; h5: StudyCell; h20: StudyCell }[]
  volume_effect: { scenario: string; kind: string; dir: string; with_volume: number; without: number; diff: number }[]
  /** the BoS definition the table uses, and all three side by side (fractal / tjr_close / tjr) */
  style?: string | null
  styles?: { style: string; name: string; kind: string; dir: string; per_stock_year: number; all: StudyCell; vol2: StudyCell; h5_vol2: StudyCell }[]
  style_verdict?: string[]
}
export interface StudyCell { n: number; mean?: number; net?: number; hit?: number; t?: number | null; early?: number | null; held_out?: number | null; n_held_out?: number }
export interface BreakoutLive { stages: { stage: string; n: number; n5: number; r5: number | null; hit5: number | null; r20: number | null }[]; total: number }
export interface NoteRow { id: number; symbol: string | null; position_id: number | null; body: string; tags: string[]; pinned: boolean; created_at: string; updated_at: string }

export const UNREACHABLE = "Couldn't reach the app. It may be restarting (that takes about a minute) or the Pi may be off the network. Try again shortly."

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const write = !!init?.method && init.method !== 'GET'
  if (write) writesInFlight++
  try {
    let r: Response
    try {
      r = await fetch(path, { ...init, headers: { 'Content-Type': 'application/json', ...(await authHeader()), ...(init?.headers ?? {}) } })
    } catch (e) {
      // the browser's bare "Failed to fetch": the app didn't answer at all (restarting, or the Pi unreachable)
      if (e instanceof TypeError) throw new Error(UNREACHABLE)
      throw e
    }
    if (!r.ok) {
      let msg = `${r.status} ${r.statusText}`
      try { const j = await r.json(); msg = j.detail ?? msg } catch { /* not json */ }
      throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg))
    }
    return r.json() as Promise<T>
  } finally {
    if (write) writesInFlight--
  }
}

/** Fired after a stock is added or removed, so anything holding the tracked-stock list can refresh it. */
export const WATCH_CHANGED = 'cse:watchlist-changed'
export const INBOX_CHANGED = 'cse:inbox-changed'
const inboxChanged = <T,>(p: Promise<T>) => p.then(r => { window.dispatchEvent(new Event(INBOX_CHANGED)); return r })
const changed = <T,>(p: Promise<T>) => p.then(r => { window.dispatchEvent(new Event(WATCH_CHANGED)); return r })

export const api = {
  /** Every stock tracked; or one list (its id), or 'portfolio' (stocks with an open position). */
  watchlist: (list?: number | 'portfolio') => req<WatchItem[]>(`/api/watchlist${list != null ? `?list=${list}` : ''}`),
  /** The tracked stocks' symbols and names only: quick (for pickers and the command line). */
  stockNames: () => req<{ symbol: string; name: string }[]>('/api/watchlist/names'),
  addStock: (query: string, listId?: number) => changed(req<{ symbol: string }>('/api/watchlist', { method: 'POST', body: JSON.stringify({ query, list_id: listId ?? null }) })),
  /** Off one list (it stops being tracked when that was its last list), or off every list. */
  removeStock: (s: string, listId?: number) => changed(req<{ removed: string; untracked: boolean }>(`/api/watchlist/${s}${listId != null ? `?list=${listId}` : ''}`, { method: 'DELETE' })),
  lists: () => req<ListsInfo>('/api/lists'),
  createList: (name: string) => req<{ id: number; name: string }>('/api/lists', { method: 'POST', body: JSON.stringify({ name }) }),
  renameList: (id: number, name: string) => req<{ id: number; name: string }>(`/api/lists/${id}`, { method: 'PUT', body: JSON.stringify({ name }) }),
  deleteList: (id: number) => changed(req<{ ok: boolean; untracked: string[] }>(`/api/lists/${id}`, { method: 'DELETE' })),
  allStocks: () => req<AllStocksData>('/api/stocks/all'),
  /** The Sectors tab: every S&P/CSE-style sector (chips), and one sector's stocks. */
  sectors: () => req<{ sectors: SectorSummary[]; count: number }>('/api/sectors'),
  sector: (code: string) => req<SectorViewData>(`/api/sectors/${encodeURIComponent(code)}`),
  assignSector: (symbol: string, code: string | null) => req<{ ok: boolean }>('/api/sectors/assign', { method: 'PUT', body: JSON.stringify({ symbol, code }) }),
  candles: (s: string, tf: string, raw = false) => req<Candles>(`/api/stocks/${s}/candles?tf=${tf}${raw ? '&raw=true' : ''}`),
  corporateActions: (s: string) => req<CorpAction[]>(`/api/stocks/${s}/corporate-actions`),
  saveCorporateAction: (s: string, a: Partial<CorpAction>, id?: number) => req(`/api/stocks/${s}/corporate-actions${id ? '/' + id : ''}`, { method: id ? 'PUT' : 'POST', body: JSON.stringify(a) }),
  deleteCorporateAction: (s: string, id: number) => req(`/api/stocks/${s}/corporate-actions/${id}`, { method: 'DELETE' }),
  importHistory: (s: string, csv: string, already_adjusted: boolean) => req<{ added: number; rows: number; first: string | null }>(`/api/stocks/${s}/import`, { method: 'POST', body: JSON.stringify({ csv, already_adjusted }) }),
  analysis: (s: string, tf: string = '1D') => req<Analysis>(`/api/stocks/${s}/analysis${isIntraday(tf) ? `?tf=${tf}` : ''}`),
  backfillIntraday: (s: string) => req<{ ok: boolean; bars: Record<string, number> }>(`/api/stocks/${s}/intraday/backfill`, { method: 'POST' }),
  setSector: (s: string, sector: string | null) => req(`/api/stocks/${s}/sector`, { method: 'PUT', body: JSON.stringify({ sector }) }),
  reanalyze: (s: string) => req(`/api/stocks/${s}/analyze`, { method: 'POST' }),
  fundamentals: (s: string) => req<Fundamentals>(`/api/stocks/${s}/fundamentals`),
  cashflow: (s: string) => req<CashFlowReading>(`/api/stocks/${s}/cashflow`),
  /** Intrinsic value; the overrides are a what-if for this view only (never saved). */
  intrinsic: (s: string, o: IntrinsicOverrides = {}) => {
    const q = Object.entries(o).filter(([, v]) => v != null && Number.isFinite(v)).map(([k, v]) => `${k}=${v}`).join('&')
    return req<Intrinsic>(`/api/stocks/${s}/intrinsic${q ? '?' + q : ''}`)
  },
  fiscal: (s: string) => req<Fiscal>(`/api/stocks/${s}/fiscal`),
  readCashflows: (s: string) => req<{ read: number; verified: number; more: boolean }>(`/api/stocks/${s}/cashflow/read`, { method: 'POST' }),
  routedStudy: () => req<{ result: RoutedStudy | null; running: boolean; error: string | null }>('/api/lab/routed'),
  valueStudy: () => req<{ result: ValueStudy | null; running: boolean; error: string | null }>('/api/lab/value'),
  /** The breakout watcher's levels for a stock (CSE or GLB) and its recent breakout events. */
  stockLevels: (s: string) => req<StockLevels>(`/api/stocks/${encodeURIComponent(s)}/levels`),
  breakouts: (days = 5) => req<{ events: BreakoutEventRow[] }>(`/api/breakouts?days=${days}`),
  breakoutStudy: () => req<{ result: (BreakoutStudy & { live: BreakoutLive }) | null; running: boolean; error: string | null; live: BreakoutLive }>('/api/lab/breakouts'),
  runBreakoutStudy: () => req<{ started: boolean }>('/api/lab/breakouts/run', { method: 'POST' }),
  runValueStudy: () => req<{ started: boolean }>('/api/lab/value/run', { method: 'POST' }),
  runRoutedStudy: () => req<{ started: boolean }>('/api/lab/routed/run', { method: 'POST' }),
  earningsStudy: () => req<{ result: EarningsStudy | null; running: boolean; progress: string | null; error: string | null }>('/api/lab/earnings-study'),
  runEarningsStudy: () => req<{ started: boolean; message?: string }>('/api/lab/earnings-study/run', { method: 'POST' }),
  results: (days = 14) => req<{ days: number; currency?: string; rows: StatementRow[]; due: ResultDue[] }>(`/api/results?days=${days}`),
  earnings: (s: string, pes: number[] = []) => req<Earnings>(`/api/stocks/${s}/earnings${pes.length ? '?' + pes.map(x => `pe=${x}`).join('&') : ''}`),
  setEarningsQuarter: (s: string, period_end: string, eps: number, note?: string) => req(`/api/stocks/${s}/earnings/quarter`, { method: 'PUT', body: JSON.stringify({ period_end, eps, note }) }),
  clearEarningsQuarter: (s: string, period_end: string) => req(`/api/stocks/${s}/earnings/quarter?period_end=${period_end}`, { method: 'DELETE' }),
  saveFundamental: (s: string, row: FundRow) => req(`/api/stocks/${s}/fundamentals`, { method: 'POST', body: JSON.stringify(row) }),
  deleteFundamental: (s: string, id: number) => req(`/api/stocks/${s}/fundamentals/${id}`, { method: 'DELETE' }),
  announcements: (s: string) => req<AnnouncementRow[]>(`/api/stocks/${s}/announcements`),
  catalysts: (s: string) => req<Catalysts>(`/api/stocks/${s}/catalysts`),
  /** The event layer for the chart (company events and market events routed to the stock). */
  stockEvents: (s: string, tf = '1D') => req<StockEvents>(`/api/stocks/${s}/events?tf=${tf}`),
  /** A correction to a law / policy event from the chart (admin): hide it, or set / remove a stock's or industry's link. */
  policyFix: (id: string, body: { status?: 'hidden' | 'confirmed' | 'auto'; target?: { symbol?: string; industry?: string; dir?: 'up' | 'down' | 'unknown'; removed?: boolean } }) =>
    req<{ ok: boolean }>(`/api/policy/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(body) }),
  worldEvents: (s: string, tf = '1D') => req<StockEvents>(`/api/global/${encodeURIComponent(s)}/events?tf=${tf}`),
  headlines: () => req<Headline[]>('/api/market/headlines'),
  confirmFundamental: (s: string, id: number) => req(`/api/stocks/${s}/fundamentals/${id}/confirm`, { method: 'POST' }),
  extractFundamentals: (s: string) => req<{ parsed: string[]; review: string[]; unreadable: string[] }>(`/api/stocks/${s}/fundamentals/extract`, { method: 'POST' }),
  portfolio: () => req<Portfolio>('/api/portfolio'),
  live: (s: string) => req<LiveOverlay>(`/api/stocks/${s}/live`),
  telegramTest: () => req<{ ok: boolean }>('/api/telegram/test', { method: 'POST' }),
  market: () => req<MarketData>('/api/market'),
  positions: () => req<PositionRow[]>('/api/positions'),
  screener: () => req<ScreenerData>('/api/screener'),
  runScreener: (full = false) => req<{ started: boolean; message?: string }>(`/api/screener/run${full ? '?full=true' : ''}`, { method: 'POST' }),
  journal: () => req<JournalData>('/api/journal'),
  regime: () => req<Regime>('/api/regime'),
  world: () => req<World>('/api/world'),
  health: () => req<Health>('/api/health'),
  addPosition: (p: Partial<PositionRow>) => req<{ ok: boolean; review?: string }>('/api/positions', { method: 'POST', body: JSON.stringify(p) }),
  deleteAllPositions: (scope: 'open' | 'closed' | 'all') => req<{ ok: boolean; deleted: number }>(`/api/positions?scope=${scope}`, { method: 'DELETE' }),
  closePosition: (id: number, exit_date: string, exit_price: number, review?: string, quantity?: number) => req<{ ok: boolean; sold: number; remaining: number }>(`/api/positions/${id}/close`, { method: 'POST', body: JSON.stringify({ exit_date, exit_price, review: review || null, quantity: quantity ?? null }) }),
  editPosition: (id: number, changes: Record<string, unknown>) => req<{ ok: boolean }>(`/api/positions/${id}`, { method: 'PUT', body: JSON.stringify(changes) }),
  costs: () => req<CostInfo>('/api/costs'),
  dismissCorp: (id: number) => req<{ ok: boolean; dismissed: number }>(`/api/positions/${id}/corp-ack`, { method: 'POST' }),
  eqsCatalog: () => req<EqsCatalog>('/api/eqs/catalog'),
  eqsRun: (spec: EqsSpec) => req<EqsResult>('/api/eqs/run', { method: 'POST', body: JSON.stringify(spec) }),
  globalList: () => req<GlobalList>('/api/global'),
  worldAdd: (query: string, group: string) => req<{ symbol: string; name: string }>('/api/global', { method: 'POST', body: JSON.stringify({ query, group }) }),
  worldEdit: (s: string, e: { group?: string; aliases?: string[]; name?: string }) => req(`/api/global/${encodeURIComponent(s)}`, { method: 'PUT', body: JSON.stringify(e) }),
  worldDelete: (s: string) => req(`/api/global/${encodeURIComponent(s)}`, { method: 'DELETE' }),
  worldRun: () => req<{ started: boolean }>('/api/global/run', { method: 'POST' }),
  worldAnalysis: (s: string, tf: string = '1D') => req<Analysis>(`/api/global/${encodeURIComponent(s)}/analysis?tf=${tf}`),
  secList: () => req<{ rows: SecInfo[]; aliases: Record<string, string>; yellow: Record<string, SecClass> }>('/api/sec'),
  sec: (code: string) => req<SecDetail>(`/api/sec/${encodeURIComponent(code)}`),
  secCandles: (code: string, tf: string = '1D') => req<Candles>(`/api/sec/${encodeURIComponent(code)}/candles?tf=${tf}`),
  secEvents: (code: string, tf = '1D') => req<StockEvents>(`/api/sec/${encodeURIComponent(code)}/events?tf=${tf}`),
  secNews: (code: string) => req<SecNews>(`/api/sec/${encodeURIComponent(code)}/news`),
  econ: () => req<EconData>('/api/econ'),
  econStudy: () => req<{ rows: EconStudyRow[]; note: string }>('/api/econ/study'),
  econRefresh: () => req<Record<string, unknown>>('/api/econ/refresh', { method: 'POST' }),
  eco: () => req<EcoPage>('/api/eco'),
  imfNext: (day: string | null, note?: string) => req<{ ok: boolean }>('/api/econ/imf/next', { method: 'POST', body: JSON.stringify({ day, note: note ?? null }) }),
  imfHide: (id: string) => req<{ ok: boolean }>(`/api/econ/imf/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  worldCandles: (s: string, tf: string = '1D') => req<Candles>(`/api/global/${encodeURIComponent(s)}/candles?tf=${tf}`),
  worldQuote: (s: string) => req<GlobalQuoteCard>(`/api/global/${encodeURIComponent(s)}/quote`),
  worldNews: (s: string) => req<GlobalNews>(`/api/global/${encodeURIComponent(s)}/news`),
  worldEarnings: (s: string, pes: number[] = []) => req<WorldEarnings>(`/api/global/${encodeURIComponent(s)}/earnings${pes.length ? '?' + pes.map(x => `pe=${x}`).join('&') : ''}`),
  worldFilings: (s: string) => req<WorldFilings>(`/api/global/${encodeURIComponent(s)}/filings`),
  worldCalendar: (days = 14) => req<{ rows: WorldCalRow[] }>(`/api/global/calendar?days=${days}`),
  ipos: () => req<IpoList>('/api/global/ipos'),
  worldMarkets: () => req<{ markets: WorldMarket[] }>('/api/global/markets'),
  worldMarketsMajor: () => req<{ now: string; markets: WorldSession[] }>('/api/global/markets?set=major'),
  rates: (years = 2) => req<Rates>(`/api/rates?years=${years}`),
  ratesRefresh: () => req<Record<string, unknown>>('/api/rates/refresh', { method: 'POST' }),
  ratingAdd: (r: { agency: string; rating: string; day: string; outlook?: string | null; action?: string | null; scale?: 'fc' | 'lc'; url?: string | null }) =>
    req<{ ok: boolean }>('/api/rates/ratings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(r) }),
  ratingHide: (id: number) => req<{ ok: boolean }>(`/api/rates/ratings/${id}`, { method: 'DELETE' }),
  ratesStudy: () => req<{ started: boolean }>('/api/rates/study', { method: 'POST' }),
  rateSensitivity: (symbol: string) => req<{ row: (RateSensRow & { market: RatesSensitivity['market']; since: string; rate: string }) | null }>(`/api/rates/sensitivity?symbol=${encodeURIComponent(symbol)}`),
  rateSensitivityRun: () => req<{ started: boolean }>('/api/rates/sensitivity/run', { method: 'POST' }),
  ipoWatchAdd: (name: string) => req('/api/global/ipos/watch', { method: 'POST', body: JSON.stringify({ name }) }),
  ipoWatchDelete: (id: number) => req(`/api/global/ipos/watch/${id}`, { method: 'DELETE' }),
  ipoRun: () => req<Record<string, unknown>>('/api/global/ipos/run', { method: 'POST' }),
  compare: (ids: string[]) => req<{ series: Record<string, { label: string; points: { time: string; value: number }[]; error?: string }> }>(`/api/compare?symbols=${encodeURIComponent(ids.join(','))}`),
  compareOptions: () => req<{ indices: { id: string; label: string }[]; instruments?: { id: string; label: string; name: string; cls: SecClass }[]; cse: { id: string; label: string; name: string }[]; world: { id: string; label: string; name: string }[] }>('/api/compare/options'),
  labCatalog: () => req<LabCatalog>('/api/lab/catalog'),
  labRun: (spec: LabSpec) => req<LabRun>('/api/lab/run', { method: 'POST', body: JSON.stringify(spec) }),
  labStatus: (id: string) => req<LabRun>(`/api/lab/run/${id}`),
  labSaved: () => req<LabSaved[]>('/api/lab/saved'),
  labSave: (name: string, spec: LabSpec) => req<LabSaved[]>('/api/lab/saved', { method: 'PUT', body: JSON.stringify({ name, spec }) }),
  labDelete: (name: string) => req<LabSaved[]>(`/api/lab/saved?name=${encodeURIComponent(name)}`, { method: 'DELETE' }),
  labEventCatalog: () => req<EventCatalog>('/api/lab/events/catalog'),
  labEvents: (spec: EventSpec) => req<EventStudy>('/api/lab/events', { method: 'POST', body: JSON.stringify(spec) }),
  labCorrOptions: () => req<CorrOptions>('/api/lab/corr/options'),
  labCorr: (body: { ids: string[]; window: string; freq: string; pair?: [number, number] }) => req<CorrResult>('/api/lab/corr', { method: 'POST', body: JSON.stringify(body) }),
  labBasket: (body: { symbols: string[]; weights: 'equal' | 'inverse_vol' | Record<string, number>; rebalance: string; window: string }) => req<BasketResult>('/api/lab/basket', { method: 'POST', body: JSON.stringify(body) }),
  labCoverage: () => req<{ version: string; marquee: string; entries: CoverageEntry[] }>('/api/lab/coverage'),
  marketRisk: () => req<MarketRisk>('/api/market/risk'),
  portfolioQuant: () => req<PortfolioQuant>('/api/portfolio/quant'),
  dividends: (days = 60) => req<Dividends>(`/api/dividends?days=${days}`),
  dividendHistory: (symbol: string) => req<{ symbol: string; cash: DividendRow[]; study: XdStudy; other: { kind: string; category: string; announced: string | null; xd: string | null; label: string | null }[] }>(`/api/dividends/${encodeURIComponent(symbol)}`),
  dividendsRefresh: () => req<{ started: boolean }>('/api/dividends/refresh', { method: 'POST' }),
  income: () => req<Income>('/api/income'),
  insiders: (days = 90) => req<Insiders>(`/api/insiders?days=${days}`),
  insiderCard: (symbol: string) => req<InsiderCardData>(`/api/insiders/${encodeURIComponent(symbol)}`),
  flows: () => req<Flows>('/api/flows'),
  peers: (symbol: string) => req<Peers>(`/api/peers/${encodeURIComponent(symbol)}`),
  drivers: () => req<{ drivers: Driver[] }>('/api/drivers'),
  pushKey: () => req<{ key: string; enabled: boolean }>('/api/push/key'),
  pushSubscribe: (b: { endpoint: string; keys: { p256dh: string; auth: string } }) => req<{ ok: boolean }>('/api/push/subscribe', { method: 'POST', body: JSON.stringify(b) }),
  pushUnsubscribe: (endpoint: string) => req<{ ok: boolean }>('/api/push/unsubscribe', { method: 'POST', body: JSON.stringify({ endpoint }) }),
  pushTest: () => req<{ devices: number; ok: number; fail: number; gone: number }>('/api/push/test', { method: 'POST' }),
  notifyStatus: () => req<NotifyStatus>('/api/notify'),
  notifyMode: (mode: 'telegram' | 'both' | 'push' | 'auto') => req<{ state: NotifyStatus['state'] }>('/api/notify/mode', { method: 'POST', body: JSON.stringify({ mode }) }),
  brief: (day?: string) => req<{ brief: Brief | null; llm: LlmStatus }>(`/api/brief${day ? `?day=${day}` : ''}`),
  briefRun: (send = false) => req<{ day: string; ai: boolean; note: string | null; sent: boolean }>(`/api/brief/run?send=${send}`, { method: 'POST' }),
  ask: (question: string, history: { role: 'user' | 'assistant'; content: string }[]) => req<AskAnswer>('/api/ask', { method: 'POST', body: JSON.stringify({ question, history }) }),
  llmStatus: () => req<LlmStatus>('/api/llm'),
  driversRefresh: () => req<{ started: boolean }>('/api/drivers/refresh', { method: 'POST' }),
  fxcom: () => req<{ fx: FxRow[]; commodities: FxRow[] }>('/api/fxcom'),
  park: (amount: number, months: number) => req<Park>(`/api/park?amount=${amount}&months=${months}`),
  parkRates: (b: { fd: FdRate[]; fund: number | null }) => req<{ ok: boolean }>('/api/park/rates', { method: 'POST', body: JSON.stringify(b) }),
  incomeReceipt: (b: { symbol: string; xd: string; status: 'received' | 'not_received' | 'clear'; amount?: number | null }) => req<{ ok: boolean }>('/api/income/receipt', { method: 'POST', body: JSON.stringify(b) }),
  cashAdd: (b: { date: string; kind: 'deposit' | 'withdrawal'; amount: number; note?: string }) => req<{ ok: boolean }>('/api/cash', { method: 'POST', body: JSON.stringify(b) }),
  cashDelete: (id: number) => req<{ ok: boolean }>(`/api/cash/${id}`, { method: 'DELETE' }),
  portfolioBaskets: (window: string) => req<ListBasket[]>(`/api/portfolio/baskets?window=${window}`),
  quant: (s: string, world: boolean, window: string, basis: string, bench?: string) => {
    const sp = new URLSearchParams({ window }); if (!world) sp.set('basis', basis); if (bench) sp.set('bench', bench)
    return req<QuantReport>(`/api/${world ? 'global' : 'stocks'}/${encodeURIComponent(s)}/quant?${sp}`)
  },
  heatmap: () => req<Heatmap>('/api/heatmap'),
  feed: (f: { scope: string; kind: string; tone: string; q: string; days: number; symbol?: string }) => {
    const sp = new URLSearchParams({ scope: f.scope, kind: f.kind, tone: f.tone, q: f.q, days: String(f.days) }); if (f.symbol) sp.set('symbol', f.symbol)
    return req<Feed>(`/api/feed?${sp}`)
  },
  calendar: (scope: string, days = 90) => req<Calendar>(`/api/calendar?scope=${scope}&days=${days}`),
  stats: (s: string, price?: number | null) => req<KeyStats>(`/api/stocks/${s}/stats${price != null ? `?price=${price}` : ''}`),
  quoteCard: (s: string) => req<QuoteCard>(`/api/quote/${encodeURIComponent(s)}`),
  listed: () => req<{ symbol: string; name: string }[]>('/api/listed'),
  alerts: () => req<{ rules: AlertRule[]; kinds: Record<string, AlertKind> }>('/api/alerts'),
  addAlert: (a: { symbol: string; kind: string; params: Record<string, number | string>; once: boolean }) => req<AlertRule>('/api/alerts', { method: 'POST', body: JSON.stringify(a) }),
  editAlert: (id: number, a: { active?: boolean; once?: boolean; params?: Record<string, number | string> }) => req<AlertRule>(`/api/alerts/${id}`, { method: 'PUT', body: JSON.stringify(a) }),
  deleteAlert: (id: number) => req(`/api/alerts/${id}`, { method: 'DELETE' }),
  inbox: (limit = 60, scope: InboxScope = 'all', market: InboxMarket = 'both', high = false) =>
    req<Inbox>(`/api/alerts/inbox?limit=${limit}&scope=${scope}&market=${market}${high ? '&high=true' : ''}`),
  markRead: (ids?: number[], scope?: InboxScope, market?: InboxMarket, high = false) =>
    inboxChanged(req('/api/alerts/read', { method: 'POST', body: JSON.stringify({ ids: ids ?? null, scope: scope ?? null, market: market ?? null, high }) })),
  clearInbox: () => inboxChanged(req<{ removed: number }>('/api/alerts/clear', { method: 'POST' })),
  notes: (f: { symbol?: string; position_id?: number; tag?: string; q?: string; limit?: number } = {}) => {
    const sp = new URLSearchParams(); Object.entries(f).forEach(([k, v]) => { if (v != null && v !== '') sp.set(k, String(v)) })
    return req<NoteRow[]>(`/api/notes${sp.size ? `?${sp}` : ''}`)
  },
  addNote: (n: { body: string; symbol?: string | null; position_id?: number | null; tags?: string[]; pinned?: boolean }) => req<NoteRow>('/api/notes', { method: 'POST', body: JSON.stringify(n) }),
  editNote: (id: number, n: { body?: string; tags?: string[]; pinned?: boolean }) => req<NoteRow>(`/api/notes/${id}`, { method: 'PUT', body: JSON.stringify(n) }),
  deleteNote: (id: number) => req(`/api/notes/${id}`, { method: 'DELETE' }),
  deletePosition: (id: number) => req(`/api/positions/${id}`, { method: 'DELETE' }),
  catalog: () => req<{ patterns: Record<string, CatalogEntry>; default_display: string }>('/api/catalog'),
  getPref: <T,>(k: string) => req<T | null>(`/api/prefs/${encodeURIComponent(k)}`),
  putPref: (k: string, v: unknown) => req(`/api/prefs/${encodeURIComponent(k)}`, { method: 'PUT', body: JSON.stringify(v) }),
  runEod: () => req('/api/jobs/eod', { method: 'POST' }),
  status: () => req<{ market_open: boolean; telegram: boolean; admin: boolean; auth: boolean; live_updated: string | null; jobs: { job: string; date: string; ok: boolean; at: string; message: string | null }[]; settings: { capital: number; risk_pct: number; fees_pct: number; weights: Record<string, number> } }>('/api/status'),
  claimLocal: () => req<{ ok: boolean; moved: Record<string, number> }>('/api/me/claim-local', { method: 'POST' }),
  telegramOwner: () => req<{ ok: boolean }>('/api/me/telegram-owner', { method: 'POST' }),
}

export const fmt = (x: number | null | undefined, nd = 2) =>
  x == null || !Number.isFinite(x) ? '–' : x.toLocaleString('en-US', { minimumFractionDigits: nd, maximumFractionDigits: nd })
export const fmtBig = (x: number | null | undefined) => {
  if (x == null || !Number.isFinite(x)) return '–'
  const a = Math.abs(x)
  if (a >= 1e9) return (x / 1e9).toFixed(2) + 'B'
  if (a >= 1e6) return (x / 1e6).toFixed(2) + 'M'
  if (a >= 1e3) return (x / 1e3).toFixed(1) + 'K'
  return x.toFixed(0)
}
/** 'COMB.N0000' -> 'COMB'; a non-voting share keeps its class so it can't be mistaken for the voting one: 'COMB.X0000' -> 'COMB.X'. */
export const ticker = (s: string) => { const [root, cls] = s.split('.'); return cls?.startsWith('X') ? `${root}.X` : root }
