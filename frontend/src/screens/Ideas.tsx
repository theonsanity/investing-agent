import { useState } from 'react'
import { api, type Screened, type SwsPick, type SwsWatchlist } from '../api'
import { ScoreCell, TREND } from './Analyze'
import { State } from '../State'
import { useLoad } from '../useLoad'

type Filter = { gate: string; minTotal: number; sector: string; trend: string }

const cap = (eur: string | null) => {
  if (eur == null) return '–'
  const bn = Number(eur) / 1e9
  return bn >= 1000 ? `€${(bn / 1000).toFixed(1)} tn` : `€${bn.toFixed(bn >= 10 ? 0 : 1)} bn`
}

function Row({ r, onWatch }: { r: Screened; onWatch: () => void }) {
  const [busy, setBusy] = useState(false)
  const toggle = async () => {
    setBusy(true)
    try { await (r.watched ? api.unwatch(r.isin) : api.watch(r.isin)); onWatch() } finally { setBusy(false) }
  }
  return (
    <tr>
      <td>
        <a href={`#analyze/${r.isin}`}>{r.name ?? r.isin}</a>
        {r.held ? <span className="isin">held</span> : r.watched ? <span className="isin">watchlist</span> : null}
      </td>
      <td className="muted">{r.sector ?? '–'}</td>
      <td className="muted">{r.country}</td>
      <td className="num">{cap(r.market_cap)}</td>
      <td className="num"><ScoreCell row={r} /></td>
      {(['value', 'growth', 'past', 'health', 'dividends'] as const).map((a) => (
        <td key={a} className="num">{r.axes ? r.axes[a] : '–'}</td>
      ))}
      <td className={r.trend === 'down' ? 'neg' : r.trend === 'up' ? 'pos' : 'muted'}>{r.trend ? TREND[r.trend] : '–'}</td>
      <td>{r.held ? null : <button className="link-button" disabled={busy} onClick={toggle}>{r.watched ? 'Unwatch' : 'Watch'}</button>}</td>
    </tr>
  )
}

function Suggestions({ onWatch }: { onWatch: () => void }) {
  const picks = useLoad(api.candidates)
  return (
    <section style={{ marginTop: 0 }}>
      <div className="section-head"><h2>Suggestions</h2><span className="count">high score, quality gate passed, uptrend</span></div>
      <p className="note">
        The best-scoring stocks you neither hold nor watch. A suggestion is a starting point for your own
        research, not a buy signal: run it through Check a trade first, since the 12 rules still apply.
      </p>
      <State of={picks} what="suggestions">
        {(rows) => rows.length ? (
          <table>
            <thead>
              <tr>
                <th>Stock</th><th>Sector</th><th>Country</th><th className="num">Market cap</th><th className="num">Score</th>
                <th className="num">Value</th><th className="num">Growth</th><th className="num">Past</th>
                <th className="num">Health</th><th className="num">Dividends</th><th>Trend</th><th />
              </tr>
            </thead>
            <tbody>{rows.map((r) => <Row key={r.isin} r={r} onWatch={() => { picks.reload(); onWatch() }} />)}</tbody>
          </table>
        ) : <p className="state">No stock clears the bar this week (22 of 30 or more, quality gate passed, uptrend).</p>}
      </State>
    </section>
  )
}

export function SwsReminder({ state }: { state: SwsWatchlist }) {
  if (!state.due) return null
  const parts = [
    state.add.length ? `${state.add.length} to add` : '',
    state.remove.length ? `${state.remove.length} to remove` : '',
    state.dropped.length ? `${state.dropped.length} leaving your watchlist` : '',
  ].filter(Boolean).join(', ')
  return (
    <p className="filter-note">
      ⏰ Your best 30 for Simply Wall St changed{state.imported_on ? ` since your import on ${state.imported_on}` : ''} ({parts}).
      On <a href="#ideas">Ideas</a>, download the file, import it into the 3️⃣ Watchlist portfolio in SWS, then press Done.
    </p>
  )
}

const STATUS = { keep: 'stays', new: '🆕 new', drop: '↩ leaves' } as const

function PickRow({ r }: { r: SwsPick }) {
  const bonus = r.rank_bonus ? ` (${r.rank_bonus > 0 ? '+' : ''}${r.rank_bonus} from ${r.rank_source === 'SWS' ? "SWS's fair value" : "the analysts' target"})` : ''
  return (
    <tr>
      <td><a href={`#analyze/${r.isin}`}>{r.name}</a></td>
      <td className="muted">{r.sector ?? '–'}</td>
      <td className="num">{r.gate ? <ScoreCell row={{ total: r.total, gate: r.gate }} /> : '–'}</td>
      <td className="num" title={`Score ${r.total}${bonus}`}>{r.rank}</td>
      <td className={r.trend === 'down' ? 'neg' : r.trend === 'up' ? 'pos' : 'muted'}>{r.trend ? TREND[r.trend] : '–'}</td>
      <td className="num">{cap(r.market_cap)}</td>
      <td className={r.status === 'drop' ? 'neg' : r.status === 'new' ? 'pos' : 'muted'}>{STATUS[r.status]}{r.reason ? `: ${r.reason}` : ''}</td>
    </tr>
  )
}

function SwsSync({ onDone }: { onDone: () => void }) {
  const state = useLoad(api.swsWatchlist)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const act = (action: () => Promise<unknown>) => async () => {
    setBusy(true); setError(undefined)
    try { await action(); state.reload(); onDone() } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <section style={{ marginTop: 0 }}>
      <div className="section-head"><h2>Best 30 for your SWS Watchlist</h2>
        <span className="count">{state.data ? `${state.data.target.length} of 30 · scored ${state.data.scored_on ?? '–'}` : ''}</span></div>
      <p className="note">
        Your watchlist is kept as 1-share dummy buys in the 3️⃣ Watchlist portfolio in Simply Wall St, so you can download
        SWS's detailed data for it. Each Saturday the list is rescored. A watched stock stays while it qualifies (quality gate
        passed, score 21 or more of 30, trend not falling, not held); one that fails leaves. Empty slots fill from the whole
        market by rank: the score plus up to 2 points when the price is well below fair value (SWS's, else the analysts'
        target), minus 2 when above it. Ties go to the rising trend, then the larger company, with at most 6 new names per
        sector. A stock you unwatch by hand is not refilled. The file holds only the changes; in SWS, open 3️⃣ Watchlist,
        then Add transactions and Import file. Prices are the last close in the listing's currency (dollars for US
        companies) and only set the dummy cost. Your watchlist here changes only when you press Done.
      </p>
      <State of={state} what="the SWS watchlist">
        {(data) => (
          <>
            <SwsReminder state={data} />
            {!data.due ? <p className="note">✅ Up to date{data.imported_on ? `: imported on ${data.imported_on}` : ''}.</p> : (
              <div className="form-row" style={{ marginBottom: 16 }}>
                <button className="button" disabled={busy} onClick={act(api.swsDownload)}>Download file for SWS</button>
                <button className="link-button" disabled={busy} onClick={act(api.swsImported)}>Done, imported into SWS</button>
                {data.add.length ? <span className="muted">Add: {data.target.filter((r) => data.add.includes(r.isin)).map((r) => r.name).join(', ')}</span> : null}
                {data.remove.length ? <span className="muted">Remove: {data.remove.map((r) => r.name).join(', ')}</span> : null}
              </div>
            )}
            {data.target.length || data.dropped.length ? (
              <table style={{ marginBottom: 24 }}>
                <thead>
                  <tr>
                    <th>Stock</th><th>Sector</th><th className="num">Score</th><th className="num">Rank</th>
                    <th>Trend</th><th className="num">Market cap</th><th>This week</th>
                  </tr>
                </thead>
                <tbody>{[...data.target, ...data.dropped].map((r) => <PickRow key={r.isin} r={r} />)}</tbody>
              </table>
            ) : null}
            {error ? <p className="neg">{error}</p> : null}
          </>
        )}
      </State>
    </section>
  )
}

export default function Ideas() {
  const [filter, setFilter] = useState<Filter>({ gate: 'pass', minTotal: 18, sector: '', trend: '' })
  const rows = useLoad(() => api.screener())
  const all = rows.data ?? []
  const sectors = [...new Set(all.map((r) => r.sector).filter((s): s is string => !!s))].sort()
  const set = (patch: Partial<Filter>) => setFilter((f) => ({ ...f, ...patch }))
  const shown = all.filter((r) => (!filter.gate || r.gate === filter.gate) && r.total >= filter.minTotal
    && (!filter.sector || r.sector === filter.sector) && (!filter.trend || r.trend === filter.trend))
  return (
    <>
    <SwsSync onDone={rows.reload} />
    <Suggestions onWatch={rows.reload} />
    <section>
      <div className="section-head">
        <h2>Ideas from the whole market</h2>
        <span className="count">{all.length ? `${shown.length} of ${all.length} scored stocks` : ''}</span>
      </div>
      <p className="note">Every stock of €1 billion or more you can trade on Scalable (gettex and Xetra), scored each Saturday with the same 30 points and trend as your holdings. Open one for the full report; Watch adds it to your watchlist on Scores. The five columns are the score's categories (0–6 each, explained on Scores); the market cap is the company's size in euros.</p>
      <div className="form-row" style={{ marginBottom: 16 }}>
        <label className="field">Quality gate
          <select value={filter.gate} onChange={(e) => set({ gate: e.target.value })}>
            <option value="pass">Passed</option><option value="">Any</option>
          </select>
        </label>
        <label className="field">Score at least
          <select value={filter.minTotal} onChange={(e) => set({ minTotal: Number(e.target.value) })}>
            {[0, 12, 18, 22, 25].map((n) => <option key={n} value={n}>{n ? `${n}/30` : 'any'}</option>)}
          </select>
        </label>
        <label className="field">Trend
          <select value={filter.trend} onChange={(e) => set({ trend: e.target.value })}>
            <option value="">Any</option><option value="up">Uptrend</option><option value="sideways">Sideways</option><option value="down">Downtrend</option>
          </select>
        </label>
        <label className="field">Sector
          <select value={filter.sector} onChange={(e) => set({ sector: e.target.value })}>
            <option value="">All</option>{sectors.map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
      </div>
      <State of={rows} what="the screener">
        {() => shown.length ? (
          <table>
            <thead>
              <tr>
                <th>Stock</th><th>Sector</th><th>Country</th><th className="num">Market cap</th><th className="num">Score</th>
                <th className="num">Value</th><th className="num">Growth</th><th className="num">Past</th>
                <th className="num">Health</th><th className="num">Dividends</th><th>Trend</th><th />
              </tr>
            </thead>
            <tbody>{shown.slice(0, 200).map((r) => <Row key={r.isin} r={r} onWatch={rows.reload} />)}</tbody>
          </table>
        ) : <p className="state">{all.length ? 'Nothing matches these filters.' : 'The universe is scored on Saturday nights; the first run is still in progress.'}</p>}
      </State>
    </section>
    </>
  )
}
