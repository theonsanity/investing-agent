import { useState } from 'react'
import { api, type SwsPick, type SwsWatchlist } from '../api'
import { TREND } from '../format'
import { ScoreCell } from './ScoreCell'
import { State } from '../State'
import { useLoad } from '../useLoad'

const cap = (eur: string | null) => {
  if (eur == null) return '–'
  const bn = Number(eur) / 1e9
  return bn >= 1000 ? `€${(bn / 1000).toFixed(1)} tn` : `€${bn.toFixed(bn >= 10 ? 0 : 1)} bn`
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
      On <a href="#ideas">SWS Watchlist</a>, download the file, import it into the 3️⃣ Watchlist portfolio in SWS, then press Done.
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
  return <SwsSync onDone={() => undefined} />
}
