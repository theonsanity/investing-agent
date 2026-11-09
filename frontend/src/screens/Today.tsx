import { useEffect, useState } from 'react'
import { api, type Finding, type Review, type Share } from '../api'
import { eur, pct, tone } from '../format'
import { State } from '../State'
import { useLoad } from '../useLoad'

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
            <td>{f.message}</td>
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
            <div><dt>Portfolio</dt><dd>{eur(data.total)}</dd></div>
            <div><dt>Below its peak</dt><dd className={tone(data.drawdown)}>{pct(data.drawdown)}</dd></div>
            <div>
              <dt>Against the MSCI World ETF</dt>
              <dd className={gap == null ? 'muted' : gap < 0 ? 'neg' : 'pos'}>
                {gap == null ? '–' : `${gap < 0 ? '−' : '+'}${eur(String(Math.abs(gap)))}`}
                <span className="sub">same deposits, same days</span>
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
        <Findings items={breaches} empty="No rule is broken." />
      </section>
      <section>
        <div className="section-head"><h2>🟡 Warnings</h2><span className="count">{warnings.length}</span></div>
        <Findings items={warnings} empty="Nothing to watch." />
      </section>

      <section>
        <div className="section-head"><h2>Allocation against target</h2><span className="count">drift over ±3 points flagged</span></div>
        <table>
          <thead><tr><th>Bucket</th><th className="num">Value</th><th className="num">Share</th><th className="num">Target</th><th /></tr></thead>
          <tbody>
            {data.allocation.map((a) => (
              <tr key={a.bucket}>
                <td>{a.label}</td>
                <td className="num">{eur(a.value)}</td>
                <td className="num">{pct(a.pct)}</td>
                <td className="num muted">{a.target_pct == null ? '–' : pct(a.target_pct)}</td>
                <td>{a.drift ? <span className="tag">Drift</span> : null}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section>
        <div className="section-head"><h2>Exposure</h2><span className="count">dashed line: the cap</span></div>
        <div className="cols-3">
          <Exposure title="Themes (R5)" rows={data.themes} warn={t('theme')[0]} breach={t('theme')[1]} note="ETFs count by their look-through weights." />
          <Exposure title="Sub-themes (R6)" rows={data.subthemes} warn={t('sub')[0]} breach={t('sub')[1]} />
          <Exposure title="Countries (R7)" rows={data.countries.filter((c) => c.name !== 'US')} warn={t('country')[0]} breach={t('country')[1]} note="The US is not capped." />
        </div>
      </section>

      {data.mismatches.length ? (
        <section>
          <div className="section-head"><h2>Re-tag in Scalable</h2><span className="count">{data.mismatches.length}</span></div>
          <table>
            <thead><tr><th>Stock</th><th>Tagged in Scalable</th><th>Rules say</th></tr></thead>
            <tbody>
              {data.mismatches.map((m) => (
                <tr key={m.ticker}><td>{m.ticker}</td><td className="muted">{m.tag}</td><td>{m.computed}</td></tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}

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
  return <State of={review} what="the rules">{(data) => <Body data={data} />}</State>
}
