import { useMemo, useState } from 'react'
import { api, type Position, type Risk, type Scored } from '../api'
import { eur, pct } from '../format'
import { State } from '../State'
import { useLoad } from '../useLoad'

type Column = 'name' | 'sector' | 'quantity' | 'value' | 'weight' | 'fromPeak'
type Row = Position & { fromPeak: string | null; flags: string[] }

const COLUMNS: { id: Column; label: string; numeric: boolean }[] = [
  { id: 'name', label: 'Holding', numeric: false },
  { id: 'sector', label: 'Sector', numeric: false },
  { id: 'quantity', label: 'Shares', numeric: true },
  { id: 'value', label: 'Value', numeric: true },
  { id: 'weight', label: 'Weight', numeric: true },
  { id: 'fromPeak', label: 'From peak', numeric: true },
]

function rows(risk: Risk): Row[] {
  return risk.positions.map((p) => {
    const mine = risk.warnings.filter((w) => w.subject === p.name)
    const recheck = mine.find((w) => w.kind === 'thesis_check')
    return {
      ...p,
      fromPeak: recheck?.value ?? null,
      flags: mine.map((w) => (w.kind === 'thesis_check' ? 'Re-check' : 'Over limit')),
    }
  })
}

const TREND: Record<string, string> = { up: 'Up', down: 'Down', sideways: 'Sideways' }

function HoldingsTable({ risk, scores }: { risk: Risk; scores?: Scored[] }) {
  const byIsin = new Map(scores?.map((s) => [s.isin, s]) ?? [])
  const [sort, setSort] = useState<{ by: Column; desc: boolean }>({ by: 'value', desc: true })
  const sorted = useMemo(() => {
    const all = rows(risk)
    const key = (r: Row) => (sort.by === 'name' || sort.by === 'sector'
      ? r[sort.by].toLowerCase() : Number(r[sort.by] ?? -Infinity))
    return all.sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0) * (sort.desc ? -1 : 1))
  }, [risk, sort])

  return (
    <table>
      <thead>
        <tr>
          {COLUMNS.map((c) => (
            <th key={c.id} className={c.numeric ? 'num' : undefined}
              aria-sort={sort.by === c.id ? (sort.desc ? 'descending' : 'ascending') : undefined}>
              <button onClick={() => setSort({ by: c.id, desc: sort.by === c.id ? !sort.desc : c.numeric })}>{c.label}</button>
            </th>
          ))}
          <th className="num">Score</th>
          <th>Trend</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {sorted.map((r) => (
          <tr key={r.isin}>
            <td>{r.name}<span className="isin">{r.isin}</span></td>
            <td className="muted">{r.sector}</td>
            <td className="num">{r.quantity}</td>
            <td className="num">{r.value == null ? <span className="muted">no price</span> : eur(r.value)}</td>
            <td className="num">{pct(r.weight)}</td>
            <td className={`num ${r.fromPeak ? 'neg' : 'muted'}`}>{r.fromPeak ? pct(r.fromPeak) : '–'}</td>
            <td className="num">{(() => {
              const s = byIsin.get(r.isin)
              if (!s) return <span className="muted">–</span>
              return <a href={`#analyze/${r.isin}`} className={s.gate === 'fail' ? 'neg' : undefined}>
                {s.gate === 'not_enough_data' ? 'n/a' : `${s.total}/30`}</a>
            })()}</td>
            <td className={byIsin.get(r.isin)?.trend === 'down' ? 'neg' : byIsin.get(r.isin)?.trend === 'up' ? 'pos' : 'muted'}>
              {TREND[byIsin.get(r.isin)?.trend ?? ''] ?? '–'}
            </td>
            <td>{r.flags.map((f) => <span key={f} className={`tag ${f === 'Over limit' ? 'limit' : ''}`}>{f}</span>)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Sectors({ risk }: { risk: Risk }) {
  const limit = Number(risk.warnings.find((w) => w.kind === 'sector_limit')?.limit ?? 35)
  const top = Math.max(...risk.sectors.map((s) => Number(s.weight)), limit)
  return (
    <table>
      <thead><tr><th>Sector</th><th className="num">Weight</th><th style={{ width: '45%' }}>Share, against your {pct(String(limit))} line</th></tr></thead>
      <tbody>
        {risk.sectors.map((s) => {
          const over = s.sector !== 'Diversified (ETFs)' && Number(s.weight) > limit
          return (
            <tr key={s.sector}>
              <td>{s.sector}</td>
              <td className={`num ${over ? 'neg' : ''}`}>{pct(s.weight)}</td>
              <td>
                <div style={{ position: 'relative' }}>
                  <div className={`bar ${over ? 'over' : ''}`} style={{ width: `${(Number(s.weight) / top) * 100}%` }} />
                  <div aria-hidden style={{ position: 'absolute', top: -4, bottom: -4, left: `${(limit / top) * 100}%`, borderLeft: '1px dashed var(--ink-2)' }} />
                </div>
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

export default function Holdings() {
  const risk = useLoad(api.risk)
  const scores = useLoad(api.scores)
  return (
    <State of={risk} what="your holdings">
      {(data) => (
        <>
          <section style={{ marginTop: 0 }}>
            <div className="section-head">
              <h2>Holdings</h2>
              <span className="count">{data.positions.length} positions · {eur(data.total_value)}</span>
            </div>
            <p className="note">ETFs are exempt from the single-stock limit because they are already spread out. "From peak" shows only for holdings past your re-check line.</p>
            <HoldingsTable risk={data} scores={scores.data} />
          </section>
          <section>
            <div className="section-head"><h2>Sectors</h2><span className="count">by value</span></div>
            <p className="note">Sector ETFs count as diversified for now, so real exposure to one theme can be higher than shown.</p>
            <Sectors risk={data} />
          </section>
        </>
      )}
    </State>
  )
}
