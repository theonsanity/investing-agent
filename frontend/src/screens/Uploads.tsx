import { useState } from 'react'
import { api, type ImportResult, type Settings } from '../api'
import { State } from '../State'
import { useLoad } from '../useLoad'

function Upload() {
  const [result, setResult] = useState<ImportResult>()
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState(false)
  const [over, setOver] = useState(false)

  const send = async (file?: File) => {
    if (!file) return
    setBusy(true); setError(undefined); setResult(undefined)
    try { setResult(await api.upload(file)) }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  return (
    <section style={{ marginTop: 0 }}>
      <div className="section-head"><h2>Upload a Scalable export</h2></div>
      <p className="note">In the Scalable app, export your broker transactions as CSV. Upload the whole history each time; trades you already uploaded are skipped.</p>
      <div className={`drop ${over ? 'over' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true) }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); send(e.dataTransfer.files[0]) }}>
        <span>Drop the CSV file here, or</span>
        <label className="button">
          {busy ? 'Uploading…' : 'Choose a file'}
          <input type="file" accept=".csv,text/csv" hidden disabled={busy} onChange={(e) => send(e.target.files?.[0])} />
        </label>
      </div>
      {error ? <p className="state error">{error}</p> : null}
      {result ? (
        <table style={{ marginTop: 16 }}>
          <tbody>
            <tr><td>New trades and bookings</td><td className="num">{result.new}</td></tr>
            <tr><td>Already uploaded, skipped</td><td className="num">{result.duplicates}</td></tr>
            <tr><td>Cancelled or rejected orders, ignored</td><td className="num">{result.ignored}</td></tr>
            <tr><td>Rows that could not be read</td><td className={`num ${result.rejected.length ? 'neg' : ''}`}>{result.rejected.length}</td></tr>
            {result.rejected.map((r) => <tr key={r.line}><td className="neg" colSpan={2}>Line {r.line}: {r.reason}</td></tr>)}
            {Object.entries(result.unknown_types).map(([type, n]) => (
              <tr key={type}><td className="neg" colSpan={2}>{n} rows of type "{type}" were stored but are not counted in holdings or tax yet.</td></tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </section>
  )
}

const FIELDS: { key: keyof Settings; label: string; unit: string }[] = [
  { key: 'sparerpauschbetrag', label: 'Sparerpauschbetrag', unit: '€ a year' },
  { key: 'position_limit', label: 'Single stock limit', unit: '% of portfolio' },
  { key: 'sector_limit', label: 'Sector limit', unit: '% of portfolio' },
  { key: 'thesis_check', label: 'Re-check a stock below its peak by', unit: '%' },
  { key: 'drawdown_warning', label: 'Warn when the portfolio is below its peak by', unit: '%' },
  { key: 'drawdown_limit', label: 'Defensive mode below its peak by', unit: '%' },
  { key: 'alert_step', label: 'Price alert every', unit: '%' },
  { key: 'trade_fee', label: 'Fee per trade, in the annual review', unit: '€' },
]

function SettingsForm({ initial }: { initial: Settings }) {
  const [form, setForm] = useState(initial)
  const [state, setState] = useState<{ saved?: boolean; error?: string }>({})
  const save = async (event: React.FormEvent) => {
    event.preventDefault()
    try { setForm(await api.saveSettings(form)); setState({ saved: true }) }
    catch (e) { setState({ error: (e as Error).message }) }
  }
  const edit = (patch: Partial<Settings>) => { setForm({ ...form, ...patch }); setState({}) }

  return (
    <form onSubmit={save}>
      <div className="settings-grid">
        {FIELDS.map((f) => (
          <label key={f.key} className="field">
            {f.label} ({f.unit})
            <input inputMode="decimal" value={form[f.key]} onChange={(e) => edit({ [f.key]: e.target.value })} />
          </label>
        ))}
        <label className="field">
          Price alerts measure from
          <select value={form.alert_reference} onChange={(e) => edit({ alert_reference: e.target.value as Settings['alert_reference'] })}>
            <option value="buy_price">My average buy price</option>
            <option value="previous_close">The previous close</option>
          </select>
        </label>
        <label className="field">
          Benchmark ETF (ISIN)
          <input value={form.benchmark_isin} onChange={(e) => edit({ benchmark_isin: e.target.value })} />
        </label>
      </div>
      <div className="form-row">
        <button className="button">Save settings</button>
        {state.saved ? <span className="muted">Saved.</span> : null}
        {state.error ? <span className="neg">{state.error}</span> : null}
      </div>
    </form>
  )
}

export default function Uploads() {
  const settings = useLoad(api.settings)
  return (
    <>
      <Upload />
      <section>
        <div className="section-head"><h2>Settings</h2></div>
        <p className="note">Your limits and tax allowance. Warnings never block anything; they only decide what the overview and the monthly plan point out.</p>
        <State of={settings} what="settings">{(data) => <SettingsForm initial={data} />}</State>
      </section>
    </>
  )
}
