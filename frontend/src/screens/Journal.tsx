import { useState } from 'react'
import { api, type JournalEntry, type Performance } from '../api'
import { eur, pct, tone } from '../format'
import { State } from '../State'
import { useLoad } from '../useLoad'

const STATUS: Record<JournalEntry['status'], string> = {
  open: 'Open', followed: 'Followed', ignored: 'Ignored', modified: 'Done differently',
}

export function PerformanceTable({ p }: { p: Performance }) {
  const paid = Number(p.contributions)
  const rows: [string, string | null, string][] = [
    ['Your real portfolio', p.real.value, `securities ${eur(p.real.securities)} + cash ${eur(p.real.cash)}`],
    ['Same deposits in the MSCI World ETF', p.benchmark.value, 'bought and sold on each deposit and withdrawal day'],
  ]
  if (p.paper) rows.push(['Following the agent 100%', p.paper.value, `paper portfolio since ${p.paper.since}`])
  return (
    <table>
      <thead><tr><th>Portfolio</th><th className="num">Value</th><th className="num">Gain on {eur(p.contributions)} paid in</th><th /></tr></thead>
      <tbody>
        {rows.map(([label, value, note]) => {
          const gain = value == null ? null : String(((Number(value) - paid) / paid) * 100)
          return (
            <tr key={label}>
              <td>{label}</td>
              <td className="num">{eur(value)}</td>
              <td className={`num ${tone(gain) ?? ''}`}>{pct(gain, true)}</td>
              <td className="muted">{note}</td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function Mark({ entry, onDone }: { entry: JournalEntry; onDone: () => void }) {
  const [note, setNote] = useState(entry.note)
  const [busy, setBusy] = useState(false)
  const save = async (status: JournalEntry['status']) => {
    setBusy(true)
    try { await api.mark(entry.id, status, note); onDone() } finally { setBusy(false) }
  }
  if (entry.status === 'followed') return <span className="muted">bought/sold {entry.followed_on}</span>
  return (
    <span className="form-row" style={{ gap: 12, alignItems: 'baseline', flexWrap: 'nowrap' }}>
      <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why? (optional)" style={{ width: 200, fontSize: 13 }} />
      {entry.status === 'open' ? <>
        <button className="link-button" disabled={busy} onClick={() => save('ignored')}>Ignored</button>
        <button className="link-button" disabled={busy} onClick={() => save('modified')}>Done differently</button>
      </> : <button className="link-button" disabled={busy} onClick={() => save('open')}>Reopen</button>}
    </span>
  )
}

export default function JournalScreen() {
  const performance = useLoad(api.performance)
  const journal = useLoad(api.journal)
  return (
    <>
      <section style={{ marginTop: 0 }}>
        <div className="section-head"><h2>How the three portfolios compare</h2><span className="count">before tax on unsold gains</span></div>
        <p className="note">Your real portfolio against the same money in the MSCI World ETF, and, once you save a monthly plan, a paper portfolio that does exactly what the agent recommended (at the day's close, without fees). The yearly check compares these.</p>
        <State of={performance} what="performance">{(p) => <PerformanceTable p={p} />}</State>
      </section>
      <State of={journal} what="the journal">
        {(j) => (
          <>
            <section>
              <div className="section-head">
                <h2>Recommendations</h2>
                <span className="count">{j.since ? `since ${j.since}` : 'none yet'}</span>
              </div>
              <p className="note">Each saved monthly plan is logged here. A trade in the same stock and direction within 7 days counts as followed; mark the rest so the yearly check knows what you decided.</p>
              {j.recommendations.length ? (
                <table>
                  <thead><tr><th>Date</th><th>Recommendation</th><th className="num">Amount</th><th>Status</th><th>Your decision</th></tr></thead>
                  <tbody>
                    {[...j.recommendations].reverse().map((r) => (
                      <tr key={r.id}>
                        <td className="muted" style={{ whiteSpace: 'nowrap' }}>{r.on}</td>
                        <td>{r.side === 'buy' ? 'Buy' : 'Sell'} {r.name}</td>
                        <td className="num">{r.amount ? eur(r.amount, true) : `${r.shares} shares`}</td>
                        <td className={r.status === 'followed' ? 'pos' : r.status === 'open' ? undefined : 'muted'}>{STATUS[r.status]}{r.note && r.status !== 'followed' ? <span className="isin">{r.note}</span> : null}</td>
                        <td><Mark entry={r} onDone={journal.reload} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : <p className="state">No plan saved yet. Make a plan on the Monthly plan screen and save it to start the journal and the paper portfolio.</p>}
            </section>
            {j.since ? (
              <section>
                <div className="section-head"><h2>Your own ideas</h2><span className="count">{j.own_ideas.length} trades no recommendation asked for</span></div>
                {j.own_ideas.length ? (
                  <table>
                    <thead><tr><th>Date</th><th>Trade</th><th className="num">Shares</th><th className="num">Price</th></tr></thead>
                    <tbody>
                      {[...j.own_ideas].reverse().map((t, i) => (
                        <tr key={`${t.on}-${t.isin}-${i}`}>
                          <td className="muted">{t.on}</td><td>{t.side === 'buy' ? 'Buy' : 'Sell'} {t.name}</td>
                          <td className="num">{t.shares}</td><td className="num">{eur(t.price, true)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : <p className="state">None so far.</p>}
              </section>
            ) : null}
          </>
        )}
      </State>
    </>
  )
}
