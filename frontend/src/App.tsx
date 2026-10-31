import { useEffect, useState } from 'react'
import { api } from './api'
import { daysAgo, longDate, shortDateTime } from './format'
import { useLoad } from './useLoad'
import Overview from './screens/Overview'
import Holdings from './screens/Holdings'
import AuditScreen from './screens/Audit'
import PlanScreen from './screens/Plan'
import Tax from './screens/Tax'
import Uploads from './screens/Uploads'

const SCREENS = {
  overview: { label: 'Overview', render: () => <Overview /> },
  holdings: { label: 'Holdings', render: () => <Holdings /> },
  audit: { label: 'Trading audit', render: () => <AuditScreen /> },
  plan: { label: 'Monthly plan', render: () => <PlanScreen /> },
  tax: { label: 'Tax', render: () => <Tax /> },
  uploads: { label: 'Uploads & settings', render: () => <Uploads /> },
} as const
type ScreenId = keyof typeof SCREENS

const fromHash = (): ScreenId => {
  const id = window.location.hash.slice(1)
  return id in SCREENS ? (id as ScreenId) : 'overview'
}

export default function App() {
  const [screen, setScreen] = useState<ScreenId>(fromHash)
  const status = useLoad(api.status)

  useEffect(() => {
    const onHash = () => setScreen(fromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])
  useEffect(() => { document.title = `${SCREENS[screen].label} · Investing Agent` }, [screen])

  const upload = status.data?.last_upload
  return (
    <>
      <header className="masthead">
        <div className="masthead-inner">
          <h1 className="title">Investing Agent</h1>
          <span />
          <p className="edition">
            {longDate(new Date().toISOString())}
            {upload ? <> · holdings from {shortDateTime(upload)}</> : null}
            {status.data?.stale ? (
              <> · <a className="stale" href="#uploads">
                {upload ? `${daysAgo(upload)} days old, upload a fresh export` : 'no export uploaded yet'}
              </a></>
            ) : null}
          </p>
        </div>
        <nav className="sections" aria-label="Sections">
          {(Object.keys(SCREENS) as ScreenId[]).map((id) => (
            <button key={id} aria-current={id === screen ? 'page' : undefined}
              onClick={() => { window.location.hash = id }}>
              {SCREENS[id].label}
            </button>
          ))}
        </nav>
      </header>
      <main>{SCREENS[screen].render()}</main>
    </>
  )
}
