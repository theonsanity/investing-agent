import { useMemo, useState } from 'react'
import { api, ROLE_LABELS, STOCK_ROLES, ZONE_LABELS, type Review, type ReviewPosition, type Role } from '../api'
import { eur, pct, tone } from '../format'
import { State } from '../State'
import { useLoad } from '../useLoad'
import { opinionText } from './SecondOpinion'

type Column = 'ticker' | 'role' | 'signal' | 'theme' | 'value' | 'weight' | 'return_pct'
const COLUMNS: { id: Column; label: string; numeric: boolean }[] = [
  { id: 'ticker', label: 'Position', numeric: false },
  { id: 'role', label: 'Role', numeric: false },
  { id: 'signal', label: 'Valuation signal', numeric: false },
  { id: 'theme', label: 'Theme · country', numeric: false },
  { id: 'value', label: 'Value', numeric: true },
  { id: 'weight', label: 'Weight', numeric: true },
  { id: 'return_pct', label: 'Against cost', numeric: true },
]
const STATUS = { BREACH: '🔴', WARN: '🟡', OK: '🟢' } as const
const ZONE_ORDER = { buy_zone: 0, fair: 1, expensive: 2, unknown: 3 } as const

function RoleCell({ p, onChange }: { p: ReviewPosition; onChange: () => void }) {
  const [busy, setBusy] = useState(false)
  if (p.etf) return <span className="muted">ETF</span>
  const set = async (value: string) => {
    setBusy(true)
    try { await api.setRole(p.ticker, (value || null) as Role | null); onChange() } finally { setBusy(false) }
  }
  return (
    <>
      <select value={p.overridden ? p.role ?? '' : ''} disabled={busy} aria-label={`Role of ${p.ticker}`}
        onChange={(e) => set(e.target.value)}>
        <option value="">{p.role ? `${ROLE_LABELS[p.role]} (data)` : 'No data'}</option>
        {STOCK_ROLES.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]} (mine)</option>)}
      </select>
      {p.proposed_role && p.proposed_role !== p.role
        ? <span className="isin" title="The latest scores point to this role. It takes over after 4 weekly scorings in a row, unless you set the role yourself.">
          data says {ROLE_LABELS[p.proposed_role]}</span> : null}
    </>
  )
}

function SignalCell({ p }: { p: ReviewPosition }) {
  const s = p.signal
  if (!s) return <span className="muted">–</span>
  const discount = s.discount_pct == null ? '' : Number(s.discount_pct) >= 0
    ? `${pct(s.discount_pct)} below fair value` : `${pct(String(-Number(s.discount_pct)))} above fair value`
  const both = opinionText(p)
  return (
    <span title={`${discount}${s.source === 'Yahoo' ? ' (analysts’ target; upload an SWS export on Inputs to use SWS)' : s.source === 'SWS' ? ' (SWS fair value)' : ''}${both ? `\n\n${both}` : ''}`}>
      {ZONE_LABELS[s.zone]}
      {s.falling ? <span className="neg"> ↘ falling</span> : null}
      {s.source === 'Yahoo' ? <span className="isin">est.</span> : null}
      {p.disagree ? <span className="neg" title="SWS and the analysts are 25 points or more apart on the price"> ⚠</span> : null}
    </span>
  )
}

function reasons(data: Review, ticker: string): string {
  const mine = data.findings.filter((f) => f.subject === ticker)
  if (!mine.length) return 'No rule flags this position'
  return mine.map((f) => [`${f.status === 'BREACH' ? 'Breach' : 'Warning'} ${f.rule} ${f.name}: ${f.message}`, ...(f.options ?? []).map((o) => `  → ${o}`)].join('\n')).join('\n')
}

function Table({ data, reload }: { data: Review; reload: () => void }) {
  const [sort, setSort] = useState<{ by: Column; desc: boolean }>({ by: 'value', desc: true })
  const rows = useMemo(() => {
    const key = (p: ReviewPosition): string | number => {
      if (sort.by === 'signal') return p.signal ? ZONE_ORDER[p.signal.zone] : 9
      if (sort.by === 'role') return p.role ?? 'zz'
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
        </tr>
      </thead>
      <tbody>
        {rows.map((p) => (
          <tr key={p.ticker}>
            <td title={reasons(data, p.ticker)}>
              {p.status === 'OK' ? STATUS.OK : <a href="#today" className="plain">{STATUS[p.status]}</a>}
            </td>
            <td>
              <strong>{p.ticker}</strong> <span className="muted">{p.name !== p.ticker ? p.name : ''}</span>
              {p.isins.length > 1 ? <span className="isin">{p.isins.length} listings</span> : null}
            </td>
            <td className="nowrap"><RoleCell p={p} onChange={reload} /></td>
            <td className="nowrap"><SignalCell p={p} /></td>
            <td className="muted">{p.etf ? 'ETF' : p.theme ? `${p.theme} / ${p.sub} · ${p.country}` : '–'}</td>
            <td className="num">{p.value == null ? <span className="muted">no price</span> : eur(p.value)}</td>
            <td className="num">{pct(p.weight)}</td>
            <td className={`num ${tone(p.return_pct) ?? ''}`}>{pct(p.return_pct, true)}</td>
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
            <strong>Role</strong> is what kind of company it is, decided from its score and earnings history; it sets the
            position's largest size and only changes after 4 weekly scorings agree. Pick a role to set it yourself.
            The <strong>valuation signal</strong> says whether now is a time to add: the discount to fair value (your SWS
            numbers, else the analysts' target, marked est.) and whether the price trend is falling.
          </p>
          <p className="note legend">
            The circle is the position's rule status: 🟢 no rule flags it · 🟡 a warning (allowed, but no new money for
            now) · 🔴 a breach (the rule asks you to act). Hover a circle for the reason, or open Today for all of them.
            It counts rules about the stock itself (size, cost, trades); theme and country caps show on Today.
            <br />"Against cost" is today's value against what you paid on average, fees included. "est." means the
            number comes from Yahoo (analysts' target), not SWS. ⚠ means SWS and the analysts are 25 points or more
            apart on the price; hover the signal to see both.
          </p>
          <Table data={data} reload={review.reload} />
        </section>
      )}
    </State>
  )
}
