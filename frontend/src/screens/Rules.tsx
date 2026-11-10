import { useEffect } from 'react'
import { api, type Rule } from '../api'
import { State } from '../State'
import { useLoad } from '../useLoad'

const ICON = { BREACH: '🔴', WARN: '🟡', OK: '🟢' } as const

function Card({ r, picked }: { r: Rule; picked: boolean }) {
  const count = r.breaches + r.warnings
  return (
    <article id={r.rule} className={`rule-card rule-${r.status.toLowerCase()} ${picked ? 'picked' : ''}`}>
      <header>
        <h3><span aria-hidden>{ICON[r.status]}</span> {r.rule} · {r.name}</h3>
        {count ? (
          <a className="button" href={`#today/${r.rule}`}>
            {[r.breaches ? `${r.breaches} breach${r.breaches > 1 ? 'es' : ''}` : '',
              r.warnings ? `${r.warnings} warning${r.warnings > 1 ? 's' : ''}` : ''].filter(Boolean).join(', ')} →
          </a>
        ) : <span className="muted">{r.trade_only ? 'Checked on each trade' : 'Holds'}</span>}
      </header>
      <p>{r.explanation}</p>
    </article>
  )
}

export default function Rules() {
  const rules = useLoad(api.rules)
  const picked = (window.location.hash.slice(1).split('/')[1] ?? '').toUpperCase()
  useEffect(() => {
    if (picked && rules.data) document.getElementById(picked)?.scrollIntoView({ block: 'center' })
  }, [picked, rules.data])
  return (
    <section style={{ marginTop: 0 }}>
      <div className="section-head"><h2>The 12 rules</h2><span className="count">thresholds from rules.yaml</span></div>
      <p className="note">
        What each rule asks and where your portfolio stands. Open a rule's findings to see every position, theme or
        trade it flags. Rules R9–R11 are also checked on each trade in Check a trade.
      </p>
      <p className="note legend">
        🟢 the rule holds · 🟡 it has warnings (close to its line, or data missing) · 🔴 it has breaches (the rule asks
        you to act). The numbers in each explanation are today's thresholds; they change only when rules.yaml does.
      </p>
      <State of={rules} what="the rules">
        {(rows) => <div className="rule-grid">{rows.map((r) => <Card key={r.rule} r={r} picked={r.rule === picked} />)}</div>}
      </State>
    </section>
  )
}
