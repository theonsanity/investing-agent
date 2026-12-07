import { useState } from 'react'
import { api, ROLE_LABELS, type CalendarEvent, type Reading, type ThemeStake } from '../api'
import { eur, pct, pctText, tone } from '../format'
import { State } from '../State'
import { useLoad } from '../useLoad'

const SESSION = { before_open: 'before the US open', during: 'during the US session', after_close: 'after the US close' }
const KIND = {
  earnings: '📊 Earnings', ex_dividend: '✂️ Ex-dividend', dividend_paid: '💶 Dividend paid',
  central_bank: '🏦 Central bank', us_data: '📈 US data', bellwether: '🔔 Bellwether report',
  shock: '⚡ Theme shock',
}
const isMarket = (e: CalendarEvent) => e.kind === 'central_bank' || e.kind === 'us_data' || e.kind === 'bellwether' || e.kind === 'shock'
const isReport = (e: CalendarEvent) => e.kind === 'earnings' || e.kind === 'bellwether'
const THEMES_SHOWN = 3
const FEDWATCH = 'https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html'
const themeName = (t: string) => t === 'portfolio' ? 'Portfolio' : t.split('_').join(' ')
const shortDate = (iso: string) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
const monthYear = (iso: string) => new Date(iso).toLocaleDateString('en-GB', { month: 'short', year: 'numeric' })

/** "+€130" / "−€40" with a typographic minus, coloured by its sign. */
function Euros({ value, suffix }: { value: string | number | null | undefined; suffix?: string }) {
  if (value == null) return null
  const n = Number(value)
  return <span className={`nowrap ${tone(String(n)) ?? ''}`}>{n > 0 ? '+' : n < 0 ? '−' : ''}{eur(String(Math.abs(n)))}{suffix}</span>
}

const dayLabel = (iso: string, today: string) => {
  const days = Math.round((Date.parse(iso) - Date.parse(today)) / 86_400_000)
  const date = new Date(iso).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
  const when = days === 0 ? 'today' : days === 1 ? 'tomorrow' : days === -1 ? 'yesterday'
    : days > 0 ? `in ${days} days` : `${-days} days ago`
  return { date, when, past: days < 0 }
}

const money = (amount: string | null | undefined, currency: string | null | undefined) =>
  amount == null ? null : `${Number(amount).toFixed(2)} ${currency ?? ''}`.trim()

const portfolioOf = (e: CalendarEvent) => e.themes?.find((t) => t.theme === 'portfolio')

// --- How much an event matters for you ------------------------------------------------------

type Impact = 'high' | 'medium' | 'low'
const IMPACT_LABEL = { high: 'High impact', medium: 'Medium impact', low: 'Low impact' }

/** A report: the typical € move of your position against the whole portfolio. A market event:
 *  how much larger your portfolio's move is on days like it than on a normal day. */
function impactOf(e: CalendarEvent, portfolio: number): Impact | null {
  const levels: Impact[] = []
  if (e.kind === 'earnings' && e.held && e.swing_eur != null && portfolio) {
    const share = Number(e.swing_eur) / portfolio * 100
    levels.push(share >= 0.5 ? 'high' : share >= 0.2 ? 'medium' : 'low')
  }
  const p = e.themes ? portfolioOf(e) : undefined
  if (p?.typical_pct != null && p.normal_pct != null && Number(p.normal_pct) > 0) {
    const ratio = Number(p.typical_pct) / Number(p.normal_pct)
    levels.push(ratio >= 1.5 ? 'high' : ratio >= 1.15 ? 'medium' : 'low')
  }
  return levels.includes('high') ? 'high' : levels.includes('medium') ? 'medium' : levels[0] ?? null
}

function ImpactTag({ level }: { level: Impact | null }) {
  if (!level) return null
  return <div><span className={`tag impact-${level}`}>{IMPACT_LABEL[level]}</span></div>
}

/** What a past event did to you, in euros: your position on the report day, your portfolio
 *  on a market event day, a theme shock. Null when not known. */
function effectOf(e: CalendarEvent): number | null {
  if (e.kind === 'shock') return e.swing_eur != null ? Number(e.swing_eur) : null
  if (e.kind === 'earnings') return e.held && e.day_eur != null ? Number(e.day_eur) : null
  const p = portfolioOf(e)
  return p?.move_pct != null ? Number(p.value) * Number(p.move_pct) / 100 : null
}

// --- The event cell ----------------------------------------------------------------------------

function EventCell({ e }: { e: CalendarEvent }) {
  const time = isReport(e)
    ? (e.session ? `${e.berlin_time ? `${e.berlin_time} Berlin, ` : ''}${SESSION[e.session]}` : 'time not announced')
    : e.berlin_time ? `${e.berlin_time} Berlin` : null
  const name = e.kind === 'shock'
    ? <>{themeName(e.key)} <span className={tone(e.move_pct)}>{pct(e.move_pct, true)}</span></>
    : isMarket(e) ? e.name : e.held ? e.key : e.name
  return <>
    <strong>{name}</strong>
    {e.kind === 'bellwether' ? <span className="muted"> {e.key}</span> : null}
    {!isMarket(e) && e.held && e.name !== e.key ? <span className="muted"> {e.name}</span> : null}
    <div className="muted">{KIND[e.kind]}{time && e.kind !== 'ex_dividend' && e.kind !== 'dividend_paid' ? ` · ${time}` : ''}</div>
    {!isMarket(e) && e.held && e.weight_pct != null
      ? <div className="muted">{pct(e.weight_pct)} of your portfolio{e.role ? ` · ${ROLE_LABELS[e.role] ?? e.role}` : ''}</div> : null}
    {!isMarket(e) && !e.held ? <div className="muted">watchlist</div> : null}
  </>
}

// --- What is expected (coming up) ---------------------------------------------------------------

const RESULT = { beat: { mark: '✓', word: 'beat', cls: 'pos' }, in_line: { mark: '=', word: 'met', cls: '' }, miss: { mark: '✗', word: 'missed', cls: 'neg' } }

function LastReports({ e }: { e: CalendarEvent }) {
  const t = e.track
  if (!t) return null
  if (!t.last.length) return <div className="muted">No past reports with an estimate.</div>
  return <div className="lines">
    <div>{t.last.length === 1 ? 'The last report' : `Last ${t.last.length} reports`}:</div>
    {t.last.map((r) => (
      <div key={r.date} className="track-line">
        <span className={RESULT[r.result].cls}>{RESULT[r.result].mark} {shortDate(r.date)}: {RESULT[r.result].word}
          {r.result !== 'in_line' ? ` by ${pctText(r.surprise_pct)}` : ''}</span>
        {r.move_pct != null ? <> → stock <span className={tone(r.move_pct)}>{pct(r.move_pct, true)}</span></> : null}
      </div>
    ))}
    {t.of > t.last.length || t.of > 1
      ? <div className="muted">Met or beat the estimate {t.beats} of the last {t.of} times.</div> : null}
  </div>
}

/** The rate now, or the latest value of the data before the release. */
function before(r: Reading | null | undefined) {
  if (!r) return null
  if ('rate' in r) {
    const rate = r.low ? `${r.low}–${r.rate}%` : `${r.rate}%`
    return <div>{r.label} now: <strong>{rate}</strong>.</div>
  }
  return <div>Last reading ({monthYear(r.period)}):{' '}
    {r.items.map((i, n) => <span key={i.label}>{n ? ', ' : ''}{i.label.toLowerCase()} <strong>{num(i.value, i.unit)}</strong>
      {i.previous != null ? <span className="muted"> (before: {num(i.previous, i.unit)})</span> : null}</span>)}.
  </div>
}

const num = (value: string, unit: string) =>
  unit === 'k' ? `${Number(value) > 0 ? '+' : Number(value) < 0 ? '−' : ''}${Math.abs(Number(value)).toFixed(0)}k` : `${Number(value).toFixed(1)}${unit.startsWith('%') ? unit : ` ${unit}`}`

function LastDays({ e }: { e: CalendarEvent }) {
  if (!e.last?.length || e.kind === 'earnings') return null
  const what = e.kind === 'bellwether' ? `${e.key} reports` : e.key === 'fomc' ? 'Fed decisions' : e.key === 'ecb' ? 'ECB decisions' : 'releases'
  return <div className="lines">
    <div>Your portfolio on the last {e.last.length === 1 ? what.replace(/s$/, '') : `${e.last.length} ${what}`}:</div>
    {e.last.map((d) => <div key={d.date} className="track-line">{shortDate(d.date)}: <span className={tone(d.move_pct)}>{pct(d.move_pct, true)}</span> <span className="muted">(<Euros value={d.eur} />)</span></div>)}
  </div>
}

function Expected({ e }: { e: CalendarEvent }) {
  if (e.kind === 'ex_dividend' || e.kind === 'dividend_paid') {
    const amount = money(e.amount, e.currency)
    if (!amount) return <span className="muted">Amount not announced.</span>
    const day = new Date(Date.parse(e.date) - 86_400_000).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
    return <>
      <div><strong>{amount}</strong> per share{e.total != null && e.held
        ? <> → about <strong>{money(e.total, e.currency)}</strong> for your {Number(e.shares)} shares (before tax)</> : null}.</div>
      {e.kind === 'ex_dividend' ? <div className="muted">To get it, hold the stock at the close on {day}.</div> : null}
    </>
  }
  if (isReport(e)) return <>
    <div>{e.eps_estimate != null ? <>Analysts expect EPS of <strong>{e.eps_estimate}</strong>.</> : <span className="muted">No EPS estimate yet.</span>}</div>
    {e.about ? <div className="muted">Why it matters: {e.about}</div> : null}
    <LastReports e={e} />
    <LastDays e={e} />
  </>
  return <>
    {before(e.reading?.before) ?? <div className="muted">No current value from the source yet.</div>}
    <div className="muted">
      {e.key === 'fomc'
        ? <>What the market expects is not in the app (no free source): see <a href={FEDWATCH} target="_blank" rel="noreferrer">CME FedWatch</a>.</>
        : e.kind === 'central_bank' ? 'What the market expects is not in the app (no free source).'
          : 'The economists’ forecast is not in the app (no free source).'}
    </div>
    <div className="muted">Why it matters: {e.about}</div>
    <LastDays e={e} />
  </>
}

// --- What it can mean for you (coming up) -------------------------------------------------------

function Themes({ themes }: { themes: ThemeStake[] }) {
  const p = themes.find((t) => t.theme === 'portfolio')
  const rest = themes.filter((t) => t.theme !== 'portfolio' && t.typical_pct != null).slice(0, THEMES_SHOWN)
  if (p?.typical_pct == null && !rest.length) return <div className="muted">Not enough price history on days like this yet.</div>
  return <div className="lines">
    {p?.typical_pct != null
      ? <div title={`The average size of the move on the last ${p.of} days like this one, up or down.`}>
        Your portfolio usually moves <strong>±{pct(p.typical_pct)}</strong> on these days → <strong className="nowrap">±{eur(p.swing_eur)}</strong>
        {p.normal_pct != null ? <span className="muted"> (a normal day: ±{pct(p.normal_pct)})</span> : null}
      </div> : null}
    {rest.length ? <div>Most exposed: {rest.map((t, n) => <span key={t.theme}>{n ? ', ' : ''}{themeName(t.theme)} ±{pct(t.typical_pct)} <span className="nowrap">(±{eur(t.swing_eur)})</span></span>)}</div> : null}
  </div>
}

function ForYou({ e, portfolio }: { e: CalendarEvent; portfolio: number }) {
  const impact = impactOf(e, portfolio)
  if (e.kind === 'ex_dividend' || e.kind === 'dividend_paid') {
    if (!e.held) return <span className="muted">Not held.</span>
    return e.total != null
      ? <div>About <strong>{money(e.total, e.currency)}</strong> to you{e.kind === 'ex_dividend' ? ', paid later' : ''}.</div>
      : <span className="muted">Amount not announced.</span>
  }
  if (e.kind === 'earnings') {
    const t = e.track
    const value = e.value != null ? Number(e.value) : null
    const at = (move: string) => value != null ? <> → <Euros value={value * Number(move) / 100} /></> : null
    if (!e.held) return <>
      <div className="muted">Not held: no direct effect.</div>
      {e.typical_move_pct != null ? <div>The stock usually moves ±{pct(e.typical_move_pct)} on report day.</div> : null}
    </>
    return <>
      <ImpactTag level={impact} />
      <div>Your position: <strong>{eur(e.value)}</strong></div>
      {e.typical_move_pct != null
        ? <div title={`The average size of the stock's move on its last ${e.typical_of} report days, up or down`}>
          Usual report-day move: <strong>±{pct(e.typical_move_pct)} → ±{eur(e.swing_eur)}</strong></div> : null}
      {t?.if_beat ? <div>If it beats (as {t.beats} of {t.of} times): on average <span className={tone(t.if_beat.move_pct)}>{pct(t.if_beat.move_pct, true)}</span>{at(t.if_beat.move_pct)}</div> : null}
      {t?.if_miss ? <div>If it misses ({t.of - t.beats} of {t.of} times): on average <span className={tone(t.if_miss.move_pct)}>{pct(t.if_miss.move_pct, true)}</span>{at(t.if_miss.move_pct)}</div> : null}
      {t && t.of && !t.if_miss ? <div className="muted">It has not missed in the last {t.of} reports.</div> : null}
      {e.themes ? <><div className="muted">It is also a bellwether for your themes:</div><Themes themes={e.themes} /></> : null}
    </>
  }
  return <>
    <ImpactTag level={impact} />
    {e.themes ? <Themes themes={e.themes} /> : null}
  </>
}

// --- What happened (past) -----------------------------------------------------------------------

function decision(r: { before: Reading | null; after: Reading | null }) {
  const b = r.before, a = r.after
  if (!a || !('rate' in a)) return <span className="muted">The result is not in the data yet.</span>
  const range = a.low ? `${a.low}–${a.rate}%` : `${a.rate}%`
  const change = b && 'rate' in b ? Number(a.rate) - Number(b.rate) : 0
  if (!change) return <>Rates <strong>held</strong> at {range}.</>
  return <>Rates <strong className={change < 0 ? 'pos' : 'neg'}>{change < 0 ? 'cut' : 'raised'} by {Math.abs(change * 100).toFixed(0)} basis points</strong> to {range}.</>
}

function release(r: { before: Reading | null; after: Reading | null }) {
  const a = r.after
  if (!a || !('items' in a)) return <span className="muted">The result is not in the data yet.</span>
  return <>
    {a.items.map((i) => {
      const diff = i.previous == null ? 0 : Number(i.value) - Number(i.previous)
      return <div key={i.label}>{i.label} ({monthYear(a.period)}): <strong>{num(i.value, i.unit)}</strong>
        {i.previous != null ? <span className="muted"> · before: {num(i.previous, i.unit)}{diff ? ` (${diff > 0 ? 'higher' : 'lower'})` : ' (same)'}</span> : null}
      </div>
    })}
  </>
}

function Happened({ e }: { e: CalendarEvent }) {
  if (e.kind === 'shock') return <>
    {e.reason ? <div>{e.reason} <span className="muted">(Claude, from the headlines only)</span></div> : null}
    {e.movers?.length ? <div>Moved by {e.movers.map((m) => `${m.key} ${pct(m.move_pct, true)}`).join(', ')}.</div> : null}
    {e.headlines?.slice(0, 3).map((h) => <div key={h.title} className="muted">· {h.key}: {h.title} ({h.publisher})</div>)}
    {e.headlines && !e.headlines.length ? <div className="muted">No recent headlines for these stocks.</div> : null}
    {e.same_day?.length ? <div className="muted">Same day: {e.same_day.join(', ')}</div> : null}
  </>
  if (e.kind === 'ex_dividend' || e.kind === 'dividend_paid') {
    const amount = money(e.amount, e.currency)
    return <>{e.kind === 'ex_dividend' ? 'Went ex-dividend' : 'Paid'}{amount ? `: ${amount} per share` : ''}.</>
  }
  if (isReport(e)) {
    const r = e.result ? RESULT[e.result] : null
    return <>
      {e.eps_reported != null
        ? <div>EPS <strong>{e.eps_reported}</strong> against {e.eps_estimate ?? '–'} expected
          {r ? <>: <span className={r.cls}>{r.word} the estimate{e.result !== 'in_line' ? ` by ${pctText(e.surprise_pct)}` : ''}</span></> : null}.</div>
        : <div className="muted">The result is not in yet.</div>}
      <div>The stock: {e.move_pct != null ? <><span className={tone(e.move_pct)}>{pct(e.move_pct, true)}</span> on the day</> : <span className="muted">no move yet</span>}
        {e.since_pct != null ? <>, <span className={tone(e.since_pct)}>{pct(e.since_pct, true)}</span> since</> : null}.</div>
    </>
  }
  return <>
    {e.reading ? (e.kind === 'central_bank' ? decision(e.reading) : release(e.reading)) : <span className="muted">The result is not in the data yet.</span>}
    <div className="muted">{e.about}</div>
  </>
}

function DidToYou({ e }: { e: CalendarEvent }) {
  if (e.kind === 'shock') return <><Euros value={e.swing_eur} /> <span className="muted">on {eur(e.value)} in this theme</span></>
  if (e.kind === 'ex_dividend' || e.kind === 'dividend_paid') {
    if (!e.held) return <span className="muted">Not held.</span>
    return e.total != null ? <>About {money(e.total, e.currency)} {e.kind === 'ex_dividend' ? 'is yours, paid later' : 'paid to you'}.</> : null
  }
  if (e.kind === 'earnings') {
    if (!e.held) return <span className="muted">Not held.</span>
    return <>
      {e.day_eur != null ? <div><Euros value={e.day_eur} /> on the day</div> : null}
      {e.since_eur != null ? <div><Euros value={e.since_eur} /> since the report</div> : null}
      {e.day_eur == null && e.since_eur == null ? <span className="muted">No move yet.</span> : null}
      {e.themes ? <PastThemes themes={e.themes} /> : null}
    </>
  }
  return e.themes ? <PastThemes themes={e.themes} /> : null
}

function PastThemes({ themes }: { themes: ThemeStake[] }) {
  const p = themes.find((t) => t.theme === 'portfolio')
  const euros = (t: ThemeStake) => Number(t.value) * Number(t.move_pct) / 100
  const rest = themes.filter((t) => t.theme !== 'portfolio' && t.move_pct != null)
    .sort((a, b) => Math.abs(euros(b)) - Math.abs(euros(a))).slice(0, THEMES_SHOWN)
  if (p?.move_pct == null && !rest.length) return <span className="muted">No prices for that day yet.</span>
  const big = p?.move_pct != null && p.normal_pct != null && Math.abs(Number(p.move_pct)) >= 1.5 * Number(p.normal_pct)
  return <div className="lines">
    {p?.move_pct != null ? <div>Portfolio <span className={tone(p.move_pct)}>{pct(p.move_pct, true)}</span> → <strong><Euros value={euros(p)} /></strong>
      {p.normal_pct != null ? <span className="muted"> (a normal day: ±{pct(p.normal_pct)}{big ? '; a big day' : ''})</span> : null}</div> : null}
    {rest.length ? <div>Biggest: {rest.map((t, n) => <span key={t.theme}>{n ? ', ' : ''}{themeName(t.theme)} <span className={tone(t.move_pct)}>{pct(t.move_pct, true)}</span> (<Euros value={euros(t)} />)</span>)}</div> : null}
  </div>
}

// --- Tables -------------------------------------------------------------------------------------

function Upcoming({ rows, today, portfolio }: { rows: CalendarEvent[]; today: string; portfolio: number }) {
  return (
    <table className="calendar">
      <thead><tr><th>Date</th><th>Event</th><th>What is expected</th><th>What it can mean for you</th></tr></thead>
      <tbody>
        {rows.map((e) => {
          const day = dayLabel(e.date, today)
          return (
            <tr key={`${e.date}-${e.kind}-${e.key}`}>
              <td className="nowrap">{day.date} <div className="isin">{day.when}</div></td>
              <td><EventCell e={e} /></td>
              <td><Expected e={e} /></td>
              <td><ForYou e={e} portfolio={portfolio} /></td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function Past({ rows, today }: { rows: CalendarEvent[]; today: string }) {
  return (
    <table className="calendar">
      <thead><tr><th>Date</th><th>Event</th><th>What happened</th><th>What it did to you</th></tr></thead>
      <tbody>
        {rows.map((e) => {
          const day = dayLabel(e.date, today)
          return (
            <tr key={`${e.date}-${e.kind}-${e.key}`}>
              <td className="nowrap">{day.date} <div className="isin">{day.when}</div></td>
              <td><EventCell e={e} /></td>
              <td><Happened e={e} /></td>
              <td><DidToYou e={e} /></td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

const title = (e: CalendarEvent) =>
  e.kind === 'shock' ? `${themeName(e.key)} shock` : e.kind === 'earnings' ? `${e.held ? e.key : e.name} report`
    : e.kind === 'bellwether' ? `${e.name} report` : e.name

export default function Calendar() {
  const calendar = useLoad(api.calendar)
  const [watchlist, setWatchlist] = useState(true)
  const [marketEvents, setMarketEvents] = useState(true)
  return (
    <State of={calendar} what="the calendar">
      {(data) => {
        const portfolio = Number(data.portfolio_eur)
        const rows = data.events.filter((e) => (watchlist || e.held) && (marketEvents || !isMarket(e)))
        const upcoming = rows.filter((e) => e.date >= data.today)
        const recent = rows.filter((e) => e.date < data.today).reverse()
        const high = upcoming.filter((e) => impactOf(e, portfolio) === 'high')
        const effects = recent.map((e) => ({ e, eur: effectOf(e) }))
          .filter((x): x is { e: CalendarEvent; eur: number } => x.eur != null && x.eur !== 0)
          .sort((a, b) => Math.abs(b.eur) - Math.abs(a.eur)).slice(0, 3)
        return (
          <section style={{ marginTop: 0 }}>
            <div className="section-head">
              <h2>Calendar</h2>
              <span className="count">
                the next {data.days} days and the last two weeks ·{' '}
                <button className="link-button" onClick={() => setWatchlist(!watchlist)}>
                  {watchlist ? 'Holdings only' : 'Show the watchlist too'}
                </button>{' '}·{' '}
                <button className="link-button" onClick={() => setMarketEvents(!marketEvents)}>
                  {marketEvents ? 'Hide market events' : 'Show market events'}
                </button>
              </span>
            </div>
            <p className="note">
              Your earnings reports and dividends, with 🏦 Fed and ECB rate decisions, 📈 US data (inflation, jobs,
              GDP) and 🔔 reports of bellwether companies that move many other stocks.
              <strong> What is expected</strong> gives the analysts' estimate or the latest value, and how the last
              events like it went. <strong>What it can mean for you</strong> puts that in euros for your positions and
              themes. All of it is history, not a forecast.
            </p>

            <div className="section-head"><h2>Coming up</h2><span className="count">{upcoming.length} events</span></div>
            {high.length ? <p className="summary">
              <span className="tag impact-high">High impact</span>{' '}
              {high.map((e, n) => <span key={`${e.date}-${e.key}`}>{n ? ' · ' : ''}<strong>{title(e)}</strong> {dayLabel(e.date, data.today).date}</span>)}
            </p> : null}
            {upcoming.length ? <Upcoming rows={upcoming} today={data.today} portfolio={portfolio} />
              : <p className="state">Nothing in the next {data.days} days. Dates are refreshed every evening.</p>}

            {recent.length ? <>
              <div className="section-head"><h2>What happened in the last two weeks</h2><span className="count">{recent.length} events</span></div>
              {effects.length ? <p className="summary">
                Biggest effects on you:{' '}
                {effects.map(({ e, eur: euros }, n) => <span key={`${e.date}-${e.key}`}>{n ? ' · ' : ''}<strong>{title(e)}</strong> ({shortDate(e.date)}) <Euros value={euros} /></span>)}
              </p> : null}
              <Past rows={recent} today={data.today} />
            </> : null}

            <p className="note legend">
              <strong>Impact</strong>: for one of your reports, the stock's usual report-day move in euros against your
              whole portfolio (high from 0.5%, medium from 0.2%). For a market event, how much more your portfolio
              usually moves on days like it than on a normal day (high from 1.5×, medium from 1.15×).
              <br /><strong>If it beats / if it misses</strong>: the stock's average move on its last report days when it
              met or beat the analysts' EPS estimate, and when it missed. <strong>Most exposed</strong>: your themes with the
              most euros at stake on days like this.
              <br />✂️ Ex-dividend: hold the stock at the close the day before to get the dividend. Dividend amounts are
              before tax, for the shares you hold now. Times come from Yahoo and can change until the company confirms them.
              R11 lets the second tranche of a new position follow only after a report.
            </p>
            <p className="note">{data.footer}</p>
          </section>
        )
      }}
    </State>
  )
}
