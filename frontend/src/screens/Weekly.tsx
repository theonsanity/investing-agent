import { api, type Briefing } from '../api'
import { eur, pct, tone } from '../format'
import { State } from '../State'
import { useLoad } from '../useLoad'

const day = (iso: string) =>
  new Date(iso).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })

/** The week's headline, written from the figures. */
function headline(b: Briefing): string {
  if (b.change_pct == null) return 'Not enough prices for this week yet'
  const verb = Number(b.change_pct) >= 0 ? 'up' : 'down'
  if (b.benchmark_pct == null) return `Your portfolio is ${verb} ${pct(b.change_pct).replace(/^[−+]/, '')} this week`
  const gap = Number(b.change_pct) - Number(b.benchmark_pct)
  const versus = Math.abs(gap) < 0.1 ? 'level with' : gap > 0 ? 'ahead of' : 'behind'
  return `Your portfolio is ${verb} ${pct(b.change_pct).replace(/^[−+]/, '')} this week, ${versus} the MSCI World`
}

function Figures({ b }: { b: Briefing }) {
  return (
    <aside className="figures" aria-label="Figures">
      <dl>
        <div><dt>Portfolio value</dt><dd>{eur(b.value)}</dd></div>
        <div><dt>This week</dt><dd className={tone(b.change)}>{b.change == null ? '–' : `${Number(b.change) >= 0 ? '+' : '−'}${eur(String(Math.abs(Number(b.change))))}`}</dd></div>
        <div><dt>MSCI World</dt><dd className={tone(b.benchmark_pct)}>{pct(b.benchmark_pct, true)}</dd></div>
        <div><dt>From peak</dt><dd className={tone(b.drawdown)}>{pct(b.drawdown)}</dd></div>
      </dl>
    </aside>
  )
}

export default function Weekly() {
  const briefing = useLoad(api.briefing)
  return (
    <State of={briefing} what="the weekly briefing">
      {(b) => {
        const movers = b.movers
        return (
          <>
            <article className="lead">
              <div>
                <h2 className="headline">{headline(b)}</h2>
                <p className="deck">
                  {day(b.week.start)} to {day(b.week.end)}, for what you hold today.
                  {b.summary ? <> <span className="muted">Analyst, {day(b.summary.on)}:</span> {b.summary.text}</> : null}
                </p>
                {b.summary?.focus.length ? (
                  <ul className="note">{b.summary.focus.map((f) => <li key={f}>{f}</li>)}</ul>
                ) : null}
              </div>
              <Figures b={b} />
            </article>

            <section aria-labelledby="changed">
              <div className="section-head"><h2 id="changed">What changed</h2><span className="count">since the last briefing</span></div>
              {b.changes.length ? (
                <table>
                  <tbody>{b.changes.map((c, i) => <tr key={`${c.isin}-${i}`}><td>{c.name}</td><td>{c.what}</td></tr>)}</tbody>
                </table>
              ) : <p className="state">No reports, score or trend changes this week.</p>}
            </section>

            <section aria-labelledby="risks">
              <div className="section-head"><h2 id="risks">Risks</h2><span className="count">{b.risks.length || 'none'}</span></div>
              {b.risks.length ? <ul>{b.risks.map((r) => <li key={r}>{r}</li>)}</ul>
                : <p className="state">Nothing crossed your limits.</p>}
            </section>

            <section aria-labelledby="candidates">
              <div className="section-head"><h2 id="candidates">New candidates</h2><span className="count">score 22+, quality gate passed, uptrend, not held or watched</span></div>
              {b.candidates.length ? (
                <table>
                  <tbody>{b.candidates.map((c) => (
                    <tr key={c.isin}><td><a href={`#analyze/${c.isin}`}>{c.name ?? c.isin}</a></td><td className="muted">{c.sector ?? '–'}</td><td className="num">{c.total}/30</td></tr>
                  ))}</tbody>
                </table>
              ) : <p className="state">None this week. The <a href="#ideas">Ideas</a> screen lists everything scored.</p>}
            </section>

            <section aria-labelledby="ahead">
              <div className="section-head"><h2 id="ahead">Reports next week</h2><span className="count">holdings and watchlist</span></div>
              {b.ahead.length ? (
                <table>
                  <tbody>{b.ahead.map((a) => <tr key={`${a.isin}-${a.when}`}><td>{a.name}</td><td className="muted">{a.when}</td></tr>)}</tbody>
                </table>
              ) : <p className="state">No reports in the next five trading days.</p>}
            </section>

            <section aria-labelledby="movers">
              <div className="section-head"><h2 id="movers">Every holding this week</h2><span className="count">{movers.length} priced</span></div>
              <table>
                <thead><tr><th>Holding</th><th className="num">Week</th><th className="num">Value</th></tr></thead>
                <tbody>
                  {movers.map((m) => (
                    <tr key={m.isin}><td>{m.name}</td><td className={`num ${tone(m.change_pct) ?? ''}`}>{pct(m.change_pct, true)}</td><td className="num">{eur(m.value)}</td></tr>
                  ))}
                </tbody>
              </table>
            </section>

            {b.tax ? (
              <section aria-labelledby="tax">
                <div className="section-head"><h2 id="tax">Tax {b.tax.year}</h2></div>
                <p className="note">Sparerpauschbetrag left: {eur(b.tax.allowance_left, true)}. Tax due so far: {eur(b.tax.tax_due, true)}.</p>
              </section>
            ) : null}
          </>
        )
      }}
    </State>
  )
}
