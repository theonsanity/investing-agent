import { useState } from 'react'
import { api, ZONE_LABELS, type TradeCheck } from '../api'
import { eur, pct } from '../format'
import { Findings } from './Today'

const VERDICT = {
  PASS: { icon: '🟢', text: 'Pass: no rule is broken or worsened.' },
  WARN: { icon: '🟡', text: 'Warn: allowed, but read what fired first.' },
  BLOCK: { icon: '🔴', text: 'Block: this trade breaks a rule. Don’t place it.' },
} as const

function Result({ r }: { r: TradeCheck }) {
  const v = VERDICT[r.verdict]
  return (
    <>
      <article className={`verdict verdict-${r.verdict.toLowerCase()}`}>
        <h2 className="headline">{v.icon} {r.verdict}</h2>
        <p className="deck">
          {r.side === 'buy' ? `Buy ${eur(r.size)} of ${r.ticker}` : `Sell ${r.size} share${r.size === '1' ? '' : 's'} of ${r.ticker}`}. {v.text}
        </p>
      </article>
      <section>
        <div className="section-head"><h2>After the trade</h2><span className="count">{r.priced_at}</span></div>
        <p className="note">
          The portfolio as it would be after this trade. "Largest that passes" is the biggest size with no warning or
          breach; "none" means even a small one fires a rule. The role sets the position's largest size; the valuation
          signal says whether the price is a good one to add at.
        </p>
        <div className="figures wide">
          <dl>
            <div><dt>{r.ticker} would be</dt><dd>{eur(r.position_value)}<span className="sub">{pct(r.weight)} of the portfolio</span></dd></div>
            <div><dt>Role</dt><dd>{r.role_label ?? '–'}</dd></div>
            <div><dt>Valuation signal</dt><dd>{r.signal ? ZONE_LABELS[r.signal] : '–'}{r.falling ? <span className="sub neg">trend falling</span> : null}</dd></div>
            <div><dt>Theme</dt><dd>{r.theme ?? '–'}<span className="sub">{r.theme_pct ? `${pct(r.theme_pct)} of the portfolio` : 'not mapped'}</span></dd></div>
            <div>
              <dt>Largest {r.side === 'buy' ? 'buy' : 'sale'} that passes</dt>
              <dd>{r.max_pass == null ? 'none' : r.side === 'buy' ? eur(r.max_pass) : `${r.max_pass} shares`}</dd>
            </div>
            {r.sale ? (
              <div><dt>{Number(r.sale.tax_due) < 0 ? 'Tax saved by this sale' : 'Tax on this sale'}</dt><dd>{eur(String(Math.abs(Number(r.sale.tax_due))), true)}<span className="sub">gain {eur(r.sale.gain, true)} · you keep {eur(r.sale.net_proceeds, true)}</span></dd></div>
            ) : null}
          </dl>
        </div>
      </section>
      <section>
        <div className="section-head"><h2>Rules that fired</h2><span className="count">{r.fired.length}</span></div>
        <p className="note">Only rules this trade breaks or makes worse. Something already broken that the trade doesn't touch is not listed here; see Today.</p>
        <Findings items={r.fired} empty="None." />
        <p className="note">{r.footer}</p>
      </section>
    </>
  )
}

export default function Check() {
  const [side, setSide] = useState<'buy' | 'sell'>('buy')
  const [ticker, setTicker] = useState('')
  const [size, setSize] = useState('')
  const [result, setResult] = useState<TradeCheck>()
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState(false)

  const run = async (event: React.FormEvent) => {
    event.preventDefault()
    setBusy(true); setError(undefined)
    try { setResult(await api.check(side, ticker.trim(), size.replace(',', '.'))) }
    catch (e) { setError((e as Error).message); setResult(undefined) }
    finally { setBusy(false) }
  }

  return (
    <>
      <section style={{ marginTop: 0 }}>
        <div className="section-head"><h2>Check a trade</h2></div>
        <p className="note">
          Before you place an order in Scalable. The check runs all 12 rules on the portfolio as it would be after
          the trade, at the latest prices.
        </p>
        <p className="note legend">
          🟢 PASS: no rule broken or made worse · 🟡 WARN: allowed, but read why first · 🔴 BLOCK: it breaks a rule,
          don't place it. Buys are in euros, sales in shares.
        </p>
        <form className="form-row" onSubmit={run}>
          <label className="field">Side
            <select value={side} onChange={(e) => setSide(e.target.value as 'buy' | 'sell')}>
              <option value="buy">Buy</option>
              <option value="sell">Sell</option>
            </select>
          </label>
          <label className="field">Ticker
            <input value={ticker} onChange={(e) => setTicker(e.target.value)} placeholder="MELI" required style={{ width: 120 }} />
          </label>
          <label className="field">{side === 'buy' ? 'Amount (€)' : 'Shares'}
            <input inputMode="decimal" value={size} onChange={(e) => setSize(e.target.value)} required style={{ width: 120 }} />
          </label>
          <button className="button" disabled={busy}>{busy ? 'Checking…' : 'Check'}</button>
        </form>
        {error ? <p className="state error">{error}</p> : null}
      </section>
      {result ? <Result r={result} /> : null}
    </>
  )
}
