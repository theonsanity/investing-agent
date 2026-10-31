import { useState } from 'react'
import { api, type Audit, type Habit } from '../api'
import { pct, tone, TRIGGERS } from '../format'
import { State } from '../State'
import { useLoad } from '../useLoad'

function verdict(h: Habit): string {
  if (h.average_edge == null || h.judged < 5) return 'Too few trades to judge yet'
  const edge = Number(h.average_edge)
  if (h.side === 'buy') return edge > 2 ? 'Beat buying the ETF' : edge < -2 ? 'Trailed buying the ETF' : 'About the same as the ETF'
  return edge > 2 ? 'Selling helped' : edge < -2 ? 'Holding on would have paid more' : 'About break-even'
}

function Summary({ audit }: { audit: Audit }) {
  const ordered = [...audit.summary].sort((a, b) => (a.side === b.side ? b.judged - a.judged : a.side === 'buy' ? -1 : 1))
  return (
    <table>
      <thead>
        <tr>
          <th>Habit</th><th className="num">Trades</th><th className="num">Judged</th>
          <th className="num">Worked</th><th className="num">Average edge</th><th>Verdict</th>
        </tr>
      </thead>
      <tbody>
        {ordered.map((h) => (
          <tr key={h.side + h.trigger}>
            <td>{h.side === 'buy' ? 'Buying' : 'Selling'} · {TRIGGERS[h.trigger] ?? h.trigger}</td>
            <td className="num">{h.trades}</td>
            <td className="num">{h.judged}</td>
            <td className="num">{h.hit_rate == null ? '–' : `${Math.round(Number(h.hit_rate))}%`}</td>
            <td className={`num ${tone(h.average_edge) ?? ''}`}>{h.average_edge == null ? '–' : `${pct(h.average_edge, true).replace('%', '')} pts`}</td>
            <td>{verdict(h)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Trades({ audit }: { audit: Audit }) {
  const [habit, setHabit] = useState('all')
  const habits = [...new Set(audit.trades.map((t) => `${t.side}:${t.trigger}`))].sort()
  const shown = audit.trades
    .filter((t) => habit === 'all' || `${t.side}:${t.trigger}` === habit)
    .slice()
    .reverse()
  return (
    <>
      <div className="form-row" style={{ marginBottom: 12 }}>
        <label className="field">
          Show
          <select value={habit} onChange={(e) => setHabit(e.target.value)}>
            <option value="all">All {audit.trades.length} trades</option>
            {habits.map((h) => {
              const [side, trigger] = h.split(':')
              return <option key={h} value={h}>{side === 'buy' ? 'Buying' : 'Selling'} · {TRIGGERS[trigger] ?? trigger}</option>
            })}
          </select>
        </label>
        <span className="muted" style={{ fontSize: 13 }}>{shown.length} trades, newest first</span>
      </div>
      <table>
        <thead>
          <tr>
            <th>Date</th><th>Holding</th><th>Trade</th><th>Likely trigger</th>
            <th className="num">4 weeks before</th><th className="num">90 days after</th>
            <th className="num">ETF, same 90 days</th><th className="num">Edge</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((t, i) => (
            <tr key={`${t.on}-${t.isin}-${i}`}>
              <td className="muted" style={{ whiteSpace: 'nowrap' }}>{t.on}</td>
              <td>{t.name}</td>
              <td>{t.side === 'buy' ? 'Buy' : 'Sell'}</td>
              <td className="muted">{TRIGGERS[t.trigger] ?? t.trigger}</td>
              <td className={`num ${tone(t.move_before) ?? ''}`}>{pct(t.move_before, true)}</td>
              <td className={`num ${tone(t.after_90_days) ?? ''}`}>{t.after_90_days == null ? <span className="muted">pending</span> : pct(t.after_90_days, true)}</td>
              <td className="num muted">{t.side === 'buy' ? pct(t.benchmark_after_90_days, true) : '–'}</td>
              <td className={`num ${tone(t.edge) ?? ''}`}>{t.edge == null ? '–' : `${pct(t.edge, true).replace('%', '')} pts`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}

export default function AuditScreen() {
  const audit = useLoad(api.audit)
  return (
    <State of={audit} what="the trading audit (prices for every trade, this takes a minute the first time)">
      {(data) => (
        <>
          <section style={{ marginTop: 0 }}>
            <div className="section-head">
              <h2>Do your habits pay?</h2>
              <span className="count">{data.trades.filter((t) => t.edge != null).length} of {data.trades.length} trades judged</span>
            </div>
            <p className="note">
              A buy is compared with putting the same money into the MSCI World ETF for 90 days; a sale with holding on for 90 days.
              Edge is in percentage points in your favour. Fees, tax and dividends are not included yet.
            </p>
            <Summary audit={data} />
          </section>
          <section>
            <div className="section-head"><h2>Every trade</h2></div>
            <Trades audit={data} />
          </section>
        </>
      )}
    </State>
  )
}
