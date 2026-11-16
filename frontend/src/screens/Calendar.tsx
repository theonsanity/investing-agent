import { useState } from 'react'
import { api, ROLE_LABELS, type CalendarEvent } from '../api'
import { eur, pct, tone } from '../format'
import { State } from '../State'
import { useLoad } from '../useLoad'

const SESSION = { before_open: 'before the US open', during: 'during the US session', after_close: 'after the US close' }
const KIND = { earnings: '📊 Earnings', ex_dividend: '✂️ Ex-dividend', dividend_paid: '💶 Dividend paid' }

const dayLabel = (iso: string, today: string) => {
  const days = Math.round((Date.parse(iso) - Date.parse(today)) / 86_400_000)
  const date = new Date(iso).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
  const when = days === 0 ? 'today' : days === 1 ? 'tomorrow' : days === -1 ? 'yesterday'
    : days > 0 ? `in ${days} days` : `${-days} days ago`
  return { date, when, past: days < 0 }
}

const money = (amount: string | null | undefined, currency: string | null | undefined) =>
  amount == null ? null : `${Number(amount).toFixed(2)} ${currency ?? ''}`.trim()

function Detail({ e, past }: { e: CalendarEvent; past: boolean }) {
  if (e.kind !== 'earnings') {
    const amount = money(e.amount, e.currency)
    return <>{amount ? `${amount} per share` : 'amount not announced'}
      {e.kind === 'ex_dividend' && !past ? <span className="muted"> · hold it the day before to get it</span> : null}</>
  }
  const when = e.session ? `${SESSION[e.session]}${e.berlin_time ? ` (${e.berlin_time} Berlin)` : ''}` : 'time not announced'
  if (e.eps_reported != null) {
    return <>
      EPS {e.eps_reported} vs {e.eps_estimate ?? '–'} expected
      {e.surprise_pct != null ? <> · <span className={tone(e.surprise_pct)}>{Number(e.surprise_pct) >= 0 ? 'beat' : 'miss'} {pct(e.surprise_pct, true)}</span></> : null}
      {e.move_pct != null ? <> · stock <span className={tone(e.move_pct)}>{pct(e.move_pct, true)}</span> on the day</> : null}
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

function Stake({ e }: { e: CalendarEvent }) {
  if (!e.held) return <span className="muted">watchlist</span>
  return <>
    {pct(e.weight_pct)}{e.role ? <span className="muted"> · {ROLE_LABELS[e.role] ?? e.role}</span> : null}
    {e.kind === 'earnings' && e.eps_reported == null && e.swing_eur != null
      ? <div className="muted" title="Your position × the stock's typical report-day move">≈ ±{eur(e.swing_eur)} on the day</div> : null}
  </>
}

function Events({ rows, today }: { rows: CalendarEvent[]; today: string }) {
  return (
    <table>
      <thead>
        <tr><th>Date</th><th>Stock</th><th>Event</th><th>Details</th><th>Last 3 reports</th><th>Your stake</th></tr>
      </thead>
      <tbody>
        {rows.map((e) => {
          const day = dayLabel(e.date, today)
          return (
            <tr key={`${e.date}-${e.kind}-${e.key}`}>
              <td className="nowrap">{day.date} <span className="isin">{day.when}</span></td>
              <td><strong>{e.held ? e.key : e.name}</strong> {e.held && e.name !== e.key ? <span className="muted">{e.name}</span> : null}</td>
              <td className="nowrap">{KIND[e.kind]}</td>
              <td><Detail e={e} past={day.past} /></td>
              <td className="nowrap"><Track e={e} /></td>
              <td className="nowrap"><Stake e={e} /></td>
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
  return (
    <State of={calendar} what="the calendar">
      {(data) => {
        const rows = data.events.filter((e) => watchlist || e.held)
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
            <p className="note legend">
              <strong>Last 3 reports</strong>: ✓ beat, = in line, ✗ missed the analysts' EPS estimate, by how
              much (newest first; hover for the date and the stock's move that day). "Met 7 of last 8" counts how
              often the estimate was met or beaten: a track record, not a forecast.
              <br />📊 earnings report · ✂️ ex-dividend: you must hold the stock the day before this date to get the
              dividend · 💶 dividend paid. Past reports show the result: EPS reported against the analysts' estimate,
              and the stock's move on the day. Times come from Yahoo and can shift until the company confirms them.
            </p>
            <div className="section-head"><h2>Coming up</h2><span className="count">{upcoming.length} events</span></div>
            {upcoming.length ? <Events rows={upcoming} today={data.today} />
              : <p className="state">Nothing in the next {data.days} days. Dates are refreshed every evening.</p>}
            {recent.length ? <>
              <div className="section-head"><h2>Reported in the last two weeks</h2><span className="count">{recent.length} events</span></div>
              <Events rows={recent} today={data.today} />
            </> : null}
            <p className="note">{data.footer}</p>
          </section>
        )
      }}
    </State>
  )
}
