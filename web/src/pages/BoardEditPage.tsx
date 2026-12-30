import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, Navigate, useParams } from 'react-router'
import { api, type AdminRole, type BoardRole, type BoardPostInput, type RoleInput } from '../api'
import { useAuth } from '../auth-context'
import { ActionButton } from '../components/ActionButton'
import { Confirmed, ConfirmRole, RoleChecks } from '../components/Confirmation'
import { FormError } from '../components/Field'
import { LoadFailed } from '../components/LoadFailed'
import { Loading } from '../components/Loading'
import { AdFields, RoleFields } from '../components/RoleFields'
import { errorMessage, formError, toProblem, type Problem } from '../errors'
import { halfTypedDate, ROLE_FIELDS } from '../roleFields'
import { useNewest } from '../useNewest'
import { useTitle } from '../useTitle'
import { RoleSummary } from './BoardPostPage'

function fieldsOf(role: BoardRole): RoleInput {
  const { title, company_name, job_url, location, remote, deadline } = role
  return { title, company_name, job_url, location, remote, deadline }
}

const NO_AD = { ad_text: '', agency_name: null }
const FIELDS = [...ROLE_FIELDS, 'agency_name'] as const

/** About the role as it is on the board, so apart from the form. */
function Confirming({ role, found = false, onDone }: { role: BoardRole; found?: boolean; onDone: (role: AdminRole, message: string) => void }) {
  if (!role.confirmed_by_moderator && role.status !== 'unverified' && role.status !== 'flagged') return null
  return (
    <section className="after-form" aria-labelledby="confirm-h">
      <h2 id="confirm-h">Confirm this role yourself</h2>
      <p className="hint">
        This is about the role as it is saved now, not about changes above. It ends if the link or the company changes, or
        if a later check finds a new warning or red flag.
      </p>
      {found && role.confirmed_by_moderator && (
        <>
          <Confirmed role={role} />
          <RoleChecks role={role} />
        </>
      )}
      <ConfirmRole role={role} onDone={onDone} />
    </section>
  )
}

export function BoardEditPage() {
  useTitle('Edit a role')
  const { me } = useAuth()
  const { id = '' } = useParams()
  // As it was when it was opened: the server saves only if it still is.
  const [before, setBefore] = useState<RoleInput | null>(null)
  const [stored, setStored] = useState<BoardRole | null>(null)
  const [form, setForm] = useState<BoardPostInput | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<{ role: AdminRole; message: string } | null>(null)
  // Goes up when the fields are filled in anew: a date somebody only half typed
  // is something the browser keeps to itself, so its field has to be a new one.
  const [filled, setFilled] = useState(0)
  const [resetting, setResetting] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const newest = useNewest()

  const load = useCallback(
    () =>
      newest(
        api.boardRole(id),
        (role) => {
          setStored(role)
          setBefore(fieldsOf(role))
          setForm({ ...fieldsOf(role), ...NO_AD })
          setFilled((n) => n + 1)
          setFailed(null)
          setProblem(null)
        },
        (e) => {
          setFailed(errorMessage(e))
          throw e
        },
      ).then(
        () => true,
        () => false,
      ),
    [id, newest],
  )
  useEffect(() => {
    if (me?.is_admin) void load()
  }, [me?.is_admin, load])

  if (!me?.is_admin) return <Navigate to="/" replace />

  async function startAgain() {
    setNotice(null)
    setFailed(null)
    setResetting(true)
    if (await load()) {
      setNotice("The fields show what's on the board now. Nothing you typed was saved.")
      // The fields are above the button, on a phone out of sight.
      heading.current?.focus()
    }
    setResetting(false)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!form || !before) return
    setNotice(null)
    const half = halfTypedDate(event.currentTarget)
    if (half) return setProblem(half)
    setBusy(true)
    setProblem(null)
    setFailed(null)
    try {
      setResult(await api.editRole(id, form, before))
    } catch (e) {
      setProblem(toProblem(e))
    } finally {
      setBusy(false)
    }
  }

  const back = (
    <p className="lone">
      <Link to="/board">← Board</Link> · <Link to="/admin">Moderation</Link>
    </p>
  )

  if (result) {
    return (
      <section className="form-page">
        {back}
        <h1>Edit a role</h1>
        <p role="status">{result.message}</p>
        <RoleSummary role={result.role} />
        <h2>What the checks found</h2>
        <RoleChecks role={result.role} />
        <Confirming role={result.role} onDone={(role, message) => setResult({ role, message })} />
      </section>
    )
  }

  return (
    <section className="form-page">
      {back}
      <h1 ref={heading} tabIndex={-1}>
        Edit a role
      </h1>
      {notice && <p role="status">{notice}</p>}
      {failed && !form && <LoadFailed message={failed} onRetry={() => void load()} />}
      {!failed && !form && <Loading />}
      {form && (
        <form onSubmit={submit} noValidate>
          <RoleFields key={filled} form={form} onChange={(change) => setForm((f) => f && { ...f, ...change })} problem={problem} />
          <AdFields
            form={form}
            onChange={(change) => setForm((f) => f && { ...f, ...change })}
            problem={problem}
            label="The ad's text (optional)"
            hint="Paste it to run the checks on fees, personal email addresses and WhatsApp-only contact again. We use it once and then discard it: it isn't saved or shown. If you change the link and leave this empty, those checks go back to not checked."
          />
          <p className="hint">
            The label comes from the checks. If you change the link or the company, the checks that depend on it run again.
            Roles people saved to their own tracker stay as they are.
          </p>
          <FormError message={formError(problem, FIELDS) ?? failed} />
          <div className="form-actions">
            <ActionButton className="primary" busy={busy}>
              {busy ? 'Saving… (up to 10 seconds)' : 'Save changes'}
            </ActionButton>
            <ActionButton type="button" busy={resetting || busy} onClick={() => void startAgain()}>
              {resetting ? 'Loading…' : "Start again from what's on the board"}
            </ActionButton>
          </div>
        </form>
      )}
      {stored && form && (
        <Confirming
          role={stored}
          found
          onDone={(role, message) => {
            setStored(role)
            setNotice(message)
            heading.current?.focus()
          }}
        />
      )}
    </section>
  )
}
