// Cognito Hosted UI login (authorization code + PKCE, no client secret).
// Deployed builds read /config.json (written by the CDK deploy); locally there is none
// and the app runs without login against the dev API.

type AuthConfig = { domain: string; clientId: string; redirectUri: string }
type Tokens = { idToken: string; refreshToken?: string; expiresAt: number }

const TOKENS = 'ia.tokens'
const VERIFIER = 'ia.pkce'
const RETURN_TO = 'ia.return' // the screen (#rules, …) to come back to after sign-in
let config: AuthConfig | null | undefined

async function loadConfig(): Promise<AuthConfig | null> {
  if (config !== undefined) return config
  try {
    const response = await fetch('/config.json', { cache: 'no-store' })
    config = response.ok ? ((await response.json()) as AuthConfig) : null
  } catch {
    config = null
  }
  return config
}

const base64url = (bytes: ArrayBuffer | Uint8Array) =>
  btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')

function readTokens(): Tokens | null {
  try { return JSON.parse(localStorage.getItem(TOKENS) ?? 'null') as Tokens | null } catch { return null }
}

async function tokenRequest(c: AuthConfig, body: Record<string, string>): Promise<Tokens> {
  const response = await fetch(`${c.domain}/oauth2/token`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ client_id: c.clientId, ...body }),
  })
  if (!response.ok) throw new Error('Sign-in failed, please try again.')
  const json = await response.json()
  const tokens: Tokens = {
    idToken: json.id_token,
    refreshToken: json.refresh_token ?? body.refresh_token,
    expiresAt: Date.now() + (json.expires_in - 60) * 1000,
  }
  localStorage.setItem(TOKENS, JSON.stringify(tokens))
  return tokens
}

/** Sends the browser to the Cognito sign-in page. */
export async function signIn(): Promise<void> {
  const c = await loadConfig()
  if (!c) return
  const verifier = base64url(crypto.getRandomValues(new Uint8Array(32)))
  sessionStorage.setItem(VERIFIER, verifier)
  sessionStorage.setItem(RETURN_TO, window.location.hash)
  const challenge = base64url(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier)))
  const query = new URLSearchParams({
    response_type: 'code', client_id: c.clientId, redirect_uri: c.redirectUri,
    scope: 'openid email', code_challenge: challenge, code_challenge_method: 'S256',
  })
  window.location.assign(`${c.domain}/oauth2/authorize?${query}`)
}

export async function signOut(): Promise<void> {
  const c = await loadConfig()
  localStorage.removeItem(TOKENS)
  if (c) window.location.assign(`${c.domain}/logout?${new URLSearchParams({ client_id: c.clientId, logout_uri: c.redirectUri })}`)
}

/** Completes a sign-in redirect if the URL carries ?code=…; call once at start-up. */
export async function completeSignIn(): Promise<void> {
  const c = await loadConfig()
  const code = new URLSearchParams(window.location.search).get('code')
  if (!c || !code) return
  const verifier = sessionStorage.getItem(VERIFIER) ?? ''
  sessionStorage.removeItem(VERIFIER)
  await tokenRequest(c, { grant_type: 'authorization_code', code, redirect_uri: c.redirectUri, code_verifier: verifier })
  const returnTo = sessionStorage.getItem(RETURN_TO) ?? ''
  sessionStorage.removeItem(RETURN_TO)
  window.history.replaceState(null, '', window.location.pathname + (window.location.hash || returnTo))
}

/** The Authorization header for API calls; null when signed out. Locally: an empty object. */
export async function authHeader(): Promise<Record<string, string> | null> {
  const c = await loadConfig()
  if (!c) return {}
  let tokens = readTokens()
  if (tokens && tokens.expiresAt < Date.now()) {
    tokens = tokens.refreshToken
      ? await tokenRequest(c, { grant_type: 'refresh_token', refresh_token: tokens.refreshToken }).catch(() => null)
      : null
  }
  return tokens ? { Authorization: `Bearer ${tokens.idToken}` } : null
}

export async function authEnabled(): Promise<boolean> {
  return (await loadConfig()) != null
}
