import { authHeader } from './auth'

// Typed access to the FastAPI backend (proxied under /api in development).

export type Warning = { kind: string; subject: string; value: string; limit: string }
export type Position = {
  isin: string; name: string; asset: 'stock' | 'equity_etf'; sector: string; quantity: string
  value: string | null; weight: string | null
}
export type Sale = {
  on: string; isin: string; name: string; quantity: string
  proceeds: string; gain: string; taxable_gain: string
}
export type Risk = {
  total_value: string; positions: Position[]; sectors: { sector: string; weight: string }[]
  drawdown: string | null; defensive: boolean; warnings: Warning[]
}
export type Status = { last_upload: string | null; stale: boolean }
export type YearTax = {
  year: string; taxable: string; allowance_used: string; tax_due: string
  stock_losses_carried: string; general_losses_carried: string
  stock_gains: string; capital_income: string
}
export type Habit = {
  side: 'buy' | 'sell'; trigger: string; trades: number; judged: number
  hit_rate: string | null; average_edge: string | null
}
export type AuditedTrade = {
  on: string; isin: string; name: string; side: 'buy' | 'sell'; trigger: string
  move_before: string | null; after_90_days: string | null
  benchmark_after_90_days: string | null; edge: string | null
}
export type Audit = { summary: Habit[]; trades: AuditedTrade[] }
export type Trim = { name: string; shares: string; proceeds: string; tax_due: string; net_proceeds: string }
export type Plan = {
  etf: string; stocks: string; etf_target: string; eligible_stocks: string[]
  trims: Trim[]; reasons: string[]
}
export type Settings = {
  sparerpauschbetrag: string; benchmark_isin: string; position_limit: string
  sector_limit: string; thesis_check: string; drawdown_warning: string
  drawdown_limit: string; alert_step: string; alert_reference: 'buy_price' | 'previous_close'
  trade_fee: string
}
export type Axes = { value: number; growth: number; past: number; health: number; dividends: number }
export type Check = { axis: keyof Axes; label: string; passed: boolean | null; detail: string }
export type Scored = {
  isin: string; name: string; sector: string | null; held: boolean; axes: Axes
  total: number; known: number; gate: 'pass' | 'fail' | 'not_enough_data'
  trend: 'up' | 'down' | 'sideways' | null; flags: string[]
}
export type Screened = {
  isin: string; name: string | null; country: string; sector: string | null; market_cap: string | null
  total: number; gate: Scored['gate']; trend: Scored['trend']; axes: Axes | null; scored_on: string
  held: boolean; watched: boolean
}
export type Report = Scored & { checks: Check[] }
export type JournalEntry = {
  id: number; on: string; isin: string; name: string; side: 'buy' | 'sell'
  amount: string | null; shares: string | null
  status: 'open' | 'followed' | 'ignored' | 'modified'; followed_on: string | null; note: string
}
export type OwnIdea = { on: string; isin: string; name: string; side: 'buy' | 'sell'; shares: string; price: string }
export type Journal = { since: string | null; recommendations: JournalEntry[]; own_ideas: OwnIdea[] }
export type Performance = {
  contributions: string
  real: { securities: string; cash: string; value: string }
  benchmark: { isin: string; value: string | null }
  paper: { since: string; value: string } | null
}
export type Briefing = {
  week: { start: string; end: string }
  value: string
  change: string | null
  change_pct: string | null
  benchmark_pct: string | null
  drawdown: string | null
  movers: { isin: string; name: string; value: string; change_pct: string }[]
  changes: { isin: string; name: string; what: string }[]
  risks: string[]
  ahead: { isin: string; name: string; when: string }[]
  tax: { year: number; allowance_left: string; tax_due: string } | null
  summary: { on: string; text: string; focus: string[] } | null
  candidates: Screened[]
}
export type BacktestHeld = {
  events: number; median_return: number; median_excess: number; beat_benchmark: number; worst_tenth: number
}
export type BacktestGroup = {
  events: number; months: Record<string, BacktestHeld>
  recovered_12m: number | null; recovered_24m: number | null; median_days_to_recover: number | null
  by_year: Record<string, number>
}
export type BacktestPortfolio = {
  years: number; cagr: number; cagr_after_tax: number; cagr_after_tax_range: [number, number]
  benchmark_cagr: number; benchmark_cagr_after_tax: number; tax_drag_pct_a_year: number
  turnover: number; trades_per_year: number; average_invested: number
  max_drawdown: number; benchmark_max_drawdown: number
}
export type Backtest = {
  run_on: string; indicative_only: true; period: [string, string]
  universe: { tickers: number; with_filings: number; with_prices: number; with_events: number }
  beliefs: Record<string, Record<string, BacktestGroup>>
  portfolios: Record<string, BacktestPortfolio>
}
export type Costs = {
  year: string | null; pct: string | null; target_pct: string; cap_pct: string
  status: 'within target' | 'above target' | 'above cap' | null
}
export type ReviewSide = { value: string; fees: string; tax: string; after: string }
export type Review = {
  start: string; end: string; paper: ReviewSide; benchmark: ReviewSide; running_cost: string
  gap: string; gap_pct: string; verdict: 'ahead' | 'level' | 'behind'
  recommend_switch_off: boolean; switch_off: boolean | null
}
export type Reviews = { next_due: string | null; picks_off: boolean; reviews: Review[] }
export type ImportResult = {
  new: number; duplicates: number; ignored: number
  rejected: { line: number; reason: string }[]; unknown_types: Record<string, number>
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
    throw new ApiError(typeof detail === 'string' ? detail : `Request failed (${response.status})`)
  }
  return response.json() as Promise<T>
}

export const api = {
  risk: () => request<Risk>('/risk'),
  status: () => request<Status>('/status'),
  tax: (year: number, since?: string, until?: string) => {
    const query = new URLSearchParams()
    if (since) query.set('since', since)
    if (until) query.set('until', until)
    const suffix = query.size ? `?${query}` : ''
    return request<YearTax>(`/tax/${year}${suffix}`)
  },
  sales: (year: number) => request<Sale[]>(`/tax/${year}/sales`),
  audit: () => request<Audit>('/audit'),
  scores: () => request<Scored[]>('/scores'),
  savePlan: (amount: number) => request<{ month: string; recommendations: number }>('/plans', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ amount: String(amount) }),
  }),
  journal: () => request<Journal>('/journal'),
  mark: (id: number, status: JournalEntry['status'], note: string) => request<unknown>(`/journal/${id}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status, note }),
  }),
  performance: () => request<Performance>('/performance'),
  costs: () => request<Costs>('/costs'),
  reviews: () => request<Reviews>('/reviews'),
  decideReview: (end: string, switchOff: boolean) => request<unknown>(`/reviews/${end}/decision`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ switch_off: switchOff }),
  }),
  briefing: () => request<Briefing>('/briefing'),
  screener: () => request<Screened[]>('/screener?limit=1000'),
  backtests: () => request<Backtest | null>('/backtests'),
  analyze: (isin: string) => request<Report>(`/analyze/${encodeURIComponent(isin)}`),
  watch: (isin: string) => request<{ isin: string }>(`/watchlist/${encodeURIComponent(isin)}`, { method: 'PUT' }),
  unwatch: (isin: string) => request<{ isin: string }>(`/watchlist/${encodeURIComponent(isin)}`, { method: 'DELETE' }),
  plan: (amount: number) => request<Plan>(`/plan?amount=${amount}`),
  settings: () => request<Settings>('/settings'),
  saveSettings: (settings: Settings) =>
    request<Settings>('/settings', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(settings),
    }),
  upload: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<ImportResult>('/imports/scalable', { method: 'POST', body: form })
  },
}
