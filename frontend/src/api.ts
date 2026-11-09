import { authHeader } from './auth'

// Typed access to the FastAPI backend (proxied under /api in development).

export type Status = 'OK' | 'WARN' | 'BREACH'
export type Bucket = 'Prime' | 'DeepValue' | 'GrowthCompounder' | 'CoreHold' | 'Speculative' | 'ETF'
export const BUCKETS: Bucket[] = ['Prime', 'DeepValue', 'GrowthCompounder', 'CoreHold', 'Speculative', 'ETF']
export const BUCKET_LABELS: Record<string, string> = {
  Prime: '👑 Prime', DeepValue: '🟢 Deep Value', GrowthCompounder: '🚀 Growth Compounder',
  CoreHold: '🔵 Core Hold', Speculative: '⚡ Speculative', ETF: 'ETF', Unclassified: 'Unclassified',
}
export const RATINGS = ['Strong Buy', 'Buy', 'Accumulate', 'Hold', 'Wait', 'Sell', 'Strong Sell', 'Avoid'] as const

export type Finding = {
  rule: string; name: string; status: Status; subject: string; message: string
  measured: string | null; threshold: string | null; unit: '%' | 'EUR' | 'count'; new: boolean | null
}
export type ReviewPosition = {
  ticker: string; name: string; isins: string[]; etf: boolean; value: string | null; weight: string | null
  cost: string | null; return_pct: string | null; bucket: Bucket | null; scalable_tag: Bucket | null
  theme: string | null; sub: string | null; country: string | null; status: Status
  bucket_source: 'SWS' | 'Yahoo' | null; sws_pulled_on: string | null; stale: boolean
}
export type Share = { name: string; pct: string }
export type Review = {
  as_of: string; priced_at: string | null; total: string; drawdown: string | null; brake_since: string | null
  counts: { BREACH: number; WARN: number }; findings: Finding[]; positions: ReviewPosition[]
  allocation: { bucket: string; label: string; value: string; pct: string; target_pct: string | null; drift: boolean }[]
  themes: Share[]; subthemes: Share[]; countries: Share[]
  mismatches: { ticker: string; computed: Bucket; tag: Bucket }[]
  stale_sws: string[]; lookthrough: Record<string, Record<string, string>>; footer: string
}
export type TradeCheck = {
  verdict: 'PASS' | 'WARN' | 'BLOCK'; side: 'buy' | 'sell'; ticker: string; size: string; fired: Finding[]
  position_value: string; weight: string; bucket: Bucket | null; bucket_label: string | null
  theme: string | null; theme_pct: string | null; max_pass: string | null
  sale: { proceeds: string; gain: string; tax_due: string; net_proceeds: string } | null
  priced_at: string | null; footer: string
}
export type Profile = {
  ticker: string; theme: string; sub: string; country: string; speculative: boolean; scalable_tag: Bucket | null
}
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
}
export type SeedResult = {
  matched: Record<string, string>
  needs_profile: { isin: string; name: string; ticker: string }[]
  unmatched: { isin: string; name: string }[]
}
export type Performance = { contributions: string; value: string; benchmark: { isin: string; value: string | null } }
export type UploadStatus = { last_upload: string | null; stale: boolean }
export type Settings = { sparerpauschbetrag: string; benchmark_isin: string }
export type ImportResult = {
  new: number; duplicates: number; ignored: number
  rejected: { line: number; reason: string }[]; unknown_types: Record<string, number>
}

export type Axes = { value: number; growth: number; past: number; health: number; dividends: number }
export type ScoreCheck = { axis: keyof Axes; label: string; passed: boolean | null; detail: string }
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
export type Report = Scored & { checks: ScoreCheck[] }
export type Rule = {
  rule: string; name: string; explanation: string; status: Status
  breaches: number; warnings: number; trade_only: boolean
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
  scores: () => request<Scored[]>('/scores'),
  analyze: (isin: string) => request<Report>(`/analyze/${encodeURIComponent(isin)}`),
  watch: (isin: string) => request<{ isin: string }>(`/watchlist/${encodeURIComponent(isin)}`, { method: 'PUT' }),
  unwatch: (isin: string) => request<{ isin: string }>(`/watchlist/${encodeURIComponent(isin)}`, { method: 'DELETE' }),
  screener: () => request<Screened[]>('/screener?limit=1000'),
  candidates: () => request<Screened[]>('/candidates'),
  review: () => request<Review>('/review'),
  check: (side: 'buy' | 'sell', ticker: string, size: string) =>
    request<TradeCheck>('/check', json('POST', side === 'buy' ? { side, ticker, amount: size } : { side, ticker, shares: size })),
  performance: () => request<Performance>('/performance'),
  status: () => request<UploadStatus>('/status'),
  inputs: () => request<Inputs>('/inputs'),
  seed: () => request<SeedResult>('/inputs/seed', { method: 'POST' }),
  setTicker: (isin: string, ticker: string) => request<unknown>(`/inputs/tickers/${at(isin)}`, json('PUT', { ticker })),
  clearTicker: (isin: string) => request<unknown>(`/inputs/tickers/${at(isin)}`, { method: 'DELETE' }),
  setProfile: (p: Profile) => request<unknown>(`/inputs/profiles/${at(p.ticker)}`, json('PUT', {
    theme: p.theme, sub: p.sub, country: p.country, speculative: p.speculative, scalable_tag: p.scalable_tag,
  })),
  setLookthrough: (ticker: string, weights: Record<string, string>) =>
    request<unknown>(`/inputs/lookthrough/${at(ticker)}`, json('PUT', { weights })),
  addSws: (pulledOn: string, rows: Record<string, unknown>[]) =>
    request<{ stored: number }>('/inputs/sws', json('POST', { pulled_on: pulledOn, rows })),
  uploadSws: (pulledOn: string, f: File) =>
    request<{ stored: number }>(`/inputs/sws/csv?pulled_on=${pulledOn}`, file(f)),
  setRating: (ticker: string, rating: string, note: string) =>
    request<unknown>(`/inputs/ratings/${at(ticker)}`, json('PUT', { rating, note })),
  settings: () => request<Settings>('/settings'),
  saveSettings: (s: Settings) => request<Settings>('/settings', json('PUT', s)),
  upload: (f: File) => request<ImportResult>('/imports/scalable', file(f)),
}
