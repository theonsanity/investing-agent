import { useEffect, useState } from 'react'
import { api, ROLE_LABELS, type Finding, type Opportunity, type Review, type Share } from '../api'
import { eur, pct, tone } from '../format'
import { State } from '../State'
import { useLoad } from '../useLoad'
import { SwsReminder } from './Ideas'

const ICON = { BREACH: '🔴', WARN: '🟡', OK: '🟢' } as const

function measured(f: Finding) {
  if (f.measured == null) return '–'
  if (f.unit === 'EUR') return eur(f.measured)
  if (f.unit === 'count') return f.measured
  return pct(f.measured)
}

function threshold(f: Finding) {
  if (f.threshold == null) return '–'
  if (f.unit === 'EUR') return eur(f.threshold)
  if (f.unit === 'count') return f.threshold
  return pct(f.threshold)
}

const LEVEL = {
  strong: { icon: '🟢🟢', label: 'Strong opportunity' },
  buy: { icon: '🟢', label: 'Buy zone' },
  wait: { icon: '⏳', label: 'Cheap, but wait' },
} as const

function OpportunityRow({ o }: { o: Opportunity }) {
  const [first, ...rest] = o.reasons
  return (
    <tr>
      <td className="nowrap"><span aria-hidden>{LEVEL[o.level].icon}</span> {LEVEL[o.level].label}</td>
      <td>
        {o.held ? <><strong>{o.key}</strong> <span className="muted">{o.name !== o.key ? o.name : ''}</span></>
          : <a href={`#analyze/${o.isin}`}><strong>{o.name}</strong></a>}
      </td>
      <td className="num pos"><strong>{pct(o.discount_pct)}</strong></td>
      <td>{first}{rest.length ? <span className="muted"> · {rest.join(' · ')}</span> : null}</td>
      <td className="nowrap">{o.held
        ? <>{pct(o.weight_pct)}{o.role ? <span className="muted"> · {ROLE_LABELS[o.role] ?? o.role}</span> : null}</>
        : <span className="muted">watchlist</span>}</td>
    </tr>
  )
}

function Opportunities() {
  const found = useLoad(api.opportunities)
  return (
    <section>
      <div className="section-head">
        <h2>🟢 Opportunities</h2>
        <span className="count">{found.data ? `${found.data.rows.filter((o) => o.level !== 'wait').length} to consider · ${found.data.rows.filter((o) => o.level === 'wait').length} to wait on` : ''}</span>
      </div>
      <p className="note">
        Stocks you hold or watch that trade well below fair value (your SWS numbers, else the analysts' target).
        🟢🟢 <strong>strong</strong>: {found.data?.strong_discount ?? '40'}% or more below, a score of 18/30 or more, a
        trend that isn't falling and no rule against adding · 🟢 <strong>buy zone</strong>: {found.data?.buy_zone_discount ?? '20'}%
        or more below with nothing against it · ⏳ <strong>wait</strong>: cheap, but the trend is falling, the score fails,
        or a rule says no new money for now. You get an email when a stock enters a level or moves up one. A valuation
        signal, not a buy order: run it through <a href="#check">Check a trade</a> first.
      </p>
      <State of={found} what="the opportunities">
        {(data) => data.rows.length === 0 ? <p className="state">No holding or watched stock is in the buy zone right now.</p> : (
          <table>
            <thead><tr><th>Level</th><th>Stock</th><th className="num">Below fair value</th><th>Why</th><th>Your stake</th></tr></thead>
            <tbody>{data.rows.map((o) => <OpportunityRow key={o.isin} o={o} />)}</tbody>
          </table>
        )}
      </State>
    </section>
  )
}

export function Findings({ items, empty }: { items: Finding[]; empty: string }) {
  if (!items.length) return <p className="state">{empty}</p>
  return (
    <table>
      <thead>
        <tr><th>Rule</th><th>What</th><th className="num">Measured</th><th className="num">Line</th><th>What to do</th></tr>
      </thead>
      <tbody>
        {items.map((f) => (
          <tr key={`${f.rule}:${f.subject}`}>
            <td className="nowrap"><span title={f.status}>{ICON[f.status]}</span> <a href={`#rules/${f.rule}`} title="What this rule means">{f.rule}</a> <span className="muted">{f.name}</span></td>
            <td className="nowrap">{f.subject}{f.new ? <> <span className="tag">New</span></> : null}</td>
            <td className={`num ${f.status === 'BREACH' ? 'neg' : ''}`}>{measured(f)}</td>
            <td className="num muted">{threshold(f)}</td>
            <td>
              {f.message}
              {f.options?.length ? (
                <ul className="options">{f.options.map((o) => <li key={o}>{o}</li>)}</ul>
              ) : null}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Exposure({ title, rows, warn, breach, note }: {
  title: string; rows: Share[]; warn: number; breach: number; note?: string
}) {
  const shown = rows.slice(0, 8)
  const top = Math.max(breach, ...shown.map((r) => Number(r.pct)))
  return (
    <div>
      <h3 className="minor">{title}</h3>
      {note ? <p className="note">{note}</p> : null}
      <table>
        <tbody>
          {shown.map((r) => {
            const n = Number(r.pct)
            const level = n > breach ? 'over' : n > warn ? 'near' : ''
            return (
              <tr key={r.name}>
                <td>{r.name}</td>
                <td className={`num ${n > breach ? 'neg' : ''}`}>{pct(r.pct)}</td>
                <td style={{ width: '45%' }}>
                  <div style={{ position: 'relative' }}>
                    <div className={`bar ${level}`} style={{ width: `${(n / top) * 100}%` }} />
                    <div aria-hidden className="cap" style={{ left: `${(breach / top) * 100}%` }} />
                  </div>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

const ruleFromHash = () => (window.location.hash.slice(1).split('/')[1] ?? '').toUpperCase()

function Body({ data }: { data: Review }) {
  const performance = useLoad(api.performance)
  const [rule, setRule] = useState(ruleFromHash)
  useEffect(() => {
    const onHash = () => setRule(ruleFromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])
  const shown = rule ? data.findings.filter((f) => f.rule === rule) : data.findings
  const breaches = shown.filter((f) => f.status === 'BREACH')
  const warnings = shown.filter((f) => f.status === 'WARN')
  const t = (key: string) => {
    const caps: Record<string, [number, number]> = { theme: [30, 35], sub: [12, 15], country: [10, 12] }
    return caps[key]
  }
  const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : word.endsWith('h') ? 'es' : 's'}`
  const headline = breaches.length
    ? `${plural(breaches.length, 'breach')}${warnings.length ? `, ${plural(warnings.length, 'warning')}` : ''}`
    : warnings.length ? `No rule broken, ${plural(warnings.length, 'warning')}` : 'All 12 rules hold'
  const perf = performance.data
  const gap = perf?.benchmark.value != null ? Number(perf.value) - Number(perf.benchmark.value) : null

  return (
    <>
      <article className="lead">
        <div>
          <h2 className="headline">{headline}</h2>
          <p className="deck">
            {breaches.length
              ? 'Each red line below says what the rule asks you to do. Nothing new goes into a broken position, theme or country.'
              : 'Check a trade before you place it in Scalable.'}
            {data.brake_since ? ` The drawdown brake is on since ${data.brake_since}: new money only into ETFs and Deep Value.` : ''}
          </p>
        </div>
        <aside className="figures">
          <dl>
            <div><dt>Portfolio</dt><dd>{eur(data.total)}<span className="sub">stocks and ETFs, shares × latest price</span></dd></div>
            <div><dt>Below its peak</dt><dd className={tone(data.drawdown)}>{pct(data.drawdown)}<span className="sub">{`stocks plus ${eur(data.cash)} cash (${data.cash_entered ? `entered ${data.cash_entered.on}, plus trades since` : 'estimated from the export'}); deposits don't count; brake at −15%`}</span></dd></div>
            <div>
              <dt>Against the MSCI World ETF</dt>
              <dd className={gap == null ? 'muted' : gap < 0 ? 'neg' : 'pos'}>
                {gap == null ? '–' : `${gap < 0 ? '−' : '+'}${eur(String(Math.abs(gap)))}`}
                <span className="sub">stocks plus cash, against the same deposits on the same days</span>
              </dd>
            </div>
            <div>
              <dt>Moved out</dt>
              <dd className="muted">
                {eur(data.moved_out.transferred)}
                <span className="sub">
                  {`net to your other Scalable account, plus ${eur(data.moved_out.withdrawn)} withdrawn to your bank; not counted above`}
                </span>
              </dd>
            </div>
          </dl>
          <p className="note">Prices: {data.priced_at ?? 'none yet'}.</p>
        </aside>
      </article>

      {rule ? (
        <p className="filter-note">
          Showing rule <strong>{rule}</strong> only. <a href={`#rules/${rule}`}>What it means</a> · <a href="#today">Show all rules</a>
        </p>
      ) : null}
      <section>
        <div className="section-head"><h2>🔴 Breaches</h2><span className="count">{breaches.length}</span></div>
        <p className="note">
          A rule is broken. "What to do" says what the rule asks; nothing new goes into it until it's fixed. The → lines
          under it are options your own rules point to, with the amounts worked out — you decide, nothing is traded
          for you, and it isn't financial advice.
          "Measured" is today's number and "Line" the threshold it crossed. "New" means you haven't had an email about
          it yet. Click a rule ID to read what the rule means.
        </p>
        <Findings items={breaches} empty="No rule is broken." />
      </section>
      <section>
        <div className="section-head"><h2>🟡 Warnings</h2><span className="count">{warnings.length}</span></div>
        <p className="note">Close to a line, or a past trade that broke your discipline, or data the rule needs is missing. Allowed, but don't add more money to it for now.</p>
        <Findings items={warnings} empty="Nothing to watch." />
      </section>
      {rule ? null : <Opportunities />}

      <section>
        <div className="section-head"><h2>Allocation by role</h2><span className="count">outside its range flagged</span></div>
        <p className="note">How the portfolio splits across roles (each stock's role is on Holdings) against the range each role should have. "Under" means room to add there; "Over" means new money should go elsewhere. Unclassified are stocks without enough company data for a role.</p>
        <table>
          <thead><tr><th>Role</th><th className="num">Value</th><th className="num">Share</th><th className="num">Range</th><th /></tr></thead>
          <tbody>
            {data.allocation.map((a) => (
              <tr key={a.role}>
                <td>{a.label}</td>
                <td className="num">{eur(a.value)}</td>
                <td className="num">{pct(a.pct)}</td>
                <td className="num muted">{a.min_pct == null && a.max_pct == null ? '–'
                  : a.min_pct == null ? `up to ${pct(a.max_pct)}` : `${pct(a.min_pct)}–${pct(a.max_pct)}`}</td>
                <td>{a.drift ? <span className="tag">{a.min_pct != null && Number(a.pct) < Number(a.min_pct) ? 'Under' : 'Over'}</span> : null}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section>
        <div className="section-head"><h2>Exposure</h2><span className="count">dashed line: the cap</span></div>
        <p className="note">How much of the portfolio sits in one theme, sub-theme or country, because these tend to fall together. A black bar is fine, yellow is near the cap (warning), red is over it (breach).</p>
        <div className="cols-3">
          <Exposure title="Themes (R5)" rows={data.themes} warn={t('theme')[0]} breach={t('theme')[1]} note="ETFs count by their look-through weights." />
          <Exposure title="Sub-themes (R6)" rows={data.subthemes} warn={t('sub')[0]} breach={t('sub')[1]} />
          <Exposure title="Countries (R7)" rows={data.countries.filter((c) => c.name !== 'US')} warn={t('country')[0]} breach={t('country')[1]} note="The US is not capped." />
        </div>
      </section>

      {data.stale_sws.length ? (
        <section>
          <div className="section-head"><h2>Stale SWS numbers</h2><span className="count">older than 45 days</span></div>
          <p className="note">{data.stale_sws.join(', ')}. <a href="#inputs">Update them on Inputs.</a></p>
        </section>
      ) : null}

      <footer className="page-foot">
        <p>ETF look-through weights (estimates, edit on Inputs): {Object.entries(data.lookthrough).map(([etf, w]) =>
          `${etf} ${Object.entries(w).map(([k, v]) => `${k} ${Math.round(Number(v) * 100)}%`).join(', ')}`).join(' · ') || 'none'}.</p>
        <p>{data.footer}</p>
      </footer>
    </>
  )
}

export default function Today() {
  const review = useLoad(api.review)
  const sws = useLoad(api.swsWatchlist)
  return (
    <>
      {sws.data ? <SwsReminder state={sws.data} /> : null}
      <State of={review} what="the rules">{(data) => <Body data={data} />}</State>
    </>
  )
}
