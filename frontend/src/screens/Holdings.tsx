import { useMemo, useState } from 'react'
import { api, BUCKET_LABELS, type Review, type ReviewPosition } from '../api'
import { eur, pct, tone } from '../format'
import { State } from '../State'
import { useLoad } from '../useLoad'

type Column = 'ticker' | 'bucket' | 'theme' | 'value' | 'weight' | 'return_pct'
const COLUMNS: { id: Column; label: string; numeric: boolean }[] = [
  { id: 'ticker', label: 'Position', numeric: false },
  { id: 'bucket', label: 'Bucket', numeric: false },
  { id: 'theme', label: 'Theme · country', numeric: false },
  { id: 'value', label: 'Value', numeric: true },
  { id: 'weight', label: 'Weight', numeric: true },
  { id: 'return_pct', label: 'Against cost', numeric: true },
]
const STATUS = { BREACH: '🔴', WARN: '🟡', OK: '🟢' } as const

function Table({ data }: { data: Review }) {
  const [sort, setSort] = useState<{ by: Column; desc: boolean }>({ by: 'value', desc: true })
  const rows = useMemo(() => {
    const key = (p: ReviewPosition) => {
      const v = p[sort.by]
      return COLUMNS.find((c) => c.id === sort.by)?.numeric ? Number(v ?? -Infinity) : String(v ?? '').toLowerCase()
    }
    return [...data.positions].sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0) * (sort.desc ? -1 : 1))
  }, [data, sort])

  return (
    <table>
      <thead>
        <tr>
          <th />
          {COLUMNS.map((c) => (
            <th key={c.id} className={c.numeric ? 'num' : undefined}
              aria-sort={sort.by === c.id ? (sort.desc ? 'descending' : 'ascending') : undefined}>
              <button onClick={() => setSort({ by: c.id, desc: sort.by === c.id ? !sort.desc : c.numeric })}>{c.label}</button>
            </th>
          ))}
          <th>SWS entered</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((p) => (
          <tr key={p.ticker}>
            <td title={p.status}>{STATUS[p.status]}</td>
            <td>
              <strong>{p.ticker}</strong> <span className="muted">{p.name !== p.ticker ? p.name : ''}</span>
              {p.isins.length > 1 ? <span className="isin">{p.isins.length} listings</span> : null}
            </td>
            <td>
              {p.bucket ? BUCKET_LABELS[p.bucket] : <span className="muted">no data</span>}
              {p.bucket_source === 'Yahoo'
                ? <span className="isin" title="Estimated from Yahoo: analysts' target price and forecast growth. Enter SWS numbers on Inputs to replace it.">est.</span>
                : null}
              {p.scalable_tag && p.bucket && p.scalable_tag !== p.bucket
                ? <> <span className="tag" title={`Tagged ${p.scalable_tag} in Scalable`}>Re-tag</span></> : null}
            </td>
            <td className="muted">
              {p.etf ? 'ETF' : p.theme ? `${p.theme} / ${p.sub} · ${p.country}` : <a href="#inputs">not mapped</a>}
            </td>
            <td className="num">{p.value == null ? <span className="muted">no price</span> : eur(p.value)}</td>
            <td className="num">{pct(p.weight)}</td>
            <td className={`num ${tone(p.return_pct) ?? ''}`}>{pct(p.return_pct, true)}</td>
            <td className={p.stale ? 'neg' : 'muted'}>{p.sws_pulled_on ?? '–'}{p.stale ? ' (stale)' : ''}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export default function Holdings() {
  const review = useLoad(api.review)
  return (
    <State of={review} what="your holdings">
      {(data) => (
        <section style={{ marginTop: 0 }}>
          <div className="section-head">
            <h2>Holdings</h2>
            <span className="count">{data.positions.length} positions · {eur(data.total)}</span>
          </div>
          <p className="note">
            One row per position: NVIDIA's share and its CDR count as one. "Against cost" compares the value with the
            average buy price, fees included (rule R8). The bucket comes from your SWS numbers; "est." marks a bucket
            estimated from Yahoo (discount to the analysts' target price, forecast earnings growth) until you enter them.
          </p>
          <Table data={data} />
        </section>
      )}
    </State>
  )
}
