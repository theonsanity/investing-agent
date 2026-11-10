import { useEffect, useState } from 'react'
import { api, ROLE_LABELS, type Report, type Role, type Scored } from '../api'
import { State } from '../State'
import { useLoad } from '../useLoad'
import { AXIS_LABELS, pct } from '../format'
import { opinionText, SwsCell } from './SecondOpinion'
import { Snowflake } from './Snowflake'

const GATE: Record<Scored['gate'], string> = {
  pass: 'Passes the quality gate',
  fail: 'Fails the quality gate: kept out of buy suggestions',
  not_enough_data: 'Not enough data to judge',
}
export const TREND: Record<string, string> = { up: 'Uptrend', down: 'Downtrend', sideways: 'Sideways' }

export function ScoreCell({ row }: { row: Pick<Scored, 'total' | 'gate'> }) {
  return (
    <span className={row.gate === 'fail' ? 'neg' : row.gate === 'not_enough_data' ? 'muted' : undefined}>
      {row.gate === 'not_enough_data' ? '–' : `${row.total}/30`}
    </span>
  )
}

function ReportView({ isin, onWatchChange }: { isin: string; onWatchChange: () => void }) {
  const report = useLoad(() => api.analyze(isin))
  const [busy, setBusy] = useState(false)
  const toggle = async (r: Report, watch: boolean) => {
    setBusy(true)
    try { await (watch ? api.watch(r.isin) : api.unwatch(r.isin)); onWatchChange() }
    finally { setBusy(false) }
  }
  return (
    <State of={report} what={`the report for ${isin} (the first look at a company fetches its statements)`}>
      {(r) => (
        <>
          <article className="lead">
            <div>
              <h2 className="headline">{r.name}</h2>
              <p className="deck">
                {GATE[r.gate]}. {r.trend ? `${TREND[r.trend]} against its 50- and 200-day averages.` : 'Not enough price history for a trend.'}
                {r.flags.includes('strong_but_falling') ? ' Strong but falling: worth buying when the trend turns.' : ''}
              </p>
              <p style={{ marginTop: 16 }}>
                {r.held ? <span className="muted">You hold this stock.</span> : (
                  <button className="button" disabled={busy} onClick={() => toggle(r, true)}>Add to watchlist</button>
                )}
              </p>
            </div>
            <aside className="figures" aria-label="Score">
              <Snowflake axes={r.axes} failed={r.gate === 'fail'} />
              <dl>
                <div><dt>Score</dt><dd><ScoreCell row={r} /></dd></div>
                <div><dt>Checks with data</dt><dd>{r.known}/30</dd></div>
                <div><dt>Sector</dt><dd style={{ fontSize: 15 }}>{r.sector ?? '–'}</dd></div>
              </dl>
            </aside>
          </article>
          {(Object.keys(AXIS_LABELS) as (keyof typeof AXIS_LABELS)[]).map((axis) => (
            <section key={axis}>
              <div className="section-head">
                <h2>{AXIS_LABELS[axis]}</h2>
                <span className="count">{r.axes[axis]} of 6 checks passed</span>
              </div>
              <table>
                <tbody>
                  {r.checks.filter((c) => c.axis === axis).map((c) => (
                    <tr key={c.label}>
                      <td style={{ width: 84, whiteSpace: 'nowrap' }} className={c.passed === false ? 'neg' : c.passed ? 'pos' : 'muted'}>
                        {c.passed == null ? 'No data' : c.passed ? 'Pass' : 'Fail'}
                      </td>
                      <td>{c.label}</td>
                      <td className="num muted">{c.detail}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          ))}
          {!r.held ? (
            <p style={{ marginTop: 24 }}><button className="link-button" disabled={busy} onClick={() => toggle(r, false)}>Remove from watchlist</button></p>
          ) : null}
        </>
      )}
    </State>
  )
}

export default function Analyze() {
  const scores = useLoad(api.scores)
  const review = useLoad(api.review)
  const roleOf = (r: Scored): { role: Role | null; mine: boolean } => {
    const held = review.data?.positions.find((p) => p.isins.includes(r.isin))
    return held ? { role: held.role, mine: true } : { role: r.proposed_role ?? null, mine: false }
  }
  const fromHash = () => decodeURIComponent(window.location.hash.split('/')[1] ?? '')
  const [isin, setIsin] = useState(fromHash)
  const [input, setInput] = useState('')
  useEffect(() => {
    const onHash = () => setIsin(fromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])
  const open = (id: string) => { window.location.hash = `analyze/${encodeURIComponent(id.trim().toUpperCase())}` }

  return (
    <>
      <section style={{ marginTop: 0 }}>
        <div className="section-head"><h2>Analyze a stock</h2></div>
        <form className="form-row" onSubmit={(e) => { e.preventDefault(); if (input.trim()) open(input) }}>
          <label className="field">
            ISIN
            <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="e.g. US5949181045" style={{ width: 220 }} />
          </label>
          <button className="button">Analyze</button>
        </form>
      </section>
      {isin ? <section><ReportView key={isin} isin={isin} onWatchChange={scores.reload} /></section> : null}
      <section>
        <div className="section-head">
          <h2>Your stocks and watchlist by score</h2>
          <span className="count">quality gate: 12 of 30, and health 2 of 6</span>
        </div>
        <p className="note">
          Each category scores 0–6 from Yahoo company data, one point per check passed: <strong>value</strong> (P/E
          against its history and sector, price to cash flow, PEG, EV/EBITDA, the analysts' target),
          <strong>growth</strong> (forecast and 3-year growth of revenue and earnings, widening margins),
          <strong>past</strong> (rising earnings, returns on equity and capital, years in profit, margins, cash flow),
          <strong>health</strong> (debt against earnings, current ratio, interest cover, falling debt, dilution) and
          <strong>dividends</strong>.
          Score is the total out of 30; a stock below 12, or below 2 for health, fails the quality gate (shown red) and
          becomes ⚡ Speculative. Trend compares the price with its 50- and 200-day averages. "Buy when it turns" marks
          a strong stock whose trend is still down; "Data loading" a newly watched stock whose numbers are still being
          fetched (reload in a minute). Role is the one in force for your holdings; "if bought" is what the
          data would give a watchlist stock. Click a stock for every check behind its score.
        </p>
        <p className="note legend">
          <strong>Rank</strong> sorts the list: the score plus a valuation bonus, +2 when the price is 20% or more below
          fair value, +1 at 10%, −2 when it is above fair value (SWS's fair value, else the analysts' target, marked est.).
          <strong> SWS</strong> is Simply Wall St's snowflake total out of 30, from your latest SWS export (Inputs); ⚠ marks
          a gap of 6 points or more to the app's score, or SWS and the analysts 25 points apart on the price. Hover for details.
        </p>
        <State of={scores} what="scores">
          {(rows) => (
            <table>
              <thead>
                <tr>
                  <th>Stock</th><th>Sector</th><th>Role</th><th className="num">Rank</th><th className="num">Score</th>
                  <th className="num">Value</th><th className="num">Growth</th><th className="num">Past</th>
                  <th className="num">Health</th><th className="num">Dividends</th><th className="num">SWS</th>
                  <th className="num">Below fair value</th><th>Trend</th><th />
                </tr>
              </thead>
              <tbody>
                {[...rows].sort((a, b) => (b.rank ?? b.total) - (a.rank ?? a.total) || b.total - a.total).map((r) => (
                  <tr key={r.isin}>
                    <td><a href={`#analyze/${r.isin}`}>{r.name}</a>{r.held ? null : <span className="isin">watchlist</span>}</td>
                    <td className="muted">{r.sector ?? '–'}</td>
                    <td className="nowrap">{(() => {
                      const { role, mine } = roleOf(r)
                      return role ? <>{ROLE_LABELS[role]}{mine ? null : <span className="isin">if bought</span>}</> : <span className="muted">–</span>
                    })()}</td>
                    <td className="num" title={r.rank_bonus ? `Score ${r.total} ${r.rank_bonus > 0 ? '+' : '−'} ${Math.abs(r.rank_bonus)} for the discount to fair value (${r.rank_source})` : `Score ${r.total}, no valuation bonus`}>
                      <strong>{r.rank ?? '–'}</strong>{r.rank_bonus ? <span className={r.rank_bonus > 0 ? 'pos' : 'neg'}> {r.rank_bonus > 0 ? '+' : '−'}{Math.abs(r.rank_bonus)}</span> : null}
                    </td>
                    <td className="num"><ScoreCell row={r} /></td>
                    {(['value', 'growth', 'past', 'health', 'dividends'] as const).map((a) => (
                      <td key={a} className={`num ${a === 'health' && r.axes.health < 2 && r.gate !== 'not_enough_data' ? 'neg' : ''}`}>{r.axes[a]}</td>
                    ))}
                    <td className="num"><SwsCell row={r} appTotal={r.total} /></td>
                    <td className="num nowrap" title={opinionText(r)}>
                      {r.sws?.discount_pct != null ? <span className={Number(r.sws.discount_pct) < 0 ? 'neg' : undefined}>{pct(r.sws.discount_pct)}</span>
                        : r.analyst_discount_pct != null ? <span className="muted">{pct(r.analyst_discount_pct)} <span className="isin">est.</span></span> : <span className="muted">–</span>}
                      {r.disagree ? ' ⚠' : ''}
                    </td>
                    <td className={r.trend === 'down' ? 'neg' : r.trend === 'up' ? 'pos' : 'muted'}>{r.trend ? TREND[r.trend] : '–'}</td>
                    <td>{r.flags.includes('strong_but_falling') ? <span className="tag">Buy when it turns</span>
                      : r.flags.includes('loading') ? <span className="tag" title="Newly watched: its prices and company data are being fetched in the background. Reload in a minute or two.">Data loading</span> : null}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </State>
      </section>
    </>
  )
}
