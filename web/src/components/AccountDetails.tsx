import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { api } from '../api'
import { useAuth } from '../auth-context'
import { errorMessage, fieldError, formError, toProblem, type Problem } from '../errors'
import { Field, FormError } from './Field'
import { ActionButton } from './ActionButton'

type Props = {
  /** The chosen handle, or null without one. */
  handle: string | null
  /** A handle was saved: it holds even if reloading the account then hiccups. */
  onHandle: (handle: string) => void
}

/** Email and handle, and what is still to do about them. */
export function AccountDetails({ handle, onHandle }: Props) {
  const { me, refresh } = useAuth()
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const noticeRef = useRef<HTMLParagraphElement>(null)
  if (!me) return null

  // The form goes away once it is saved: say so where focus can land.
  async function chosen(saved: string) {
    onHandle(saved)
    setNotice(`Your handle is ${saved}.`)
    noticeRef.current?.focus()
    await refresh()
  }

  async function resend() {
    setError(null)
    try {
      setNotice((await api.resendVerification()).detail)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  return (
    <div className="account-details">
      <dl>
        <dt>Email</dt>
        <dd>
          {me.email} {me.email_verified ? <span className="badge ok">confirmed</span> : <span className="badge warn">not confirmed</span>}
        </dd>
        <dt>Handle</dt>
        <dd>{handle ?? (me.email_verified ? 'Not chosen yet' : 'You can choose one once your email is confirmed')}</dd>
      </dl>
      <FormError message={error} />
      <p role="status" ref={noticeRef} tabIndex={-1}>
        {notice}
      </p>
      {handle === null && me.email_verified && <ChooseHandle onChosen={chosen} />}
      {!me.email_verified && (
        <button type="button" onClick={resend}>
          Send a new confirmation link
        </button>
      )}
    </div>
  )
}

/** Once, after the email is confirmed: sign-up never asks, so it can't tell
 * anyone whether an email address has an account. */
function ChooseHandle({ onChosen }: { onChosen: (handle: string) => Promise<unknown> }) {
  const [handle, setHandle] = useState('')
  // Shown once more before it is saved for good, as the server will keep it.
  const [asking, setAsking] = useState(false)
  const [wentBack, setWentBack] = useState(false)
  const [error, setError] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  const noteId = useId()
  const questionId = useId()
  const questionRef = useRef<HTMLParagraphElement>(null)
  const chosen = handle.trim().toLowerCase()

  useEffect(() => {
    if (asking) questionRef.current?.focus()
  }, [asking])

  function ask(event: FormEvent) {
    event.preventDefault()
    if (!/^[a-z0-9_-]{3,30}$/.test(chosen)) {
      setError({ field: 'handle', message: 'Handle: 3 to 30 letters, numbers, - or _.' })
      return
    }
    setError(null)
    setAsking(true)
  }

  function goBack() {
    setWentBack(true)
    setAsking(false)
  }

  async function save() {
    setBusy(true)
    try {
      await onChosen((await api.chooseHandle(chosen)).handle)
    } catch (e) {
      setError(toProblem(e))
      setBusy(false)
      goBack()
    }
  }

  if (asking) {
    return (
      <div role="group" aria-labelledby={questionId} className="choose-handle">
        <p id={questionId} ref={questionRef} tabIndex={-1}>
          Save <strong className="chosen-handle">{chosen}</strong> as your handle for good? Check the spelling: you
          can&apos;t change it afterwards.
        </p>
        <div className="form-actions">
          <ActionButton type="button" className="primary" busy={busy} onClick={save}>
            {busy ? 'Saving…' : 'Yes, save it'}
          </ActionButton>
          <ActionButton type="button" busy={busy} onClick={goBack}>
            Go back
          </ActionButton>
        </div>
      </div>
    )
  }
  return (
    <form onSubmit={ask} noValidate className="choose-handle">
      <p id={noteId}>
        <strong>Your handle is permanent.</strong> Everyone sees it on the board, beside the roles you share. It
        can&apos;t change, so that nobody can leave a bad record behind or pass as someone others knew by that name. If
        you&apos;d rather stay private, don&apos;t use your full name.
      </p>
      <Field
        label="Choose your handle"
        name="handle"
        error={fieldError(error, 'handle')}
        noteId={noteId}
        autoFocus={wentBack}
        autoComplete="nickname"
        autoCapitalize="none"
        spellCheck={false}
        required
        minLength={3}
        maxLength={30}
        pattern="[a-zA-Z0-9_-]{3,30}"
        value={handle}
        onChange={(e) => setHandle(e.target.value)}
        hint="3 to 30 letters, numbers, - or _. Capital letters become small ones."
      />
      <FormError message={formError(error, ['handle'])} />
      <button className="primary">Save handle</button>
    </form>
  )
}
