import { api, type Backtest, type BacktestGroup, type BacktestPortfolio } from '../api'
import { State } from '../State'
import { useLoad } from '../useLoad'

const signed = (n: number | null | undefined, digits = 1) =>
  n == null ? '–' : `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n).toFixed(digits)}%`
const plain = (n: number | null | undefined) => (n == null ? '–' : `${n.toFixed(0)}%`)
const toneOf = (n: number | null | undefined) => (n == null || n === 0 ? 'muted' : n > 0 ? 'pos' : 'neg')
const year = (iso: string) => iso.slice(0, 4)
const excess12 = (g: BacktestGroup | undefined) => g?.months['12']?.median_excess

/** The verdict, written from the figures: a dip only counts if it beats the control group. */
function headline(b: Backtest): string {
  const dip = excess12(b.beliefs.dip?.strong)
  const control = excess12(b.beliefs.control?.strong)
  if (dip == null || control == null) return 'Too few events to judge the beliefs yet'
  const gap = dip - control
  if (Math.abs(gap) < 1) return 'Buying strong stocks on a dip did about the same as buying them each January'
  return `Buying strong stocks on a dip ${gap > 0 ? 'beat' : 'lagged'} buying them each January by ${Math.abs(gap).toFixed(1)} points a year`
}

function Groups({ rows }: { rows: [string, BacktestGroup | undefined][] }) {
  return (
    <table>
      <thead>
        <tr>
          <th>Bought</th><th className="num">Events</th><th className="num">Return</th>
          <th className="num">vs MSCI World</th><th className="num">Beat it</th><th className="num">Worst tenth</th>
          <th className="num">Back in 1 year</th><th className="num">2 years</th><th className="num">Typical wait</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, g]) => {
          const held = g?.months['12']
          const control = label.startsWith('Control') // bought without a fall: nothing to recover from
          return (
            <tr key={label}>
              <td>{label}</td>
              <td className="num">{g ? g.events.toLocaleString('en-GB') : '–'}</td>
              <td className={`num ${toneOf(held?.median_return)}`}>{signed(held?.median_return)}</td>
              <td className={`num ${toneOf(held?.median_excess)}`}>{signed(held?.median_excess)}</td>
              <td className="num">{plain(held?.beat_benchmark)}</td>
              <td className={`num ${toneOf(held?.worst_tenth)}`}>{signed(held?.worst_tenth)}</td>
              <td className="num">{control ? '–' : plain(g?.recovered_12m)}</td>
              <td className="num">{control ? '–' : plain(g?.recovered_24m)}</td>
              <td className="num">{control || g?.median_days_to_recover == null ? '–' : `${g.median_days_to_recover} days`}</td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

const PORTFOLIOS: [string, string][] = [
  ['dip_strong', 'Strong stocks on a dip'],
  ['dip_trend_strong', 'Strong stocks, once the trend turns'],
  ['earnings_drop_strong', 'Strong stocks after a fall on results'],
  ['dip_weak', 'Weak stocks on a dip'],
  ['earnings_drop_weak', 'Weak stocks after a fall on results'],
  ['control_strong', 'Control: strong stocks each January'],
  ['control_weak', 'Control: weak stocks each January'],
]

function Portfolio({ label, p }: { label: string; p: BacktestPortfolio }) {
  return (
    <tr>
      <td>{label}</td>
      <td className="num">{signed(p.cagr)}</td>
      <td className={`num ${toneOf(p.cagr_after_tax - p.benchmark_cagr_after_tax)}`}>{signed(p.cagr_after_tax)}</td>
      <td className="num muted">{signed(p.cagr_after_tax_range[0])} to {signed(p.cagr_after_tax_range[1])}</td>
      <td className="num">{p.tax_drag_pct_a_year.toFixed(1)} pts</td>
      <td className="num">{plain(p.turnover)}</td>
      <td className="num">{p.trades_per_year.toFixed(0)}</td>
      <td className="num">{plain(p.average_invested)}</td>
      <td className="num neg">{signed(p.max_drawdown)}</td>
    </tr>
  )
}

function ByYear({ b }: { b: Backtest }) {
  const dip = b.beliefs.dip?.strong?.by_year ?? {}
  const drop = b.beliefs.earnings_drop?.strong?.by_year ?? {}
  const control = b.beliefs.control?.strong?.by_year ?? {}
  const years = [...new Set([...Object.keys(dip), ...Object.keys(drop), ...Object.keys(control)])].sort()
  return (
    <table>
      <thead>
        <tr><th>Bought in</th><th className="num">On a dip</th><th className="num">After a fall on results</th><th className="num">Control</th></tr>
      </thead>
      <tbody>
        {years.map((y) => (
          <tr key={y}>
            <td>{y}</td>
            <td className={`num ${toneOf(dip[y])}`}>{signed(dip[y])}</td>
            <td className={`num ${toneOf(drop[y])}`}>{signed(drop[y])}</td>
            <td className={`num ${toneOf(control[y])}`}>{signed(control[y])}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Results({ b }: { b: Backtest }) {
  const anyPortfolio = Object.values(b.portfolios)[0]
  return (
    <>
      <article className="lead">
        <div>
          <p><span className="tag">Indicative only</span></p>
          <h2 className="headline">{headline(b)}</h2>
          <p className="deck">
            Companies that went bust or were delisted have no prices here, so every figure on this page is flattered.
            Read the groups against each other, not as returns to expect. Buy-the-dip and buy-the-overreaction suggestions stay off.
          </p>
        </div>
        <aside className="figures" aria-label="Figures">
          <dl>
            <div><dt>Period</dt><dd>{year(b.period[0])}–{year(b.period[1])}</dd></div>
            <div><dt>US companies with events</dt><dd>{b.universe.with_events.toLocaleString('en-GB')}</dd></div>
            {anyPortfolio ? <div><dt>MSCI World a year, after tax</dt><dd>{signed(anyPortfolio.benchmark_cagr_after_tax)}</dd></div> : null}
            {anyPortfolio ? <div><dt>MSCI World worst fall</dt><dd className="neg">{signed(anyPortfolio.benchmark_max_drawdown)}</dd></div> : null}
            <div><dt>Run on</dt><dd>{new Date(b.run_on).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })}</dd></div>
          </dl>
        </aside>
      </article>

      <section>
        <div className="section-head"><h2>Belief 1: strong stocks that drop come back</h2></div>
        <p className="note">A dip is a close 20% or more below the 52-week high. Figures are medians over the next 12 months, in euros, including dividends, before tax. "Back" means the price returned to its old high. The control group is what the same kind of stock did without waiting for anything.</p>
        <Groups rows={[
          ['Strong stocks on a dip', b.beliefs.dip?.strong],
          ['Strong stocks, once the trend turns', b.beliefs.dip_trend?.strong],
          ['Middling stocks on a dip', b.beliefs.dip?.middle],
          ['Weak stocks on a dip', b.beliefs.dip?.weak],
          ['Control: strong stocks each January', b.beliefs.control?.strong],
          ['Control: weak stocks each January', b.beliefs.control?.weak],
        ]} />
      </section>

      <section>
        <div className="section-head"><h2>Belief 2: strong stocks that fall on their results recover</h2></div>
        <p className="note">A fall of 5% or more in the first session after the results reached the SEC. Figures as above; "back" means the price before the fall. This tests overreaction to bad news; it can't tell a temporary miss from a guidance cut.</p>
        <Groups rows={[
          ['Strong stocks', b.beliefs.earnings_drop?.strong],
          ['Middling stocks', b.beliefs.earnings_drop?.middle],
          ['Weak stocks', b.beliefs.earnings_drop?.weak],
          ['Control: strong stocks each January', b.beliefs.control?.strong],
        ]} />
      </section>

      <section>
        <div className="section-head"><h2>As a real portfolio</h2></div>
        <p className="note">€70,000 in 20 equal positions, each held for a year, with fees, spread and 26.375% tax on gains. A position opens only when one is free, so the spread shows how much came down to chance. A green after-tax figure beat the MSCI World after its own tax. Weak stocks look better here than their medians suggest: a few huge winners survive in the data, while the failures that would balance them are missing.</p>
        <table>
          <thead>
            <tr>
              <th>Rule</th><th className="num">A year</th><th className="num">After tax</th><th className="num">By chance</th>
              <th className="num">Tax drag</th><th className="num">Turnover</th><th className="num">Trades a year</th>
              <th className="num">Invested</th><th className="num">Worst fall</th>
            </tr>
          </thead>
          <tbody>
            {PORTFOLIOS.map(([key, label]) => (b.portfolios[key] ? <Portfolio key={key} label={label} p={b.portfolios[key]} /> : null))}
          </tbody>
        </table>
      </section>

      <section>
        <div className="section-head"><h2>Year by year, strong stocks</h2></div>
        <p className="note">Twelve months against the MSCI World, by the year of purchase. Dips bunch together in crashes, so a few years can carry the whole result.</p>
        <ByYear b={b} />
      </section>

      <section>
        <div className="section-head"><h2>How to read this</h2></div>
        <ul className="note">
          <li>Strong means at least 8 of the 12 past and health checks of your score, from annual reports as filed at the time; weak means 4 or fewer. Value and growth checks need old analyst estimates, so the full 30-point score isn't tested.</li>
          <li>US companies only, worth €1 billion or more at the time, tradable on Scalable today. Being tradable today is itself a survivor's advantage.</li>
          <li>The rules were fixed before any result was seen and are not tuned to it.</li>
        </ul>
      </section>
    </>
  )
}

export default function Evidence() {
  const backtest = useLoad(api.backtests)
  return (
    <State of={backtest} what="the backtests">
      {(b) => (b ? <Results b={b} /> : <p className="state">The first backtest hasn't been published yet.</p>)}
    </State>
  )
}
