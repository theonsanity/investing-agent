import { useEffect, useState } from 'react'
import { api } from './api'
import { authEnabled, authHeader, signIn, signOut } from './auth'
import { daysAgo, longDate, shortDateTime } from './format'
import { useLoad } from './useLoad'
import Overview from './screens/Overview'
import Holdings from './screens/Holdings'
import AuditScreen from './screens/Audit'
import PlanScreen from './screens/Plan'
import Tax from './screens/Tax'
import Uploads from './screens/Uploads'
import Analyze from './screens/Analyze'
import JournalScreen from './screens/Journal'
import Weekly from './screens/Weekly'
import Ideas from './screens/Ideas'
import Evidence from './screens/Evidence'

const SCREENS = {
  overview: { label: 'Overview', render: () => <Overview /> },
  weekly: { label: 'This week', render: () => <Weekly /> },
  holdings: { label: 'Holdings', render: () => <Holdings /> },
  analyze: { label: 'Analyze', render: () => <Analyze /> },
  ideas: { label: 'Ideas', render: () => <Ideas /> },
  evidence: { label: 'Evidence', render: () => <Evidence /> },
  audit: { label: 'Trading audit', render: () => <AuditScreen /> },
  plan: { label: 'Monthly plan', render: () => <PlanScreen /> },
  journal: { label: 'Journal', render: () => <JournalScreen /> },
  tax: { label: 'Tax', render: () => <Tax /> },
  uploads: { label: 'Uploads & settings', render: () => <Uploads /> },
} as const
type ScreenId = keyof typeof SCREENS

const fromHash = (): ScreenId => {
  const id = window.location.hash.slice(1).split('/')[0]
  return id in SCREENS ? (id as ScreenId) : 'overview'
}

function SignIn() {
  return (
    <main>
      <article className="lead" style={{ marginTop: 48 }}>
        <div>
          <h2 className="headline">Sign in to see tonight's portfolio</h2>
          <p className="deck">Your holdings, tax and warnings are private. Sign in with your account and authenticator code.</p>
          <p><button className="button" onClick={() => signIn()}>Sign in</button></p>
        </div>
      </article>
    </main>
  )
}

export default function App() {
  const [session, setSession] = useState<'checking' | 'in' | 'out'>('checking')
  const [canSignOut, setCanSignOut] = useState(false)
  useEffect(() => {
    authHeader().then((header) => setSession(header ? 'in' : 'out'))
    authEnabled().then(setCanSignOut)
  }, [])
  if (session === 'checking') return null
  if (session === 'out') return <><Masthead /><SignIn /></>
  return <Signed canSignOut={canSignOut} />
}

function Masthead({ children }: { children?: React.ReactNode }) {
  return (
    <header className="masthead">
      <div className="masthead-inner">
        <h1 className="title">Investing Agent</h1>
        <span />
        <p className="edition">{longDate(new Date().toISOString())}</p>
      </div>
      {children}
    </header>
  )
}

function Signed({ canSignOut }: { canSignOut: boolean }) {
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
            {canSignOut ? <> · <button className="link-button" onClick={() => signOut()}>Sign out</button></> : null}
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
