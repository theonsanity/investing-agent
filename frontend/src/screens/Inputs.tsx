import { useState } from 'react'
import {
  api, BUCKET_LABELS, BUCKETS, RATINGS, type Bucket, type ImportResult, type Inputs as InputsData,
  type Profile, type SeedResult, type Settings,
} from '../api'
import { State } from '../State'
import { useLoad } from '../useLoad'

function useAction() {
  const [state, setState] = useState<{ busy?: boolean; ok?: string; error?: string }>({})
  const run = async (action: () => Promise<string | void>) => {
    setState({ busy: true })
    try { setState({ ok: (await action()) || 'Saved.' }) }
    catch (e) { setState({ error: (e as Error).message }) }
  }
  const message = state.error ? <span className="neg">{state.error}</span>
    : state.ok ? <span className="muted">{state.ok}</span> : null
  return { busy: !!state.busy, run, message }
}

function Upload({ onDone }: { onDone: () => void }) {
  const [result, setResult] = useState<ImportResult>()
  const [over, setOver] = useState(false)
  const action = useAction()
  const send = (file?: File) => file && action.run(async () => {
    setResult(await api.upload(file)); onDone(); return 'Uploaded.'
  })
  return (
    <section style={{ marginTop: 0 }}>
      <div className="section-head"><h2>Scalable export</h2></div>
      <p className="note">In the Scalable app, export your broker transactions as CSV. Upload the whole history each time; trades you already uploaded are skipped.</p>
      <div className={`drop ${over ? 'over' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true) }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); send(e.dataTransfer.files[0]) }}>
        <span>Drop the CSV file here, or</span>
        <label className="button">
          {action.busy ? 'Uploading…' : 'Choose a file'}
          <input type="file" accept=".csv,text/csv" hidden disabled={action.busy} onChange={(e) => send(e.target.files?.[0])} />
        </label>
        {action.message}
      </div>
      {result ? (
        <p className="note">
          {result.new} new, {result.duplicates} already uploaded, {result.ignored} cancelled orders ignored
          {result.rejected.length ? <span className="neg">; {result.rejected.length} rows unreadable ({result.rejected.map((r) => `line ${r.line}`).join(', ')})</span> : null}.
        </p>
      ) : null}
    </section>
  )
}

function Tickers({ data, reload }: { data: InputsData; reload: () => void }) {
  const [seed, setSeed] = useState<SeedResult>()
  const action = useAction()
  const [edits, setEdits] = useState<Record<string, string>>({})
  return (
    <section>
      <div className="section-head"><h2>Positions and tickers</h2>
        <span className="count">{data.positions.filter((p) => !p.mapped).length} without a theme</span></div>
      <p className="note">
        The rules name each position by its ticker, like NVDA, not its ISIN. Several ISINs can share one (NVIDIA's
        share and CDR are one NVDA). Match tickers fills in empty ones and repairs any ISIN saved as a ticker; it never
        overwrites a ticker you typed. Empty a field to remove its ticker.
      </p>
      <div className="form-row">
        <button className="button" disabled={action.busy} onClick={() => action.run(async () => {
          const found = await api.seed(); setSeed(found); reload()
          return `Matched ${Object.keys(found.matched).length}.`
        })}>{action.busy ? 'Matching…' : 'Match tickers'}</button>
        {action.message}
      </div>
      {seed && (seed.unmatched.length || seed.needs_profile.length) ? (
        <p className="note neg">
          {seed.unmatched.length ? `No ticker found for ${seed.unmatched.map((u) => u.name).join(', ')}. ` : ''}
          {seed.needs_profile.length ? `Add a theme for ${seed.needs_profile.map((u) => u.ticker).join(', ')}.` : ''}
        </p>
      ) : null}
      <table style={{ marginTop: 12 }}>
        <thead><tr><th>Holding</th><th>ISIN</th><th>Ticker</th><th /></tr></thead>
        <tbody>
          {data.positions.map((p) => (
            <tr key={p.isin}>
              <td>{p.name}{p.etf ? <span className="isin">ETF</span> : null}</td>
              <td className="muted">{p.isin}</td>
              <td>
                <input value={edits[p.isin] ?? p.ticker ?? ''} style={{ width: 130 }}
                  onChange={(e) => setEdits({ ...edits, [p.isin]: e.target.value })}
                  onBlur={() => {
                    const value = edits[p.isin]
                    if (value === undefined || value.trim() === (p.ticker ?? '')) return
                    action.run(async () => {
                      await (value.trim() ? api.setTicker(p.isin, value.trim()) : api.clearTicker(p.isin))
                      setEdits((all) => Object.fromEntries(Object.entries(all).filter(([k]) => k !== p.isin)))
                      reload()
                      return value.trim() ? `${p.name}: ${value.trim().toUpperCase()}` : `${p.name}: ticker removed, press Match tickers`
                    })
                  }} />
              </td>
              <td>{p.mapped ? null : <span className="tag">{p.ticker ? 'No theme' : 'No ticker'}</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

const EMPTY: Profile = { ticker: '', theme: '', sub: '', country: '', speculative: false, scalable_tag: null }

function ProfileRow({ initial, reload }: { initial: Profile; reload: () => void }) {
  const [p, setP] = useState(initial)
  const action = useAction()
  const isNew = !initial.ticker
  const edit = (patch: Partial<Profile>) => setP({ ...p, ...patch })
  return (
    <tr>
      <td>{isNew ? <input value={p.ticker} placeholder="LIN" style={{ width: 100 }} onChange={(e) => edit({ ticker: e.target.value })} /> : <strong>{p.ticker}</strong>}</td>
      <td><input value={p.theme} style={{ width: 130 }} onChange={(e) => edit({ theme: e.target.value })} /></td>
      <td><input value={p.sub} style={{ width: 110 }} onChange={(e) => edit({ sub: e.target.value })} /></td>
      <td><input value={p.country} style={{ width: 44 }} maxLength={2} onChange={(e) => edit({ country: e.target.value })} /></td>
      <td><input type="checkbox" checked={p.speculative} onChange={(e) => edit({ speculative: e.target.checked })} aria-label="Speculative" /></td>
      <td>
        <select value={p.scalable_tag ?? ''} onChange={(e) => edit({ scalable_tag: (e.target.value || null) as Bucket | null })}>
          <option value="">–</option>
          {BUCKETS.map((b) => <option key={b} value={b}>{BUCKET_LABELS[b]}</option>)}
        </select>
      </td>
      <td className="nowrap">
        <button className="link-button" disabled={action.busy} onClick={() => action.run(async () => {
          await api.setProfile(p); if (isNew) { setP(EMPTY); reload() }
        })}>{isNew ? 'Add' : 'Save'}</button> {action.message}
      </td>
    </tr>
  )
}

function Themes({ data, reload }: { data: InputsData; reload: () => void }) {
  return (
    <section>
      <div className="section-head"><h2>Theme map</h2><span className="count">{data.profiles.length} tickers</span></div>
      <p className="note">Theme, sub-theme and country per ticker (rules R5–R7), plus stocks you may buy later. Speculative forces the ⚡ bucket. The Scalable tag is the bucket you tagged in Scalable; a difference shows as "re-tag".</p>
      <table>
        <thead><tr><th>Ticker</th><th>Theme</th><th>Sub-theme</th><th>Country</th><th>Spec.</th><th>Scalable tag</th><th /></tr></thead>
        <tbody>
          <ProfileRow key="new" initial={EMPTY} reload={reload} />
          {data.profiles.map((p) => <ProfileRow key={p.ticker} initial={p} reload={reload} />)}
        </tbody>
      </table>
    </section>
  )
}

const asText = (w: Record<string, string>) => Object.entries(w).map(([k, v]) => `${k}=${Number(v)}`).join(', ')

function Lookthrough({ data, reload }: { data: InputsData; reload: () => void }) {
  const etfs = Array.from(new Set([
    ...Object.keys(data.lookthrough),
    ...data.positions.filter((p) => p.etf && p.ticker).map((p) => p.ticker as string),
  ])).sort()
  const [edits, setEdits] = useState<Record<string, string>>({})
  const action = useAction()
  const save = (etf: string) => action.run(async () => {
    const weights = Object.fromEntries((edits[etf] ?? '').split(',').map((part) => part.trim()).filter(Boolean)
      .map((part) => { const [k, v] = part.split('='); return [k.trim(), (v ?? '').trim()] }))
    await api.setLookthrough(etf, weights); reload()
  })
  return (
    <section>
      <div className="section-head"><h2>ETF look-through</h2></div>
      <p className="note">The share of each ETF that counts toward a theme (R5), as theme=weight with weights from 0 to 1. Estimates; ETFs without weights count toward no theme.</p>
      <table>
        <tbody>
          {etfs.map((etf) => (
            <tr key={etf}>
              <td><strong>{etf}</strong></td>
              <td><input value={edits[etf] ?? asText(data.lookthrough[etf] ?? {})} placeholder="ai_infra=0.5" style={{ width: '100%' }}
                onChange={(e) => setEdits({ ...edits, [etf]: e.target.value })} /></td>
              <td><button className="link-button" onClick={() => save(etf)}>Save</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      {action.message}
    </section>
  )
}

function SwsNumbers({ data, reload }: { data: InputsData; reload: () => void }) {
  const today = new Date().toISOString().slice(0, 10)
  const [pulledOn, setPulledOn] = useState(today)
  const [row, setRow] = useState({ ticker: '', discount_pct: '', growth_pct: '', weekly_vol_pct: '', health_score: '', profitable: '' })
  const action = useAction()
  const upload = (file?: File) => file && action.run(async () => {
    const r = await api.uploadSws(pulledOn, file); reload(); return `Stored ${r.stored} rows.`
  })
  const add = (event: React.FormEvent) => {
    event.preventDefault()
    action.run(async () => {
      const values: Record<string, unknown> = { ticker: row.ticker, discount_pct: row.discount_pct, growth_pct: row.growth_pct }
      if (row.weekly_vol_pct) values.weekly_vol_pct = row.weekly_vol_pct
      if (row.health_score) values.health_score = Number(row.health_score)
      if (row.profitable) values.profitable = row.profitable === 'yes'
      await api.addSws(pulledOn, [values]); reload()
      setRow({ ticker: '', discount_pct: '', growth_pct: '', weekly_vol_pct: '', health_score: '', profitable: '' })
    })
  }
  const field = (key: keyof typeof row, label: string, width = 80) => (
    <label className="field">{label}
      <input value={row[key]} style={{ width }} inputMode={key === 'ticker' ? undefined : 'decimal'}
        onChange={(e) => setRow({ ...row, [key]: e.target.value })} required={['ticker', 'discount_pct', 'growth_pct'].includes(key)} />
    </label>
  )
  return (
    <section>
      <div className="section-head"><h2>SWS numbers</h2><span className="count">stale after 45 days</span></div>
      <p className="note">
        From Simply Wall St. A CSV needs the columns ticker, discount_pct, growth_pct and optionally weekly_vol_pct,
        health_score, future_score, analyst_count, profitable. Fractions like 0.335 count as 33.5%.
      </p>
      <div className="form-row">
        <label className="field">Pulled on<input type="date" value={pulledOn} onChange={(e) => setPulledOn(e.target.value)} /></label>
        <label className="button">Upload a CSV<input type="file" accept=".csv,text/csv" hidden onChange={(e) => upload(e.target.files?.[0])} /></label>
        {action.message}
      </div>
      <form className="form-row" style={{ marginTop: 16 }} onSubmit={add}>
        {field('ticker', 'Ticker', 100)}
        {field('discount_pct', 'Discount %')}
        {field('growth_pct', 'Growth %')}
        {field('weekly_vol_pct', 'Weekly vol %')}
        {field('health_score', 'Health 0–6', 60)}
        <label className="field">Profitable
          <select value={row.profitable} onChange={(e) => setRow({ ...row, profitable: e.target.value })}>
            <option value="">–</option><option value="yes">Yes</option><option value="no">No</option>
          </select>
        </label>
        <button className="button" disabled={action.busy}>Add</button>
      </form>
      <table style={{ marginTop: 16 }}>
        <thead><tr><th>Ticker</th><th>Pulled on</th><th className="num">Discount</th><th className="num">Growth</th><th className="num">Weekly vol</th><th className="num">Health</th><th>Profitable</th></tr></thead>
        <tbody>
          {data.sws.map((s) => (
            <tr key={s.ticker}>
              <td><strong>{s.ticker}</strong></td>
              <td className={s.stale ? 'neg' : 'muted'}>{s.pulled_on}{s.stale ? ' (stale)' : ''}</td>
              <td className="num">{Number(s.discount_pct).toFixed(1)}%</td>
              <td className="num">{Number(s.growth_pct).toFixed(1)}%</td>
              <td className="num">{s.weekly_vol_pct == null ? '–' : `${Number(s.weekly_vol_pct).toFixed(1)}%`}</td>
              <td className="num">{s.health_score ?? '–'}</td>
              <td className="muted">{s.profitable == null ? '–' : s.profitable ? 'Yes' : 'No'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

function Ratings({ data, reload }: { data: InputsData; reload: () => void }) {
  const [form, setForm] = useState({ ticker: '', rating: 'Buy', note: '' })
  const action = useAction()
  const save = (event: React.FormEvent) => {
    event.preventDefault()
    action.run(async () => { await api.setRating(form.ticker, form.rating, form.note); reload(); setForm({ ...form, ticker: '', note: '' }) })
  }
  return (
    <section>
      <div className="section-head"><h2>Ratings and thesis notes</h2></div>
      <p className="note">Rule R9 blocks buying a name rated Sell, Strong Sell or Avoid. A rating with a note is the written thesis review rule R8 asks for.</p>
      <form className="form-row" onSubmit={save}>
        <label className="field">Ticker<input value={form.ticker} required style={{ width: 100 }} onChange={(e) => setForm({ ...form, ticker: e.target.value })} /></label>
        <label className="field">Rating
          <select value={form.rating} onChange={(e) => setForm({ ...form, rating: e.target.value })}>
            {RATINGS.map((r) => <option key={r}>{r}</option>)}
          </select>
        </label>
        <label className="field" style={{ flex: 1 }}>Note<input value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></label>
        <button className="button" disabled={action.busy}>Save rating</button>
        {action.message}
      </form>
      <table style={{ marginTop: 16 }}>
        <thead><tr><th>Ticker</th><th>Rating</th><th>Since</th><th>Note</th></tr></thead>
        <tbody>
          {data.ratings.map((r) => (
            <tr key={r.ticker}>
              <td><strong>{r.ticker}</strong></td>
              <td className={['Sell', 'Strong Sell', 'Avoid'].includes(r.rating) ? 'neg' : undefined}>{r.rating}</td>
              <td className="muted">{r.updated}</td>
              <td>{r.note}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

function SettingsForm({ initial }: { initial: Settings }) {
  const [form, setForm] = useState(initial)
  const action = useAction()
  return (
    <form className="form-row" onSubmit={(e) => { e.preventDefault(); action.run(async () => { setForm(await api.saveSettings(form)) }) }}>
      <label className="field">Sparerpauschbetrag (€ a year)
        <input inputMode="decimal" value={form.sparerpauschbetrag} onChange={(e) => setForm({ ...form, sparerpauschbetrag: e.target.value })} />
      </label>
      <label className="field">Benchmark ETF (ISIN)
        <input value={form.benchmark_isin} onChange={(e) => setForm({ ...form, benchmark_isin: e.target.value })} />
      </label>
      <button className="button" disabled={action.busy}>Save</button>
      {action.message}
    </form>
  )
}

function Thresholds({ data }: { data: InputsData }) {
  return (
    <section>
      <div className="section-head"><h2>Rule thresholds</h2><span className="count">from rules.yaml, changed by a redeploy</span></div>
      <pre className="thresholds">{JSON.stringify(data.thresholds, null, 1).replace(/[{}"]/g, '').replace(/\n\s*\n/g, '\n').trim()}</pre>
    </section>
  )
}

export default function Inputs() {
  const inputs = useLoad(api.inputs)
  const settings = useLoad(api.settings)
  return (
    <>
      <Upload onDone={inputs.reload} />
      <State of={inputs} what="your inputs">
        {(data) => (
          <>
            <Tickers data={data} reload={inputs.reload} />
            <Themes data={data} reload={inputs.reload} />
            <Lookthrough data={data} reload={inputs.reload} />
            <SwsNumbers data={data} reload={inputs.reload} />
            <Ratings data={data} reload={inputs.reload} />
            <Thresholds data={data} />
          </>
        )}
      </State>
      <section>
        <div className="section-head"><h2>Tax allowance and benchmark</h2></div>
        <p className="note">The allowance prices the tax on a sale in Check a trade; the benchmark is the ETF the portfolio is compared with on Today.</p>
        <State of={settings} what="settings">{(data) => <SettingsForm initial={data} />}</State>
      </section>
    </>
  )
}
