import { api, type Costs, type Risk, type Status, type YearTax } from '../api'
import { daysAgo, etfShare, eur, pct, pctText, tone } from '../format'
import { State } from '../State'
import { useLoad } from '../useLoad'
import { PerformanceTable } from './Journal'

const YEAR = new Date().getFullYear()

/** Tonight's headline and deck, written from the data: the most serious issue leads. */
function writeLead(risk: Risk, status?: Status): { headline: string; deck: string } {
  const by = (kind: string) => risk.warnings.filter((w) => w.kind === kind)
  const sectors = by('sector_limit')
  const positions = by('position_limit')
  const rechecks = by('thesis_check').sort((a, b) => Number(a.value) - Number(b.value))
  const drawdown = by('drawdown_warning')[0]

  let headline = 'Nothing crossed your limits tonight'
  if (risk.defensive) {
    headline = `Portfolio ${pctText(risk.drawdown)} below its peak: new money goes to the world ETF`
  } else if (sectors.length) {
    const s = sectors[0]
    const share = Number(s.value) >= 45 && Number(s.value) < 55 ? 'half the portfolio' : `${pctText(s.value)} of the portfolio`
    headline = `${s.subject} is ${share}, above your ${pctText(s.limit)} limit`
  } else if (positions.length) {
    headline = `${positions[0].subject} is ${pctText(positions[0].value)} of the portfolio, above your ${pctText(positions[0].limit)} limit`
  } else if (drawdown) {
    headline = `Portfolio is ${pctText(drawdown.value)} below its peak`
  } else if (rechecks.length) {
    headline = `${rechecks.length} holdings are far below their peak`
  }

  const deck: string[] = []
  if (rechecks.length) {
    const worst = rechecks[0]
    deck.push(`${rechecks.length} holdings trade ${pctText(worst.limit)} or more below their peak since you bought them; ${worst.subject} is down ${pctText(worst.value)}.`)
  }
  if (risk.drawdown != null && !drawdown && !risk.defensive) {
    deck.push(`The portfolio itself is ${pctText(risk.drawdown)} below its best level, inside your warning line.`)
  }
  if (status?.stale && status.last_upload) {
    deck.push(`Your holdings are ${daysAgo(status.last_upload)} days old, so trades since then are missing.`)
  }
  return { headline, deck: deck.join(' ') }
}

const RECHECK_ROWS = 8

function Figures({ risk, tax, costs }: { risk: Risk; tax?: YearTax; costs?: Costs }) {
  const unpriced = risk.positions.filter((p) => p.value == null).length
  return (
    <aside className="figures" aria-label="Figures">
      <dl>
        <div>
          <dt>Portfolio value</dt>
          <dd>{eur(risk.total_value)}{unpriced ? <span className="sub">excl. {unpriced} unpriced</span> : null}</dd>
        </div>
        <div><dt>From peak</dt><dd className={tone(risk.drawdown)}>{pct(risk.drawdown)}</dd></div>
        <div><dt>Tax {YEAR} so far</dt><dd>{tax ? eur(tax.tax_due, true) : '–'}</dd></div>
        <div><dt>ETF share</dt><dd>{pct(String(etfShare(risk.positions)))}</dd></div>
        {costs?.year != null ? (
          <div>
            <dt>Running cost a year</dt>
            <dd className={costs.status === 'within target' ? undefined : 'neg'}>
              {eur(costs.year)}
              <span className="sub">{pctText(costs.pct)} of the portfolio; target {pctText(costs.target_pct)}, cap {pctText(costs.cap_pct)}</span>
            </dd>
          </div>
        ) : null}
      </dl>
    </aside>
  )
}

export default function Overview() {
  const risk = useLoad(api.risk)
  const performance = useLoad(api.performance)
  const status = useLoad(api.status)
  const tax = useLoad(() => api.tax(YEAR))
  const costs = useLoad(api.costs)

  return (
    <State of={risk} what="your portfolio">
      {(data) => {
        if (!data.positions.length) {
          return (
            <section>
              <h2>No holdings yet</h2>
              <p className="note">Upload your Scalable Capital transaction export to see your portfolio, tax and warnings.</p>
              <a className="button" href="#uploads">Upload an export</a>
            </section>
          )
        }
        const { headline, deck } = writeLead(data, status.data)
        const limits = data.warnings.filter((w) => ['position_limit', 'sector_limit', 'drawdown_warning', 'drawdown_limit'].includes(w.kind))
        const rechecks = data.warnings.filter((w) => w.kind === 'thesis_check').sort((a, b) => Number(a.value) - Number(b.value))
        const byName = new Map(data.positions.map((p) => [p.name, p]))
        const unpriced = data.positions.filter((p) => p.value == null)
        return (
          <>
            <article className="lead">
              <div>
                <h2 className="headline">{headline}</h2>
                {deck ? <p className="deck">{deck}</p> : null}
              </div>
              <Figures risk={data} tax={tax.data} costs={costs.data} />
            </article>

            <section aria-labelledby="limits">
              <div className="section-head">
                <h2 id="limits">Limits crossed</h2>
                <span className="count">{limits.length ? `${limits.length} warning${limits.length > 1 ? 's' : ''}` : 'none'}</span>
              </div>
              {limits.length ? (
                <table>
                  <thead><tr><th>What</th><th className="num">Now</th><th className="num">Your limit</th><th /></tr></thead>
                  <tbody>
                    {limits.map((w) => (
                      <tr key={w.kind + w.subject}>
                        <td>{w.subject} <span className="muted">· {w.kind.startsWith('drawdown') ? 'drawdown' : w.kind === 'sector_limit' ? 'sector' : 'single stock'}</span></td>
                        <td className="num neg">{pct(w.value)}</td>
                        <td className="num">{pct(w.limit)}</td>
                        <td className="num"><a href="#plan" className="link-button">See this month's plan</a></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : <p className="state">All positions and sectors are inside your limits.</p>}
            </section>

            {performance.data ? (
              <section aria-labelledby="against">
                <div className="section-head">
                  <h2 id="against">Against the ETF</h2>
                  <a href="#journal" className="link-button">Journal</a>
                </div>
                <PerformanceTable p={performance.data} />
              </section>
            ) : null}

            {unpriced.length ? (
              <section aria-labelledby="gaps">
                <div className="section-head">
                  <h2 id="gaps">Missing prices</h2>
                  <span className="count">{unpriced.length} holdings left out of the value</span>
                </div>
                <p className="note">No recent price was found for {unpriced.map((p) => p.name).join(', ')}. Their value is not counted above.</p>
              </section>
            ) : null}

            <section aria-labelledby="recheck">
              <div className="section-head">
                <h2 id="recheck">Re-check why you own these</h2>
                <span className="count">{rechecks.length} below their peak by more than {rechecks[0] ? pctText(rechecks[0].limit) : '20%'}</span>
              </div>
              <p className="note">Not a sell signal: a stock this far below its high since you bought it deserves a fresh look at your reason for holding it.</p>
              {rechecks.length ? (
                <table>
                  <thead><tr><th>Holding</th><th className="num">From peak</th><th className="num">Value</th><th className="num">Weight</th></tr></thead>
                  <tbody>
                    {rechecks.slice(0, RECHECK_ROWS).map((w) => {
                      const p = byName.get(w.subject)
                      return (
                        <tr key={w.subject}>
                          <td>{w.subject}</td>
                          <td className="num neg">{pct(w.value)}</td>
                          <td className="num">{eur(p?.value)}</td>
                          <td className="num">{pct(p?.weight)}</td>
                        </tr>
                      )
                    })}
                    {rechecks.length > RECHECK_ROWS ? (
                      <tr>
                        <td colSpan={4} className="num">
                          <a href="#holdings" className="link-button">All {rechecks.length} on Holdings, marked Re-check</a>
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              ) : <p className="state">No holding is that far below its peak.</p>}
            </section>

          </>
        )
      }}
    </State>
  )
}
