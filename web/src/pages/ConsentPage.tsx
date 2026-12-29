import { useEffect, useId, useMemo, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { api, ApiError, SCOPE_LABELS, type ConsentInfo, type ConsentParams, type Scope } from '../api'
import { useAuth } from '../auth-context'
import { FormError } from '../components/Field'
import { errorMessage } from '../errors'
import { useFeatures } from '../features'
import { leaveTo } from '../leave'
import { useSettled } from '../useSettled'
import { useTitle } from '../useTitle'
import { Loading } from '../components/Loading'
import { ActionButton } from '../components/ActionButton'

const NAMES = [
  'client_id',
  'redirect_uri',
  'response_type',
  'code_challenge',
  'code_challenge_method',
  'scope',
  'resource',
  'state',
] as const

/** The app's request, or null if it sent something twice (OAuth forbids it). */
function readParams(search: string): ConsentParams | null {
  const query = new URLSearchParams(search)
  const params: ConsentParams = {}
  for (const name of NAMES) {
    const values = query.getAll(name)
    if (values.length > 1) return null
    if (values.length === 1) params[name] = values[0]
  }
  return params
}

type Problem = { message: string; returnTo: string | null }

function toProblem(error: unknown): Problem {
  if (error instanceof ApiError && (error.status === 404 || error.status === 405)) {
    return { message: "Connecting AI apps isn't switched on yet.", returnTo: null }
  }
  const detail = error instanceof ApiError ? error.detail : undefined
  if (detail && typeof detail === 'object' && 'message' in detail) {
    const { message, return_to } = detail as { message: string; return_to: string | null }
    return { message, returnTo: return_to }
  }
  return { message: errorMessage(error), returnTo: null }
}

/** Where an AI app sends people to allow (or refuse) it into their account. */
export function ConsentPage() {
  useTitle('Connect an AI app')
  const { search } = useLocation()
  // One request, one page: Back to another app's request must start afresh,
  // not keep this app's name and ticks.
  return <Request key={search} search={search} />
}

function Request({ search }: { search: string }) {
  const params = useMemo(() => readParams(search), [search])
  const [info, setInfo] = useState<ConsentInfo | null>(null)
  const [problem, setProblem] = useState<Problem | null>(null)

  useEffect(() => {
    if (!params) return
    let active = true
    api.consentRequest(params).then(
      (i) => {
        if (active) setInfo(i)
      },
      (e: unknown) => {
        if (active) setProblem(toProblem(e))
      },
    )
    return () => {
      active = false
    }
  }, [params])

  if (!params) return <CantConnect problem={{ message: 'The app sent a request we could not read.', returnTo: null }} />
  if (problem) return <CantConnect problem={problem} />
  if (!info) return <Loading />
  return <Consent info={info} params={params} />
}

function CantConnect({ problem }: { problem: Problem }) {
  return (
    <section className="auth-card">
      <h1>We couldn&apos;t connect this app</h1>
      <FormError message={problem.message} />
      <p>Nothing was shared.</p>
      {problem.returnTo && (
        <p>
          <button type="button" onClick={() => leaveTo(problem.returnTo ?? '')}>
            Go back to the app
          </button>
        </p>
      )}
      <p>
        <Link to="/applications">Go to your applications</Link>
      </p>
    </section>
  )
}

function Consent({ info, params }: { info: ConsentInfo; params: ConsentParams }) {
  const { me, logout } = useAuth()
  const { dira } = useFeatures()
  const navigate = useNavigate()
  const { pathname, search } = useLocation()
  // Only reading starts ticked: anything that writes is the person's to add.
  const [ticked, setTicked] = useState<Scope[]>(info.scopes.filter((s) => s === 'tracker:read'))
  // Reading the most private things and posting in public, together.
  const risky = ticked.includes('board:write') && ticked.includes('compass:read')
  const needId = useId()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [leaving, setLeaving] = useState(false)
  const settled = useSettled()

  function toggle(scope: Scope, on: boolean) {
    setTicked((list) => {
      const next = on ? [...list, scope] : list.filter((s) => s !== scope)
      // Changing roles means seeing them: updating needs reading.
      if (scope === 'tracker:write' && on && info.scopes.includes('tracker:read') && !next.includes('tracker:read')) {
        next.push('tracker:read')
      }
      return scope === 'tracker:read' && !on ? next.filter((s) => s !== 'tracker:write') : next
    })
  }

  async function decide(approve: boolean) {
    setBusy(true)
    setError(null)
    try {
      const { return_to } = await api.consentDecision({ ...params, approve, scopes: approve ? ticked : [] })
      setLeaving(true)
      leaveTo(return_to)
    } catch (e) {
      setError(toProblem(e).message)
      setBusy(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!settled || ticked.length === 0) return
    void decide(true)
  }

  if (leaving) {
    return (
      <section className="auth-card">
        <h1>Going back to the app</h1>
        <p role="status">You can close this tab if it stays open.</p>
      </section>
    )
  }

  return (
    <section className="auth-card consent">
      <h1>Connect an AI app?</h1>
      <p>
        An app that calls itself {/* bdi: a right-to-left name can't rearrange our words around it. */}
        <strong>
          <bdi>{info.client_name}</bdi>
        </strong> wants to use your Kazi
        Hakika account. Your answer goes to:
      </p>
      <p className="consent-host">{info.redirect_host}</p>
      {info.loopback ? (
        <p className="notice">
          That is a program running on this computer. Only continue if you started this yourself, just now.
        </p>
      ) : (
        <p className="notice">
          We haven&apos;t checked this app. Only continue if you know that address and started this yourself, just now.
        </p>
      )}
      <form onSubmit={submit}>
        <fieldset className="consent-scopes">
          <legend>It may</legend>
          {info.scopes.some((s) => s !== 'tracker:read') && (
            <p className="hint">Tick only what you want it to do. Leave the rest unticked, or add it later by connecting again.</p>
          )}
          {info.scopes.map((scope) => (
            <label className="check" key={scope}>
              <input
                type="checkbox"
                checked={ticked.includes(scope)}
                onChange={(e) => toggle(scope, e.target.checked)}
              />
              <span>
                <strong>{SCOPE_LABELS[scope].label}</strong>
                <br />
                <span className="hint">{SCOPE_LABELS[scope].detail}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <p className="hint">
          It can never apply for you, email employers, delete anything, or see your email or password.{' '}
          {info.scopes.includes('compass:read')
            ? 'It sees your Dira check-ins and entries only if you tick that.'
            : dira && "It can't see your Dira check-ins or entries."}{' '}
          What it reads goes to that app&apos;s company, which may be outside Kenya, under its own terms, not ours (
          <a href="/privacy" target="_blank" rel="noopener">
            how your data is used, in a new tab
          </a>
          ). It stays connected until you disconnect it in Settings, or for 30
          days after it last renews its access.
        </p>
        {/* Always there, so a screen reader hears it fill. */}
        <p role="status" id={needId} className={risky ? 'notice' : undefined}>
          {ticked.length === 0 && 'Tick at least one permission to allow this app, or choose “Don’t allow”.'}
          {risky &&
            'With both “Share roles on the public board” and “Read your Dira check-ins” ticked, a job ad or page the app reads could trick it into posting your check-ins or entries on the public board, where anyone can see them. Tick both only if you need both.'}
        </p>
        <FormError message={error} />
        <div className="form-actions">
          <ActionButton type="button" busy={busy} onClick={() => void decide(false)}>
            Don&apos;t allow
          </ActionButton>
          {/* aria-disabled, not disabled: a disabled button drops keyboard focus. */}
          <ActionButton
            className="primary"
            busy={busy}
            aria-disabled={!settled || ticked.length === 0}
            aria-describedby={ticked.length === 0 ? needId : undefined}
          >
            {busy ? 'Connecting…' : 'Allow'}
          </ActionButton>
        </div>
      </form>
      <p className="hint">
        Signed in as {me?.handle_chosen ? me.handle : me?.email}.{' '}
        <button
          type="button"
          className="link inline"
          onClick={() => {
            setError(null)
            logout().then(
              () => navigate('/login', { state: { from: pathname + search } }),
              () => setError("We couldn't sign you out. Please try again."),
            )
          }}
        >
          Use another account
        </button>
      </p>
    </section>
  )
}
