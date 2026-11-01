const euro = new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 })
const euroCents = new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'EUR', minimumFractionDigits: 2 })

export const eur = (value: string | null | undefined, cents = false) =>
  value == null ? '–' : (cents ? euroCents : euro).format(Number(value))

/** "-12.9" → "−12.9%" with a typographic minus; signed adds "+" to gains. */
export const pct = (value: string | null | undefined, signed = false) => {
  if (value == null) return '–'
  const n = Number(value)
  const sign = n < 0 ? '−' : signed && n > 0 ? '+' : ''
  return `${sign}${Math.abs(n).toFixed(1)}%`
}

/** For prose: "35.0" → "35%", "76.4" → "76.4%", sign dropped ("down 76.4%"). */
export const pctText = (value: string | null | undefined) => {
  if (value == null) return '–'
  const n = Math.abs(Number(value))
  return `${Number.isInteger(Math.round(n * 10) / 10) ? n.toFixed(0) : n.toFixed(1)}%`
}

export const tone = (value: string | null | undefined) =>
  value == null ? undefined : Number(value) < 0 ? 'neg' : Number(value) > 0 ? 'pos' : undefined

export const longDate = (iso: string) =>
  new Date(iso).toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })

export const shortDateTime = (iso: string) =>
  new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

export const daysAgo = (iso: string) =>
  Math.round((Date.now() - new Date(iso).getTime()) / 86_400_000)

export const TRIGGERS: Record<string, string> = {
  before_earnings: 'Just before earnings',
  after_earnings: 'Just after earnings',
  bought_after_drop: 'After a −10% drop',
  sold_after_rise: 'After a +10% rise',
  other: 'Other reasons',
}

/** ETF share of the priced portfolio, from position values (same basis as the plan),
 *  optionally after adding `toEtf` to ETFs and `newCash` to the total. */
export const etfShare = (positions: { asset: string; value: string | null }[], toEtf = 0, newCash = toEtf) => {
  const priced = positions.filter((p) => p.value != null)
  const total = priced.reduce((sum, p) => sum + Number(p.value), 0) + newCash
  const etf = priced.filter((p) => p.asset !== 'stock').reduce((sum, p) => sum + Number(p.value), 0)
  return total ? ((etf + toEtf) / total) * 100 : 0
}

export const AXIS_LABELS = {
  value: 'Value', growth: 'Growth', past: 'Past performance', health: 'Health', dividends: 'Dividends',
} as const
