import { authHeader } from './auth'

// Typed access to the FastAPI backend (proxied under /api in development).

export type Status = 'OK' | 'WARN' | 'BREACH'
export type Role = 'Compounder' | 'Growth' | 'Cyclical' | 'Value' | 'Steady' | 'Speculative' | 'ETF'
export const STOCK_ROLES: Role[] = ['Compounder', 'Growth', 'Cyclical', 'Value', 'Steady', 'Speculative']
export const ROLE_LABELS: Record<string, string> = {
  Compounder: '🏛 Compounder', Growth: '🚀 Growth', Cyclical: '🔄 Cyclical', Value: '🧱 Value',
  Steady: '🔵 Steady', Speculative: '⚡ Speculative', ETF: 'ETF', Unclassified: 'Unclassified',
}
export type Zone = 'buy_zone' | 'fair' | 'expensive' | 'unknown'
export const ZONE_LABELS: Record<Zone, string> = {
  buy_zone: '🟢 Buy zone', fair: '⚪ Fair', expensive: '🔴 Expensive', unknown: '– No data',
}
export type Signal = { zone: Zone; discount_pct: string | null; falling: boolean; source: 'SWS' | 'Yahoo' | null }
export const RATINGS = ['Strong Buy', 'Buy', 'Accumulate', 'Hold', 'Wait', 'Sell', 'Strong Sell', 'Avoid'] as const

export type SwsView = {
  symbol: string; pulled_on: string; stale: boolean; discount_pct: string | null
  snowflake: { value: number; future: number; past: number; health: number; dividends: number }
  total: number; growth_pct: string | null; pe: string | null; forward_pe: string | null
  dividend_yield_pct: string | null; ex_dividend: string | null; pay_date: string | null
}
// SWS's view of a company next to the analysts' (Yahoo), from the latest SWS export
export type SecondOpinion = { sws?: SwsView | null; analyst_discount_pct?: string | null; disagree?: boolean }
export type SwsExportResult = {
  matched: number; rules_numbers: number; funds_skipped: number; unmatched: string[]; missing: string[]
}

export type Finding = {
  rule: string; name: string; status: Status; subject: string; message: string
  measured: string | null; threshold: string | null; unit: '%' | 'EUR' | 'count'; options: string[]; new: boolean | null
}
export type ReviewPosition = {
  ticker: string; name: string; isins: string[]; etf: boolean; value: string | null; weight: string | null
  cost: string | null; return_pct: string | null
  role: Role | null; proposed_role: Role | null; overridden: boolean; signal: Signal | null
  theme: string | null; sub: string | null; country: string | null; status: Status
  sws_pulled_on: string | null; stale: boolean
} & SecondOpinion
export type Share = { name: string; pct: string }
export type Review = {
  as_of: string; priced_at: string | null; total: string; cash: string; cash_entered: CashEntered | null; moved_out: { transferred: string; withdrawn: string }; drawdown: string | null; brake_since: string | null
  counts: { BREACH: number; WARN: number }; findings: Finding[]; positions: ReviewPosition[]
  allocation: {
    role: string; label: string; value: string; pct: string
    min_pct: string | null; max_pct: string | null; drift: boolean
  }[]
  themes: Share[]; subthemes: Share[]; countries: Share[]
  stale_sws: string[]; lookthrough: Record<string, Record<string, string>>; footer: string
}
export type TradeCheck = {
  verdict: 'PASS' | 'WARN' | 'BLOCK'; side: 'buy' | 'sell'; ticker: string; size: string; fired: Finding[]
  position_value: string; weight: string; role: Role | null; role_label: string | null
  signal: Zone | null; falling: boolean
  theme: string | null; theme_pct: string | null; max_pass: string | null
  sale: { proceeds: string; gain: string; tax_due: string; net_proceeds: string } | null
  priced_at: string | null; footer: string
}
export type Profile = { ticker: string; theme: string; sub: string; country: string; speculative: boolean }
export type SwsValues = {
  ticker: string; pulled_on: string; discount_pct: string; growth_pct: string; weekly_vol_pct: string | null
  health_score: number | null; future_score: number | null; analyst_count: number | null
  profitable: boolean | null; stale: boolean
}
export type Inputs = {
  thresholds: Record<string, unknown>
  positions: { isin: string; name: string; ticker: string | null; etf: boolean; mapped: boolean }[]
  profiles: Profile[]; lookthrough: Record<string, Record<string, string>>
  sws: SwsValues[]; ratings: { ticker: string; rating: string; updated: string; note: string }[]
  sws_export: { companies: number; pulled_on: string | null; stale: boolean }
}
export type SeedResult = {
  matched: Record<string, string>
  needs_profile: { isin: string; name: string; ticker: string }[]
  unmatched: { isin: string; name: string }[]
}
export type Performance = { contributions: string; value: string; benchmark: { isin: string; value: string | null } }
export type UploadStatus = { last_upload: string | null; stale: boolean }
export type Settings = { sparerpauschbetrag: string; benchmark_isin: string }
export type CashEntered = { amount: string; on: string }
export type ImportResult = {
  new: number; duplicates: number; ignored: number
  rejected: { line: number; reason: string }[]; unknown_types: Record<string, number>
}

export type StockSignal = 'strong_buy' | 'buy' | 'hold' | 'sell' | 'strong_sell'
export const SIGNAL_LABELS: Record<StockSignal, string> = {
  strong_buy: 'Strong Buy', buy: 'Buy', hold: 'Hold', sell: 'Sell', strong_sell: 'Strong Sell',
}
export const SIGNAL_ORDER: Record<StockSignal, number> = { strong_buy: 4, buy: 3, hold: 2, sell: 1, strong_sell: 0 }
type SignalFields = {
  signal: StockSignal | null; signal_points: number; signal_reasons: string[]; discount_pct: string | null
  rank: number; rank_bonus: number; rank_source: 'SWS' | 'analysts' | null
}

export type Axes = { value: number; growth: number; past: number; health: number; dividends: number }
export type ScoreCheck = { axis: keyof Axes; label: string; passed: boolean | null; detail: string }
export type Scored = {
  isin: string; name: string; sector: string | null; held: boolean; axes: Axes
  total: number; known: number; gate: 'pass' | 'fail' | 'not_enough_data'
  trend: 'up' | 'down' | 'sideways' | null; flags: string[]; proposed_role?: Role | null
} & SignalFields & SecondOpinion
export type Screened = {
  isin: string; name: string | null; country: string; sector: string | null; market_cap: string | null
  total: number; gate: Scored['gate']; trend: Scored['trend']; axes: Axes | null; scored_on: string
  held: boolean; watched: boolean
} & SignalFields
export type Report = Scored & { checks: ScoreCheck[] }
// One stock in this week's best 30 for 3️⃣ Watchlist in SWS
export type SwsPick = {
  isin: string; name: string; sector: string | null; market_cap: string | null
  total: number; gate: Scored['gate'] | null; trend: Scored['trend']
  rank: number; rank_bonus: number; rank_source: 'SWS' | 'analysts' | null
  scored_on: string | null; status: 'keep' | 'new' | 'drop'; reason: string | null
}
export type SwsWatchlist = {
  target: SwsPick[]; dropped: SwsPick[]; in_sws: string[]; imported_on: string | null
  scored_on: string | null; add: string[]; remove: { isin: string; name: string }[]; due: boolean
}
export type Rule = {
  rule: string; name: string; explanation: string; status: Status
  breaches: number; warnings: number; trade_only: boolean
}

export type OpportunityLevel = 'strong' | 'buy' | 'wait'
export type Opportunity = {
  isin: string; key: string; name: string; held: boolean; level: OpportunityLevel
  discount_pct: string; source: 'SWS' | 'Yahoo' | 'analysts' | null; trend: 'up' | 'down' | 'sideways' | null
  score: number | null; gate: string | null; weight_pct: string | null; role: Role | null; reasons: string[]
}
export type Opportunities = { buy_zone_discount: string; strong_discount: string; rows: Opportunity[] }
export type EarningsResult = 'beat' | 'in_line' | 'miss'
// How your portfolio (theme 'portfolio') and each theme moved on past events of the same kind.
export type ThemeStake = {
  theme: string; value: string; typical_pct: string | null; of: number; normal_pct: string | null
  swing_eur: string | null; move_pct: string | null
}
export type MarketKind = 'central_bank' | 'us_data' | 'bellwether' | 'shock'
export type CalendarEvent = {
  date: string; kind: 'earnings' | 'ex_dividend' | 'dividend_paid' | MarketKind
  key: string; name: string; held: boolean; role: Role | null; weight_pct: string | null; value: string | null
  // earnings
  session?: 'before_open' | 'during' | 'after_close' | null; berlin_time?: string | null
  eps_estimate?: string | null; eps_reported?: string | null; surprise_pct?: string | null
  move_pct?: string | null; since_pct?: string | null; since_eur?: string | null; day_eur?: string | null
  typical_move_pct?: string | null; typical_of?: number; swing_eur?: string | null
  result?: EarningsResult | null
  // the reports before this one: the last 3, newest first, and how often the estimate was met or beaten
  track?: {
    last: { date: string; result: EarningsResult; surprise_pct: string; move_pct: string | null }[]; beats: number; of: number
    // the stock's average report-day move when it met or beat the estimate, and when it missed
    if_beat: { move_pct: string; of: number } | null; if_miss: { move_pct: string; of: number } | null
  }
  // dividends
  amount?: string | null; currency?: string | null; shares?: string | null; total?: string | null
  // market events, and bellwether reports of stocks you hold
  about?: string; themes?: ThemeStake[]
  // the portfolio's move on the last days like this one, newest first
  last?: { date: string; move_pct: string; eur: string }[]
  // central banks and US data: what was known before, and the result after
  reading?: { before: Reading | null; after: Reading | null } | null
  // a theme shock: a theme that moved far more than on a normal day
  theme?: string; normal_pct?: string; reason?: string | null; same_day?: string[]
  movers?: { key: string; name: string; move_pct: string }[]
  headlines?: { key: string; title: string; publisher: string; published: string }[]
}
export type Reading =
  | { rate: string; low?: string; label: string }
  | { period: string; items: { label: string; unit: string; value: string; previous: string | null }[] }
export type Calendar = { today: string; days: number; events: CalendarEvent[]; footer: string; portfolio_eur: string }

export type Heat = 'heating up' | 'building' | 'steady' | 'cooling' | 'collecting'
export type StorylineStatus = 'active' | 'proposed' | 'stopped'
export type Direction = 'up' | 'down'
export interface Storyline {
  id: string; name: string; about: string; query: string
  status: StorylineStatus; origin: 'seed' | 'claude' | 'you'; created: string
  heat: Heat | null; recent: string | null; normal: string | null; summary: string | null
  series: { day: string; count: number }[]
  headlines: { title: string; publisher: string; published: string }[]
  sides: { target: string; direction: Direction; value: string; move_pct: string | null }[]
  up_eur: string; down_eur: string
}
export interface Storylines { today: string; rows: Storyline[]; targets: string[] }
export interface StorylineChange {
  name?: string; about?: string; query?: string; impacts?: Record<string, Direction>; status?: StorylineStatus
}

export class ApiError extends Error {}
export class SignedOut extends ApiError {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const auth = await authHeader()
  if (auth == null) throw new SignedOut('You are signed out.')
  let response: Response
  try {
    response = await fetch(`/api${path}`, { ...init, headers: { ...init?.headers, ...auth } })
  } catch {
    throw new ApiError('The backend is not reachable. Start it with: uv run python -m investing_agent.dev')
  }
  if (response.status === 401) throw new SignedOut('Your session expired.')
  if (response.status === 503 || response.status === 504) {
    throw new ApiError('The database was asleep and is waking up. Reload in a few seconds.')
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const detail = body?.detail
    const text = typeof detail === 'string' ? detail
      : Array.isArray(detail) ? detail.map((d: { msg?: string }) => d.msg ?? '').join('; ') : null
    throw new ApiError(text || `Request failed (${response.status})`)
  }
  return response.json() as Promise<T>
}

const json = (method: string, body: unknown): RequestInit => ({
  method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
})
const file = (f: File): RequestInit => {
  const form = new FormData()
  form.append('file', f)
  return { method: 'POST', body: form }
}
const at = (ticker: string) => encodeURIComponent(ticker)

export const api = {
  rules: () => request<Rule[]>('/rules'),
  setRole: (ticker: string, role: Role | null) => request<unknown>(`/roles/${encodeURIComponent(ticker)}`, json('PUT', { role })),
  scores: () => request<Scored[]>('/scores'),
  analyze: (isin: string) => request<Report>(`/analyze/${encodeURIComponent(isin)}`),
  watch: (isin: string) => request<{ isin: string }>(`/watchlist/${encodeURIComponent(isin)}`, { method: 'PUT' }),
  unwatch: (isin: string) => request<{ isin: string }>(`/watchlist/${encodeURIComponent(isin)}`, { method: 'DELETE' }),
  screener: () => request<Screened[]>('/screener?limit=1000'),
  swsWatchlist: () => request<SwsWatchlist>('/sws/watchlist'),
  swsImported: () => request<SwsWatchlist>('/sws/watchlist/imported', { method: 'POST' }),
  swsDownload: async () => {
    const auth = await authHeader()
    if (auth == null) throw new SignedOut('You are signed out.')
    const response = await fetch('/api/sws/watchlist.csv', { headers: auth })
    if (!response.ok) throw new ApiError(`Download failed (${response.status})`)
    const name = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') ?? '')?.[1] ?? 'sws-watchlist.csv'
    const link = document.createElement('a')
    link.href = URL.createObjectURL(await response.blob())
    link.download = name
    link.click()
    URL.revokeObjectURL(link.href)
  },
  review: () => request<Review>('/review'),
  calendar: () => request<Calendar>('/calendar'),
  storylines: () => request<Storylines>('/storylines'),
  setStoryline: (id: string, change: StorylineChange) =>
    request<{ id: string }>(`/storylines/${encodeURIComponent(id)}`, json('PUT', change)),
  opportunities: () => request<Opportunities>('/opportunities'),
  check: (side: 'buy' | 'sell', ticker: string, size: string) =>
    request<TradeCheck>('/check', json('POST', side === 'buy' ? { side, ticker, amount: size } : { side, ticker, shares: size })),
  performance: () => request<Performance>('/performance'),
  status: () => request<UploadStatus>('/status'),
  inputs: () => request<Inputs>('/inputs'),
  setLookthrough: (ticker: string, weights: Record<string, string>) =>
    request<unknown>(`/inputs/lookthrough/${at(ticker)}`, json('PUT', { weights })),
  addSws: (pulledOn: string, rows: Record<string, unknown>[]) =>
    request<{ stored: number }>('/inputs/sws', json('POST', { pulled_on: pulledOn, rows })),
  uploadSwsExport: (files: File[]) => {
    const form = new FormData()
    files.forEach((f) => form.append('files', f))
    return request<SwsExportResult>('/inputs/sws/export', { method: 'POST', body: form })
  },
  uploadSws: (pulledOn: string, f: File) =>
    request<{ stored: number }>(`/inputs/sws/csv?pulled_on=${pulledOn}`, file(f)),
  setRating: (ticker: string, rating: string, note: string) =>
    request<unknown>(`/inputs/ratings/${at(ticker)}`, json('PUT', { rating, note })),
  cash: () => request<{ entered: CashEntered | null }>('/cash'),
  saveCash: (amount: string) => request<CashEntered>('/cash', json('PUT', { amount })),
  settings: () => request<Settings>('/settings'),
  saveSettings: (s: Settings) => request<Settings>('/settings', json('PUT', s)),
  upload: async (f: File) => {
    const result = await request<ImportResult>('/imports/scalable', file(f))
    window.dispatchEvent(new Event(UPLOADED))
    return result
  },
}

/** Fired on window after a broker export is uploaded, so the masthead's age refreshes. */
export const UPLOADED = 'scalable-uploaded'
