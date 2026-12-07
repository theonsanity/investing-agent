import { useState } from 'react'
import { api, ROLE_LABELS, type CalendarEvent, type ThemeStake } from '../api'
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
const THEMES_SHOWN = 4
const themeName = (t: string) => t === 'portfolio' ? 'Portfolio' : t.split('_').join(' ')

const dayLabel = (iso: string, today: string) => {
  const days = Math.round((Date.parse(iso) - Date.parse(today)) / 86_400_000)
  const date = new Date(iso).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
  const when = days === 0 ? 'today' : days === 1 ? 'tomorrow' : days === -1 ? 'yesterday'
    : days > 0 ? `in ${days} days` : `${-days} days ago`
  return { date, when, past: days < 0 }
}

const money = (amount: string | null | undefined, currency: string | null | undefined) =>
  amount == null ? null : `${Number(amount).toFixed(2)} ${currency ?? ''}`.trim()

/** How your portfolio and themes moved on past events of this kind (or on this one, when past). */
function Themes({ themes, past }: { themes: ThemeStake[]; past: boolean }) {
  const shown = themes.filter((t) => past ? t.move_pct != null : t.typical_pct != null)
  if (!shown.length) return <div className="muted">not enough price history on days like this yet</div>
  const head = shown[0].theme === 'portfolio' ? shown[0] : null
  const rest = head ? shown.slice(1) : shown
  const line = (t: ThemeStake) => past
    ? <><span className={tone(t.move_pct)}>{pct(t.move_pct, true)}</span> that day</>
    : <span title={`Average size of the move on the last ${t.of} of these days, up or down. A normal day: ±${pct(t.normal_pct)}.`}>
      ±{pct(t.typical_pct)} <span className="muted">(normal ±{pct(t.normal_pct)})</span> ≈ ±{eur(t.swing_eur)}
    </span>
  return <div className="themes">
    {head ? <div><strong>{themeName(head.theme)}</strong> {line(head)}</div> : null}
    {rest.slice(0, THEMES_SHOWN).map((t) => <div key={t.theme}>{themeName(t.theme)} {line(t)}</div>)}
  </div>
}

function Shock({ e }: { e: CalendarEvent }) {
  return <>
    {e.reason ? <div><span className="muted">Likely reason (Claude, from the headlines only):</span> {e.reason}</div> : null}
    {e.movers?.length ? <div className="muted">Moved by {e.movers.map((m) => `${m.key} ${pct(m.move_pct, true)}`).join(', ')}</div> : null}
    {e.headlines?.slice(0, 3).map((h) => <div key={h.title} className="muted">· {h.key}: {h.title} ({h.publisher})</div>)}
    {e.headlines && !e.headlines.length ? <div className="muted">no recent headlines for these stocks</div> : null}
    {e.same_day?.length ? <div>Same day: {e.same_day.join(', ')}</div> : null}
  </>
}

function Detail({ e, past }: { e: CalendarEvent; past: boolean }) {
  if (e.kind === 'shock') return <Shock e={e} />
  if (isMarket(e)) {
    const when = e.kind === 'bellwether'
      ? (e.session ? `${SESSION[e.session]}${e.berlin_time ? ` (${e.berlin_time} Berlin)` : ''}` : 'time not announced')
      : `${e.berlin_time} Berlin`
    return <>{when}{e.eps_estimate != null ? <> · EPS {e.eps_estimate} expected</> : null}
      <div className="muted">{e.about}</div></>
  }
  if (e.kind !== 'earnings') {
    const amount = money(e.amount, e.currency)
    return <>{amount ? `${amount} per share` : 'amount not announced'}
      {e.kind === 'ex_dividend' && !past ? <span className="muted"> · hold it the day before to get it</span> : null}</>
  }
  const when = e.session ? `${SESSION[e.session]}${e.berlin_time ? ` (${e.berlin_time} Berlin)` : ''}` : 'time not announced'
  if (past) {
    const result = e.result === 'beat' ? 'beat' : e.result === 'miss' ? 'missed' : e.result === 'in_line' ? 'met' : null
    return <>
      {e.eps_reported != null
        ? <>EPS {e.eps_reported} vs {e.eps_estimate ?? '–'} expected
          {result ? <> · <span className={tone(e.surprise_pct)}>{result} the estimate{e.result !== 'in_line' ? ` by ${pctText(e.surprise_pct)}` : ''}</span></> : null}</>
        : <span className="muted">result not in yet</span>}
      <div>
        Stock: {e.move_pct != null ? <><span className={tone(e.move_pct)}>{pct(e.move_pct, true)}</span> on the day</> : <span className="muted">no move yet</span>}
        {e.since_pct != null ? <> · <span className={tone(e.since_pct)}>{pct(e.since_pct, true)}</span> since the report</> : null}
      </div>
    </>
  }
  return <>
    {when}{e.eps_estimate != null ? <> · EPS {e.eps_estimate} expected</> : null}
    {e.typical_move_pct != null
      ? <span className="muted"> · typically moves ±{pct(e.typical_move_pct)} (last {e.typical_of})</span> : null}
  </>
}

const RESULT = { beat: { mark: '✓', cls: 'pos' }, in_line: { mark: '=', cls: '' }, miss: { mark: '✗', cls: 'neg' } }

function Track({ e }: { e: CalendarEvent }) {
  const t = e.track
  if (e.kind !== 'earnings' || !t) return null
  if (!t.last.length) return <span className="muted">no past estimates</span>
  return <>
    {t.last.map((r) => (
      <span key={r.date} className={`track ${RESULT[r.result].cls}`}
        title={`${new Date(r.date).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })}: EPS ${r.result.replace('_', ' ')} ${pct(r.surprise_pct, true)} vs the estimate${r.move_pct != null ? `, stock ${pct(r.move_pct, true)} on the day` : ''}`}>
        {RESULT[r.result].mark} {pct(r.surprise_pct, true)}
      </span>
    ))}
    <div className="muted" title="How often the reported EPS met or beat the analysts' estimate in the last reports. History, not a forecast.">
      met {t.beats} of last {t.of}
    </div>
  </>
}

function Stake({ e, past }: { e: CalendarEvent; past: boolean }) {
  if (e.kind === 'shock') return <>
    <span className={tone(e.move_pct)}>{Number(e.swing_eur) >= 0 ? '+' : '−'}{eur(String(Math.abs(Number(e.swing_eur))))}</span>
    <span className="muted"> on {eur(e.value)}</span>
  </>
  if (isMarket(e)) return e.themes ? <Themes themes={e.themes} past={past} /> : null
  if (!e.held) return <span className="muted">watchlist</span>
  return <>
    {pct(e.weight_pct)}{e.role ? <span className="muted"> · {ROLE_LABELS[e.role] ?? e.role}</span> : null}
    {e.kind === 'earnings' && e.since_eur != null
      ? <div className={tone(e.since_eur)} title="What the stock's move since the report did to your position">{Number(e.since_eur) >= 0 ? '+' : '−'}{eur(String(Math.abs(Number(e.since_eur))))} since</div> : null}
    {e.kind === 'earnings' && !past && e.swing_eur != null
      ? <div className="muted" title="Your position × the stock's typical report-day move">≈ ±{eur(e.swing_eur)} on the day</div> : null}
    {e.themes ? <><div className="muted">bellwether: your themes on its report days</div><Themes themes={e.themes} past={past} /></> : null}
  </>
}

function Events({ rows, today }: { rows: CalendarEvent[]; today: string }) {
  return (
    <table>
      <thead>
        <tr><th>Date</th><th>Stock or event</th><th>Event</th><th>Details</th><th>Last 3 reports</th><th>Your stake</th></tr>
      </thead>
      <tbody>
        {rows.map((e) => {
          const day = dayLabel(e.date, today)
          return (
            <tr key={`${e.date}-${e.kind}-${e.key}`}>
              <td className="nowrap">{day.date} <span className="isin">{day.when}</span></td>
              <td>{isMarket(e)
                ? e.kind === 'shock'
                  ? <><strong>{themeName(e.key)}</strong> <span className={tone(e.move_pct)}>{pct(e.move_pct, true)}</span>
                    <div className="muted">normal day ±{pct(e.normal_pct)}</div></>
                  : <><strong>{e.name}</strong>{e.kind === 'bellwether' ? <span className="muted"> {e.key}</span> : null}</>
                : <><strong>{e.held ? e.key : e.name}</strong> {e.held && e.name !== e.key ? <span className="muted">{e.name}</span> : null}</>}</td>
              <td className="nowrap">{KIND[e.kind]}</td>
              <td><Detail e={e} past={day.past} /></td>
              <td className="nowrap"><Track e={e} /></td>
              <td className="nowrap"><Stake e={e} past={day.past} /></td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

export default function Calendar() {
  const calendar = useLoad(api.calendar)
  const [watchlist, setWatchlist] = useState(true)
  const [marketEvents, setMarketEvents] = useState(true)
  return (
    <State of={calendar} what="the calendar">
      {(data) => {
        const rows = data.events.filter((e) => (watchlist || e.held) && (marketEvents || !isMarket(e)))
        const upcoming = rows.filter((e) => e.date >= data.today)
        const recent = rows.filter((e) => e.date < data.today).reverse()
        const next = rows.find((e) => e.held && e.kind === 'earnings' && e.date >= data.today)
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
              Earnings reports and dividends for your holdings and watchlist.
              {next ? <> Next report you hold: <strong>{next.key}</strong> on {dayLabel(next.date, data.today).date}.</> : null}
              {' '}Reports move a stock most: <strong>typically moves</strong> is the average size of its move on the
              last report days (up or down), and <strong>≈ ±€</strong> is what that would mean for your position. R11
              lets the second tranche of a new position follow only after a report.
            </p>
            <p className="note">
              <strong>Market events</strong>: 🏦 Fed and ECB rate decisions, 📈 US data (inflation, jobs, GDP) and
              🔔 reports of bellwether companies that move many other stocks. ⚡ A theme shock is a day when one of
              your themes moved far more than on a normal day (checked at 19:00 with live prices), with the stocks that
              moved it, their headlines and Claude's one-line reading of those headlines. For each one, <strong>your
              stake</strong> shows how much your portfolio and each of your themes moved on the last days like it,
              against a normal day, and what that is in euros. When the event day is clearly larger than normal, the
              event matters for that theme. History, not a forecast: it says nothing about the direction.
            </p>
            <p className="note legend">
              <strong>Last 3 reports</strong>: ✓ beat, = in line, ✗ missed the analysts' EPS estimate, by how
              much (newest first; hover for the date and the stock's move that day). "Met 7 of last 8" counts how
              often the estimate was met or beaten: a track record, not a forecast.
              <br />📊 earnings report · ✂️ ex-dividend: you must hold the stock the day before this date to get the
              dividend · 💶 dividend paid. Past reports show the result (EPS reported against the analysts'
              estimate), the stock's move on the day and since the report, and what that did to your position. Times come from Yahoo and can shift until the company confirms them.
            </p>
            <div className="section-head"><h2>Coming up</h2><span className="count">{upcoming.length} events</span></div>
            {upcoming.length ? <Events rows={upcoming} today={data.today} />
              : <p className="state">Nothing in the next {data.days} days. Dates are refreshed every evening.</p>}
            {recent.length ? <>
              <div className="section-head"><h2>What happened in the last two weeks</h2><span className="count">{recent.length} events</span></div>
              <Events rows={recent} today={data.today} />
            </> : null}
            <p className="note">{data.footer}</p>
          </section>
        )
      }}
    </State>
  )
}
