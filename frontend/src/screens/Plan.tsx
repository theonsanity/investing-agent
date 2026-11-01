import { useState } from 'react'
import { api, type Plan, type Risk } from '../api'
import { etfShare, eur, pct } from '../format'
import { useLoad } from '../useLoad'

function SavePlan({ amount }: { amount: number }) {
  const [state, setState] = useState<{ saved?: string; error?: string; busy?: boolean }>({})
  const save = async () => {
    setState({ busy: true })
    try {
      const result = await api.savePlan(amount)
      setState({ saved: `Saved as the plan for ${result.month}: ${result.recommendations} recommendations in the journal.` })
    } catch (e) { setState({ error: (e as Error).message }) }
  }
  return (
    <p className="form-row" style={{ marginTop: 16, alignItems: 'baseline' }}>
      <button className="button" disabled={state.busy} onClick={save}>Save as this month's plan</button>
      {state.saved ? <a href="#journal">{state.saved}</a> : <span className="muted" style={{ fontSize: 13 }}>Logs it in the journal; saving again this month replaces it.</span>}
      {state.error ? <span className="neg">{state.error}</span> : null}
    </p>
  )
}

function PlanResult({ plan, amount, risk }: { plan: Plan; amount: number; risk?: Risk }) {
  const split = Math.round((Number(plan.etf) / amount) * 100)
  const byName = new Map(risk?.positions.map((p) => [p.name, p]) ?? [])
  const peak = new Map(risk?.warnings.filter((w) => w.kind === 'thesis_check').map((w) => [w.subject, w.value]) ?? [])
  const before = risk ? etfShare(risk.positions) : undefined
  const after = risk ? etfShare(risk.positions, Number(plan.etf), amount) : undefined
  return (
    <>
      <article className="lead">
        <div>
          <h2 className="headline">{eur(plan.etf, true)} to the world ETF, {eur(plan.stocks, true)} to stocks</h2>
          <p className="deck">The ETF part goes to {plan.etf_target}. Why the split is {split}/{100 - split}:</p>
          <ul className="reasons">{plan.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          <SavePlan amount={amount} />
        </div>
        <aside className="figures" aria-label="Effect of the plan">
          <dl>
            <div><dt>New cash</dt><dd>{eur(String(amount), true)}</dd></div>
            <div><dt>ETF share today</dt><dd>{before == null ? '–' : pct(String(before))}</dd></div>
            <div>
              <dt>ETF share after</dt>
              <dd>{after == null ? '–' : pct(String(after))}<span className="sub">once all new cash is invested</span></dd>
            </div>
          </dl>
        </aside>
      </article>

      <div className="cols-3-1">
        <section>
          <div className="section-head">
            <h2>Fine to add to</h2>
            <span className="count">{plan.eligible_stocks.length} holdings</span>
          </div>
          <p className="note">Inside your limits, not in an overweight sector and not far below their peak. Choosing among them and the amounts stays with you until stock scores arrive.</p>
          {plan.eligible_stocks.length ? (
            <table>
              <thead><tr><th>Holding</th><th>Sector</th><th className="num">Value</th><th className="num">Weight</th></tr></thead>
              <tbody>
                {plan.eligible_stocks.map((name) => {
                  const p = byName.get(name)
                  return (
                    <tr key={name}>
                      <td>{name}</td>
                      <td className="muted">{p?.sector ?? '–'}</td>
                      <td className="num">{eur(p?.value)}</td>
                      <td className="num">{pct(p?.weight)}{peak.has(name) ? <span className="neg"> · {pct(peak.get(name))}</span> : null}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          ) : <p className="state">No holding qualifies this month, so the stock part can wait or go to the ETF too.</p>}
        </section>
        <section>
          <div className="section-head"><h2>Trims</h2><span className="count">{plan.trims.length || 'none'}</span></div>
          <p className="note">Only for single stocks still above your limit after the new cash; shown with the tax due if you sold today.</p>
          {plan.trims.length ? (
            <table>
              <thead><tr><th>Holding</th><th className="num">Sell</th><th className="num">Proceeds</th><th className="num">Tax</th><th className="num">You keep</th></tr></thead>
              <tbody>
                {plan.trims.map((t) => (
                  <tr key={t.name}>
                    <td>{t.name}</td><td className="num">{t.shares}</td><td className="num">{eur(t.proceeds, true)}</td>
                    <td className="num">{eur(t.tax_due, true)}</td><td className="num">{eur(t.net_proceeds, true)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <p className="state">Nothing to trim: no single stock is above your limit.</p>}
        </section>
      </div>
    </>
  )
}

export default function PlanScreen() {
  const risk = useLoad(api.risk)
  const [amount, setAmount] = useState('750')
  const [plan, setPlan] = useState<{ result: Plan; amount: number }>()
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState(false)

  const make = async (event: React.FormEvent) => {
    event.preventDefault()
    const value = Number(amount)
    if (!(value > 0)) { setError('Enter the amount of new cash in euros, for example 750.'); return }
    setBusy(true); setError(undefined)
    try { setPlan({ result: await api.plan(value), amount: value }) }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  return (
    <>
      <section style={{ marginTop: 0 }}>
        <div className="section-head"><h2>This month's new cash</h2></div>
        <p className="note">The plan keeps your current ETF/stock mix and shifts toward the world ETF when a limit is crossed or the portfolio is far below its peak. Suggestions only; you decide.</p>
        <form className="form-row" onSubmit={make}>
          <label className="field">
            Amount in euros
            <input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} style={{ width: 140 }} />
          </label>
          <button className="button" disabled={busy}>{busy ? 'Working…' : 'Make the plan'}</button>
        </form>
        {error ? <p className="state error">{error}</p> : null}
      </section>
      {plan ? <section><PlanResult plan={plan.result} amount={plan.amount} risk={risk.data} /></section> : null}
    </>
  )
}
