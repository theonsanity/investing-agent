import { useState } from 'react'
import { api, type Direction, type Storyline, type StorylineChange } from '../api'
import { eur, pct, tone } from '../format'
import { State } from '../State'
import { useLoad } from '../useLoad'

const HEAT = {
  'heating up': '🔥 Heating up', building: '↗ Building', steady: 'Steady', cooling: '↘ Cooling',
  collecting: 'Collecting counts',
}
const BARS = '▁▂▃▄▅▆▇█'
const LIMIT = 100 // Google News gives at most 100 headlines per search and day
const name = (t: string) => t.split('_').join(' ')

/** One character per day, scaled to the storyline's busiest day. */
function Spark({ series }: { series: Storyline['series'] }) {
  if (!series.length) return <span className="muted">no counts yet</span>
  const top = Math.max(...series.map((d) => d.count), 1)
  return <span className="spark" title={series.map((d) => `${d.day}: ${d.count >= LIMIT ? '100+' : d.count}`).join('\n')}>
    {series.map((d) => BARS[Math.min(BARS.length - 1, Math.floor((d.count / top) * (BARS.length - 1)))]).join('')}
  </span>
}

function Sides({ s }: { s: Storyline }) {
  const side = (direction: Direction) => s.sides.filter((x) => x.direction === direction)
  const line = (direction: Direction, label: string, total: string) => {
    const found = side(direction)
    if (!found.length) return null
    return <div>
      <strong>{label}</strong> {eur(total)}:{' '}
      {found.map((x, i) => <span key={x.target}>{i ? ', ' : ''}{name(x.target)} {Number(x.value) ? eur(x.value) : <span className="muted">none held</span>}
        {x.move_pct != null ? <span className={tone(x.move_pct)}> ({pct(x.move_pct, true)} 5 days)</span> : null}</span>)}
    </div>
  }
  return <>{line('up', '↑ Up', s.up_eur)}{line('down', '↓ Down', s.down_eur)}</>
}

const toText = (sides: Storyline['sides']) => sides.map((x) => `${x.target}: ${x.direction}`).join(', ')
const toImpacts = (text: string): Record<string, Direction> | string => {
  const found: Record<string, Direction> = {}
  for (const part of text.split(',').map((p) => p.trim()).filter(Boolean)) {
    const [target, direction] = part.split(':').map((p) => p.trim())
    if (!target || (direction !== 'up' && direction !== 'down')) return `"${part}" is not "theme: up" or "theme: down"`
    found[target] = direction
  }
  return found
}

function Edit({ s, targets, done }: { s?: Storyline; targets: string[]; done: (change?: { id: string } & StorylineChange) => void }) {
  const [title, setTitle] = useState(s?.name ?? '')
  const [about, setAbout] = useState(s?.about ?? '')
  const [query, setQuery] = useState(s?.query ?? '')
  const [impacts, setImpacts] = useState(s ? toText(s.sides) : '')
  const parsed = toImpacts(impacts)
  const id = s?.id ?? title.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '')
  return <div className="story-edit">
    <label>Name <input value={title} onChange={(e) => setTitle(e.target.value)} /></label>
    <label>About <input value={about} onChange={(e) => setAbout(e.target.value)} /></label>
    <label>Google News search <input value={query} onChange={(e) => setQuery(e.target.value)} /></label>
    <label>If it gets stronger <input value={impacts} placeholder="quantum: up, crypto: down" onChange={(e) => setImpacts(e.target.value)} /></label>
    <div className="muted">Themes and sub-themes of your map: {targets.join(', ')}.
      {s && query !== s.query ? ' A new search starts the counts again.' : ''}</div>
    {typeof parsed === 'string' ? <div className="neg">{parsed}</div> : null}
    <div>
      <button className="button" disabled={!title || !query || !id || typeof parsed === 'string'}
        onClick={() => typeof parsed !== 'string' && done({ id, name: title, about, query, impacts: parsed })}>Save</button>{' '}
      <button className="link-button" onClick={() => done()}>Cancel</button>
    </div>
  </div>
}

function Card({ s, targets, change }: { s: Storyline; targets: string[]; change: (id: string, c: StorylineChange) => void }) {
  const [editing, setEditing] = useState(false)
  if (editing) return <article className="story"><Edit s={s} targets={targets} done={(c) => {
    setEditing(false)
    if (c) change(s.id, { name: c.name, about: c.about, query: c.query, impacts: c.impacts })
  }} /></article>
  return <article className={`story ${s.heat === 'heating up' ? 'hot' : ''} ${s.status === 'stopped' ? 'stopped' : ''}`}>
    <div className="story-head">
      <h3>{s.name}</h3>
      {s.status === 'proposed' ? <span className="tag">proposed by Claude</span> : null}
      {s.status === 'stopped' ? <span className="tag">stopped</span> : <span className="tag">{HEAT[s.heat ?? 'collecting']}</span>}
    </div>
    <div className="muted">{s.about} · search: <code>{s.query}</code></div>
    {s.status !== 'stopped' ? <div>
      <Spark series={s.series} />{' '}
      {s.recent != null ? <span>{Number(s.recent).toFixed(0)} headlines a day in the last 3 days, normal {Number(s.normal).toFixed(0)}</span> : null}
    </div> : null}
    {s.summary ? <div><span className="muted">What is new (Claude, from the headlines only):</span> {s.summary}</div> : null}
    <Sides s={s} />
    {s.status !== 'stopped' && s.headlines.length ? <details>
      <summary className="muted">Latest headlines</summary>
      {s.headlines.map((h) => <div key={h.title} className="muted">· {h.title} ({h.publisher})</div>)}
    </details> : null}
    <div className="story-actions">
      {s.status === 'proposed' ? <><button className="button" onClick={() => change(s.id, { status: 'active' })}>Keep</button>{' '}</> : null}
      {s.status !== 'stopped'
        ? <button className="link-button" onClick={() => change(s.id, { status: 'stopped' })}>Stop</button>
        : <button className="link-button" onClick={() => change(s.id, { status: 'active' })}>Follow again</button>}
      {' · '}<button className="link-button" onClick={() => setEditing(true)}>Edit</button>
    </div>
  </article>
}

export default function Stories() {
  const stories = useLoad(api.storylines)
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState<string>()
  const change = (id: string, c: StorylineChange) => {
    setError(undefined)
    api.setStoryline(id, c).then(stories.reload).catch((e: Error) => setError(e.message))
  }
  return (
    <State of={stories} what="the storylines">
      {(data) => (
        <section style={{ marginTop: 0 }}>
          <div className="section-head">
            <h2>Storylines</h2>
            <span className="count">{data.rows.filter((s) => s.status !== 'stopped').length} followed ·{' '}
              <button className="link-button" onClick={() => setAdding(true)}>Add a storyline</button></span>
          </div>
          <p className="note">
            A storyline is a topic that builds up over days or weeks and can move several of your themes at once.
            Every evening the app counts each storyline's Google News headlines for the day before. It is
            <strong> heating up</strong> when the last 3 days have at least twice the normal daily count of the 2
            weeks before (and at least 5 more a day); you get one email when that starts. Claude reads the headlines
            of storylines with more news than normal and writes what is new. It also reads the headlines about your
            stocks and proposes a new storyline when several of your stocks share a topic. A search gives at most
            100 headlines a day, so keep searches narrow.
          </p>
          <p className="note">
            <strong>↑ Up / ↓ Down</strong> is your map: the themes that would likely move that way if the story
            gets stronger, with what you hold in each and its move over the last 5 trading days. It is your view,
            not a forecast; edit it when you see it differently.
          </p>
          {error ? <p className="state error">{error}</p> : null}
          {adding ? <article className="story"><Edit targets={data.targets} done={(c) => {
            setAdding(false)
            if (c) change(c.id, { name: c.name, about: c.about, query: c.query, impacts: c.impacts })
          }} /></article> : null}
          {data.rows.map((s) => <Card key={s.id} s={s} targets={data.targets} change={change} />)}
        </section>
      )}
    </State>
  )
}
