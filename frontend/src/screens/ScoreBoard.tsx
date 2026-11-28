import { useState } from 'react'
import {
  api, ROLE_LABELS, SIGNAL_LABELS, SIGNAL_ORDER, type Axes, type Role, type Scored, type Screened, type StockSignal,
} from '../api'
import { pct, TREND } from '../format'
import { State } from '../State'
import type { Loaded } from '../useLoad'
import { opinionText, SwsCell } from './SecondOpinion'
import { ScoreCell } from './ScoreCell'

const AXES = ['value', 'growth', 'past', 'health', 'dividends'] as const

type Row = {
  isin: string; name: string; sector: string | null; held: boolean; watched: boolean
  total: number; gate: Scored['gate']; trend: Scored['trend']; axes: Axes | null
  signal: StockSignal | null; signal_reasons: string[]; rank: number | null; rank_bonus: number
  rank_source: Scored['rank_source']; discount_pct: string | null; market_cap: string | null
  role: Role | null; mine: boolean; loading: boolean; scored: Scored | null
}

type Filter = { show: string; signal: string; trend: string; gate: string; minTotal: number; sector: string }
const DEFAULT: Filter = { show: 'mine', signal: '', trend: '', gate: '', minTotal: 0, sector: '' }
const BEST: Filter = { show: 'ideas', signal: 'buy_up', trend: 'up', gate: 'pass', minTotal: 18, sector: '' }

const SHOW = [
  ['mine', 'Holdings and watchlist'], ['held', 'Holdings only'], ['watch', 'Watchlist only'],
  ['ideas', 'Not mine: the whole market'], ['all', 'Everything'],
] as const
const SIGNALS = [
  ['', 'Any'], ['strong_buy', 'Strong Buy'], ['buy_up', 'Buy or better'], ['buy', 'Buy'], ['hold', 'Hold'],
  ['sell', 'Sell'], ['sell_down', 'Sell or worse'], ['strong_sell', 'Strong Sell'],
] as const

const matchSignal = (want: string, s: StockSignal | null) => {
  if (!want) return true
  if (!s) return false
  if (want === 'buy_up') return SIGNAL_ORDER[s] >= SIGNAL_ORDER.buy
  if (want === 'sell_down') return SIGNAL_ORDER[s] <= SIGNAL_ORDER.sell
  return s === want
}

const cap = (eur: string | null) => {
  if (eur == null) return '–'
  const bn = Number(eur) / 1e9
  return bn >= 1000 ? `€${(bn / 1000).toFixed(1)} tn` : `€${bn.toFixed(bn >= 10 ? 0 : 1)} bn`
}

const signalClass = (s: StockSignal | null) =>
  s === 'strong_buy' || s === 'buy' ? 'pos' : s === 'sell' || s === 'strong_sell' ? 'neg' : 'muted'

export function ScoreBoard({ scores, market, roleOf, onWatch }: {
  scores: Loaded<Scored[]>; market: Loaded<Screened[]>
  roleOf: (r: Scored) => { role: Role | null; mine: boolean }; onWatch: () => void
}) {
  const [filter, setFilter] = useState<Filter>(DEFAULT)
  const [busy, setBusy] = useState<string>()
  const set = (patch: Partial<Filter>) => setFilter((f) => ({ ...f, ...patch }))

  const toggle = async (r: Row) => {
    setBusy(r.isin)
    try { await (r.watched ? api.unwatch(r.isin) : api.watch(r.isin)); onWatch(); market.reload() } finally { setBusy(undefined) }
  }

  const build = (mine: Scored[]): Row[] => {
    const own = new Map(mine.map((s) => [s.isin, s]))
    const rows: Row[] = mine.map((s) => {
      const { role, mine: mineRole } = roleOf(s)
      return {
        isin: s.isin, name: s.name, sector: s.sector, held: s.held, watched: !s.held, total: s.total, gate: s.gate,
        trend: s.trend, axes: s.axes, signal: s.signal, signal_reasons: s.signal_reasons, rank: s.rank,
        rank_bonus: s.rank_bonus, rank_source: s.rank_source, discount_pct: s.discount_pct, market_cap: null,
        role: mineRole ? role : null, mine: true, loading: s.flags.includes('loading'), scored: s,
      }
    })
    for (const m of market.data ?? []) {
      if (own.has(m.isin)) continue
      rows.push({
        isin: m.isin, name: m.name ?? m.isin, sector: m.sector, held: m.held, watched: m.watched, total: m.total,
        gate: m.gate, trend: m.trend, axes: m.axes, signal: m.signal, signal_reasons: m.signal_reasons, rank: m.rank,
        rank_bonus: m.rank_bonus, rank_source: m.rank_source, discount_pct: m.discount_pct, market_cap: m.market_cap,
        role: null, mine: m.held || m.watched, loading: false, scored: null,
      })
    }
    const cmp = (r: Row) => (r.signal ? SIGNAL_ORDER[r.signal] : -1)
    return rows.sort((a, b) => cmp(b) - cmp(a) || (b.rank ?? b.total) - (a.rank ?? a.total) || b.total - a.total)
  }

  const visible = (r: Row) =>
    (filter.show === 'all' || (filter.show === 'mine' && r.mine) || (filter.show === 'held' && r.held)
      || (filter.show === 'watch' && r.watched && !r.held) || (filter.show === 'ideas' && !r.mine))
    && matchSignal(filter.signal, r.signal) && (!filter.trend || r.trend === filter.trend)
    && (!filter.gate || r.gate === filter.gate) && r.total >= filter.minTotal
    && (!filter.sector || r.sector === filter.sector)

  return (
    <State of={scores} what="scores">
      {(mine) => {
        const all = build(mine)
        const sectors = [...new Set(all.map((r) => r.sector).filter((s): s is string => !!s))].sort()
        const shown = all.filter(visible)
        const needsMarket = filter.show === 'ideas' || filter.show === 'all'
        return (
          <>
            <div className="form-row" style={{ marginBottom: 16 }}>
              <label className="field">Show
                <select value={filter.show} onChange={(e) => set({ show: e.target.value })}>
                  {SHOW.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </label>
              <label className="field">Signal
                <select value={filter.signal} onChange={(e) => set({ signal: e.target.value })}>
                  {SIGNALS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </label>
              <label className="field">Trend
                <select value={filter.trend} onChange={(e) => set({ trend: e.target.value })}>
                  <option value="">Any</option><option value="up">Uptrend</option><option value="sideways">Sideways</option><option value="down">Downtrend</option>
                </select>
              </label>
              <label className="field">Quality gate
                <select value={filter.gate} onChange={(e) => set({ gate: e.target.value })}>
                  <option value="">Any</option><option value="pass">Passed</option><option value="fail">Failed</option>
                </select>
              </label>
              <label className="field">Score at least
                <select value={filter.minTotal} onChange={(e) => set({ minTotal: Number(e.target.value) })}>
                  {[0, 12, 18, 22, 25].map((n) => <option key={n} value={n}>{n ? `${n}/30` : 'any'}</option>)}
                </select>
              </label>
              <label className="field">Sector
                <select value={filter.sector} onChange={(e) => set({ sector: e.target.value })}>
                  <option value="">All</option>{sectors.map((s) => <option key={s}>{s}</option>)}
                </select>
              </label>
              <button className="button" onClick={() => setFilter(BEST)} title="Not mine, Buy or better, uptrend, quality gate passed, score 18 or more">Best new picks</button>
              <button className="link-button" onClick={() => setFilter(DEFAULT)}>Reset</button>
            </div>
            {needsMarket && market.loading && !market.data ? <p className="state loading">Loading the whole market…</p> : null}
            {needsMarket && market.error ? <p className="state error">Could not load the market: {market.error}</p> : null}
            <p className="count" style={{ marginBottom: 8 }}>{shown.length} of {all.length} stocks</p>
            {shown.length ? (
              <table>
                <thead>
                  <tr>
                    <th>Stock</th><th>Signal</th><th className="num">Rank</th><th className="num">Score</th>
                    <th className="num">Value</th><th className="num">Growth</th><th className="num">Past</th>
                    <th className="num">Health</th><th className="num">Dividends</th><th className="num">SWS</th>
                    <th className="num">Below fair value</th><th>Trend</th><th>Role</th><th>Sector</th>
                    <th className="num">Market cap</th><th />
                  </tr>
                </thead>
                <tbody>
                  {shown.slice(0, 200).map((r) => (
                    <tr key={r.isin}>
                      <td>
                        <a href={`#analyze/${r.isin}`}>{r.name}</a>
                        {r.held ? <span className="isin">held</span> : r.watched ? <span className="isin">watchlist</span> : null}
                      </td>
                      <td className={`nowrap ${signalClass(r.signal)}`} title={r.signal_reasons.join(' · ')}>
                        {r.loading ? <span className="tag">Data loading</span> : r.signal ? <strong>{SIGNAL_LABELS[r.signal]}</strong> : '–'}
                      </td>
                      <td className="num" title={r.rank_bonus ? `Score ${r.total} ${r.rank_bonus > 0 ? '+' : '−'} ${Math.abs(r.rank_bonus)} for the discount to fair value (${r.rank_source})` : `Score ${r.total}, no valuation bonus`}>
                        <strong>{r.rank ?? '–'}</strong>{r.rank_bonus ? <span className={r.rank_bonus > 0 ? 'pos' : 'neg'}> {r.rank_bonus > 0 ? '+' : '−'}{Math.abs(r.rank_bonus)}</span> : null}
                      </td>
                      <td className="num"><ScoreCell row={r} /></td>
                      {AXES.map((a) => (
                        <td key={a} className={`num ${a === 'health' && r.axes && r.axes.health < 2 && r.gate !== 'not_enough_data' ? 'neg' : ''}`}>{r.axes ? r.axes[a] : '–'}</td>
                      ))}
                      <td className="num">{r.scored ? <SwsCell row={r.scored} appTotal={r.total} /> : <span className="muted">–</span>}</td>
                      <td className="num nowrap" title={r.scored ? opinionText(r.scored) : undefined}>
                        {r.discount_pct != null ? (
                          <span className={Number(r.discount_pct) < 0 ? 'neg' : r.rank_source === 'analysts' ? 'muted' : undefined}>
                            {pct(r.discount_pct)}{r.rank_source === 'analysts' ? <span className="isin">est.</span> : null}
                          </span>
                        ) : <span className="muted">–</span>}
                        {r.scored?.disagree ? ' ⚠' : ''}
                      </td>
                      <td className={r.trend === 'down' ? 'neg' : r.trend === 'up' ? 'pos' : 'muted'}>{r.trend ? TREND[r.trend] : '–'}</td>
                      <td className="nowrap">{r.role ? ROLE_LABELS[r.role] : r.scored?.proposed_role ? <>{ROLE_LABELS[r.scored.proposed_role]}<span className="isin">if bought</span></> : <span className="muted">–</span>}</td>
                      <td className="muted">{r.sector ?? '–'}</td>
                      <td className="num">{cap(r.market_cap)}</td>
                      <td>{r.held ? null : <button className="link-button" disabled={busy === r.isin} onClick={() => toggle(r)}>{r.watched ? 'Unwatch' : 'Watch'}</button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : <p className="state">{needsMarket && !market.data ? '' : 'Nothing matches these filters.'}</p>}
            {shown.length > 200 ? <p className="note">Showing the first 200. Narrow the filters to see the rest.</p> : null}
          </>
        )
      }}
    </State>
  )
}
