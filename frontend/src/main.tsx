import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/source-serif-4'
import './index.css'
import App from './App.tsx'
import { completeSignIn } from './auth'

// Finish a Cognito sign-in redirect (deployed builds only) before the app renders.
completeSignIn().finally(() =>
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  ),
)
