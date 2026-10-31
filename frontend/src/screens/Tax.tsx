import { useState } from 'react'
import { api, type YearTax } from '../api'
import { eur, tone } from '../format'
import { useLoad } from '../useLoad'
import { State } from '../State'

const THIS_YEAR = new Date().getFullYear()
const YEARS = Array.from({ length: THIS_YEAR - 2021 }, (_, i) => THIS_YEAR - i)

const LINES: { key: keyof YearTax; label: string; hint: string }[] = [
  { key: 'capital_income', label: 'Capital income', hint: 'after the 30% Teilfreistellung on equity ETFs (Anlage KAP line 7)' },
  { key: 'stock_gains', label: 'of which stock sale gains', hint: 'net of stock losses this year (line 8)' },
  { key: 'allowance_used', label: 'Sparerpauschbetrag used', hint: 'your tax-free allowance' },
  { key: 'taxable', label: 'Taxable', hint: 'after losses carried in and the allowance' },
  { key: 'tax_due', label: 'Tax (25% KapESt + 5.5% Soli)', hint: 'no church tax' },
  { key: 'stock_losses_carried', label: 'Aktienverlusttopf at year end', hint: 'stock losses, only usable against stock gains' },
  { key: 'general_losses_carried', label: 'General loss pot at year end', hint: 'other losses, usable against all income' },
]

function YearTable({ year }: { year: number }) {
  const tax = useLoad(() => api.tax(year))
  return (
    <State of={tax} what={`tax for ${year}`}>
      {(data) => (
        <table>
          <tbody>
            {LINES.map((l) => (
              <tr key={l.key}>
                <td>{l.label} <span className="isin">{l.hint}</span></td>
                <td className="num" style={{ fontWeight: l.key === 'tax_due' ? 600 : undefined }}>{eur(data[l.key], true)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </State>
  )
}

function Sales({ year }: { year: number }) {
  const sales = useLoad(() => api.sales(year))
  return (
    <State of={sales} what={`sales in ${year}`}>
      {(data) => data.length ? (
        <table>
          <thead>
            <tr>
              <th>Date</th><th>Holding</th><th className="num">Shares</th><th className="num">Proceeds</th>
              <th className="num">Gain</th><th className="num">Taxable after Teilfreistellung</th>
            </tr>
          </thead>
          <tbody>
            {data.slice().reverse().map((s, i) => (
              <tr key={`${s.on}-${s.isin}-${i}`}>
                <td className="muted" style={{ whiteSpace: 'nowrap' }}>{s.on}</td>
                <td>{s.name}</td>
                <td className="num">{s.quantity}</td>
                <td className="num">{eur(s.proceeds, true)}</td>
                <td className={`num ${tone(s.gain) ?? ''}`}>{eur(s.gain, true)}</td>
                <td className="num">{eur(s.taxable_gain, true)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <p className="state">No sales in {year}.</p>}
    </State>
  )
}

export default function Tax() {
  const [year, setYear] = useState(THIS_YEAR)
  return (
    <section style={{ marginTop: 0 }}>
      <div className="section-head">
        <h2>Tax</h2>
        <label className="field" style={{ gridAutoFlow: 'column', alignItems: 'baseline', gap: 10 }}>
          Year
          <select value={year} onChange={(e) => setYear(Number(e.target.value))}>
            {YEARS.map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
        </label>
      </div>
      <p className="note">Worked out from your imported trades, first in first out, the way your bank does it. Compare with your bank's Steuerbescheinigung; small cent differences are normal because banks tax each sale separately.</p>
      <YearTable key={year} year={year} />
      <section>
        <div className="section-head"><h2>Sales behind the gains</h2><span className="count">newest first</span></div>
        <Sales key={year} year={year} />
      </section>
    </section>
  )
}
