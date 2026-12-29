import { useTitle } from '../useTitle'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { api, type Me } from '../api'
import { useAuth } from '../auth-context'
import { WhenKnown } from '../components/WhenKnown'
import { useFeatures } from '../features'
import { comeBackTo } from '../comeBack'
import { Field, FormError } from '../components/Field'
import { errorMessage, fieldError, formError, toProblem, type Problem } from '../errors'
import { ActionButton } from '../components/ActionButton'

function useSubmit<T>(action: () => Promise<T>, onDone: (result: T) => void) {
  const [error, setError] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onDone(await action())
    } catch (e) {
      setError(toProblem(e))
    } finally {
      setBusy(false)
    }
  }
  return { error, busy, submit }
}

export function LoginPage() {
  useTitle('Sign in')
  const { refresh } = useAuth()
  const navigate = useNavigate()
  const { state } = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const { error, busy, submit } = useSubmit(
    async () => {
      await api.login(email, password)
      await refresh()
    },
    () => navigate(comeBackTo(state)),
  )
  return (
    <section className="auth-card">
      <h1>Sign in</h1>
      <form onSubmit={submit} noValidate>
        <Field label="Email" name="email" type="email" autoComplete="username" required value={email} error={fieldError(error, 'email')} onChange={(e) => setEmail(e.target.value)} />
        <Field label="Password" name="password" type="password" autoComplete="current-password" required value={password} error={fieldError(error, 'password')} onChange={(e) => setPassword(e.target.value)} />
        <FormError message={formError(error, ['email', 'password'])} />
        <ActionButton className="primary" busy={busy}>
          {busy ? 'Signing in…' : 'Sign in'}
        </ActionButton>
      </form>
      <p className="lone">
        <Link to="/forgot-password">Forgot your password?</Link>
      </p>
      <p>
        New here?{' '}
        <Link to="/signup" state={state}>
          Create a free account
        </Link>
      </p>
    </section>
  )
}

export function SignupPage() {
  useTitle('Create your account')
  // Came from an app's connect request: signing in goes back to it.
  const { state } = useLocation()
  const [email, setEmail] = useState('')
  const { invite_only, terms } = useFeatures()
  // An invite link carries its code after the #, which never reaches our logs.
  const [code, setCode] = useState(inviteFromHash)
  useEffect(() => {
    if (inviteFromHash()) window.history.replaceState(window.history.state, '', window.location.pathname)
  }, [])
  const [password, setPassword] = useState('')
  const [done, setDone] = useState<string | null>(null)
  const { error, busy, submit } = useSubmit(
    () => api.signup(email, password, invite_only ? code : ''),
    (r) => setDone(r.detail),
  )
  if (done) {
    return (
      <section className="auth-card">
        <h1>Check your email</h1>
        <p>{done} The link works for 20 minutes.</p>
        <p>
          You can{' '}
          <Link to="/login" state={state}>
            sign in
          </Link>{' '}
          straight away, and send a new link from Settings if this one runs out. Once your email is confirmed, reminders start and you can choose your public handle in
          Settings. A handle can&apos;t be changed later.
        </p>
      </section>
    )
  }
  return (
    <section className="auth-card">
      <h1>Create your account</h1>
      <p className="muted">
        Free. Your applications are private to you. <Link to="/privacy">What we store</Link>
      </p>
      <WhenKnown>
        <form onSubmit={submit} noValidate>
          {/* The email is what you sign in with, so password managers save it as the username. */}
          <Field label="Email" name="email" type="email" autoComplete="username" required value={email} error={fieldError(error, 'email')} onChange={(e) => setEmail(e.target.value)} />
          <Field
            label="Password"
            name="password"
            error={fieldError(error, 'password')}
            type="password"
            autoComplete="new-password"
            required
            minLength={10}
            maxLength={128}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            hint="At least 10 characters. A short phrase is easy to remember."
          />
          {invite_only && (
            <Field
              label="Invite code"
              name="invite_code"
              error={fieldError(error, 'invite_code')}
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              required
              maxLength={40}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              hint="For now, new accounts need one from someone running the trial."
            />
          )}
          {terms && (
            <p className="hint">
              By creating an account you agree to the <Link to="/terms">terms</Link>.
            </p>
          )}
          <FormError message={formError(error, ['email', 'password', 'invite_code'])} />
          <ActionButton className="primary" busy={busy}>
            {busy ? 'Creating…' : 'Create account'}
          </ActionButton>
        </form>
      </WhenKnown>
      <p>
        Already have an account?{' '}
        <Link to="/login" state={state}>
          Sign in
        </Link>
      </p>
    </section>
  )
}

function inviteFromHash(): string {
  return new URLSearchParams(window.location.hash.slice(1)).get('invite') ?? ''
}

/** Tokens arrive in the URL fragment (#token=...), which never reaches the server's logs. */
function tokenFromHash(): string {
  return new URLSearchParams(window.location.hash.slice(1)).get('token') ?? ''
}

function clearHash() {
  window.history.replaceState(null, '', window.location.pathname)
}

/** What to do about a link that doesn't work. */
function NewLink({ me }: { me: Me | null }) {
  if (me?.email_verified) {
    return (
      <p>
        Your email is already confirmed. <Link to="/applications">Go to your tracker</Link>
      </p>
    )
  }
  if (me) {
    return (
      <p>
        To get a new link, go to <Link to="/settings">Settings</Link> and press “Send a new confirmation link”.
      </p>
    )
  }
  return (
    <p>
      To get a new link,{' '}
      <Link to="/login" state={{ from: '/settings' }}>
        sign in
      </Link>{' '}
      first. Then press “Send a new confirmation link” in Settings.
    </p>
  )
}

export function VerifyEmailPage() {
  useTitle('Confirm your email')
  const { me, loading, refresh } = useAuth()
  const [token] = useState(tokenFromHash)
  const [state, setState] = useState<'working' | 'done' | 'failed'>(token ? 'working' : 'failed')
  const [message, setMessage] = useState(
    token ? '' : 'This link is incomplete. Open the link from your email again.',
  )
  const started = useRef(false)

  useEffect(() => {
    clearHash()
    if (started.current || !token) return
    started.current = true
    api.verifyEmail(token).then(
      () => {
        setState('done')
        void refresh()
      },
      (e: unknown) => {
        setState('failed')
        setMessage(errorMessage(e))
      },
    )
  }, [refresh, token])

  return (
    <section className="auth-card" aria-live="polite">
      <h1>Confirm your email</h1>
      {state === 'working' && <p>Confirming…</p>}
      {state === 'done' && (
        <p>
          Email confirmed. Deadline reminders are on. <Link to="/applications">Go to your tracker</Link>
        </p>
      )}
      {state === 'failed' && (
        <>
          <FormError message={message} />
          {!loading && <NewLink me={me} />}
        </>
      )}
    </section>
  )
}

export function ForgotPasswordPage() {
  useTitle('Reset your password')
  const [email, setEmail] = useState('')
  const [done, setDone] = useState<string | null>(null)
  const { error, busy, submit } = useSubmit(
    () => api.requestReset(email),
    (r) => setDone(r.detail),
  )
  return (
    <section className="auth-card">
      <h1>Reset your password</h1>
      {done ? (
        <p role="status">{done} The link works for 1 hour.</p>
      ) : (
        <form onSubmit={submit} noValidate>
          <Field label="Email" name="email" type="email" autoComplete="email" required value={email} error={fieldError(error, 'email')} onChange={(e) => setEmail(e.target.value)} />
          <FormError message={formError(error, ['email'])} />
          <ActionButton className="primary" busy={busy}>
            {busy ? 'Sending…' : 'Send reset link'}
          </ActionButton>
        </form>
      )}
      <p className="lone">
        <Link to="/login">Back to sign in</Link>
      </p>
    </section>
  )
}

export function ResetPasswordPage() {
  useTitle('Choose a new password')
  const { refresh } = useAuth()
  const navigate = useNavigate()
  const [token] = useState(tokenFromHash)
  const [password, setPassword] = useState('')
  useEffect(clearHash, [])
  const { error, busy, submit } = useSubmit(
    async () => {
      await api.confirmReset(token, password)
      await refresh()
    },
    () => navigate('/'),
  )
  if (!token) {
    return (
      <section className="auth-card">
        <h1>Choose a new password</h1>
        <FormError message="This link is incomplete. Open the link from your email again." />
        <p className="lone">
          <Link to="/forgot-password">Ask for a new link</Link>
        </p>
      </section>
    )
  }
  return (
    <section className="auth-card">
      <h1>Choose a new password</h1>
      <p className="muted">This signs you out on every other device.</p>
      <form onSubmit={submit} noValidate>
        <Field
          label="New password"
          name="password"
          error={fieldError(error, 'password')}
          type="password"
          autoComplete="new-password"
          required
          minLength={10}
          maxLength={128}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          hint="At least 10 characters."
        />
        <FormError message={formError(error, ['password'])} />
        <ActionButton className="primary" busy={busy}>
          {busy ? 'Saving…' : 'Save password'}
        </ActionButton>
      </form>
    </section>
  )
}
