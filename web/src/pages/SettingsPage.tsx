import { useTitle } from '../useTitle'
import { startTransition, useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Link, NavLink, useNavigate } from 'react-router'
import { api, type CheckinInterval, type DigestPreview, type DiraSettings } from '../api'
import { useAuth } from '../auth-context'
import { Field, FormError } from '../components/Field'
import { ThemeChoice } from '../components/ThemeSwitch'
import { errorMessage, fieldError, formError, toProblem, type Problem } from '../errors'
import { dueLabel, formatDate } from '../dates'
import { useFeatures } from '../features'

export type SettingsPart = 'account' | 'reminders' | 'data'
const TITLES: Record<SettingsPart, string> = {
  account: 'Settings',
  reminders: 'Reminders, Settings',
  data: 'Apps and data, Settings',
}

export function SettingsPage({ part = 'account' }: { part?: SettingsPart }) {
  useTitle(TITLES[part])
  const { me, refresh, forget } = useAuth()
  const { dira } = useFeatures()
  const navigate = useNavigate()
  const [preview, setPreview] = useState<DigestPreview | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const noticeRef = useRef<HTMLParagraphElement>(null)
  const [confirm, setConfirm] = useState('')
  const [removePosts, setRemovePosts] = useState(false)
  const [deleting, setDeleting] = useState(false)
  // Saved here, even if reloading the account then hiccups.
  const [savedHandle, setSavedHandle] = useState<string | null>(null)

  useEffect(() => {
    if (part !== 'reminders') return
    let active = true
    api.digestPreview().then(
      (next) => active && setPreview(next),
      (e: unknown) => active && setError(errorMessage(e)),
    )
    return () => {
      active = false
    }
  }, [part, me?.reminder_opt_in, me?.email_verified])

  if (!me) return null
  const handle = me.handle_chosen ? me.handle : savedHandle
  // What the delete form asks for: the handle, or the temporary name until there is one.
  const confirmAs = handle ?? me.handle

  // What was said about one part doesn't follow to the next.
  function hush() {
    setNotice(null)
    setError(null)
  }

  async function toggleReminders(on: boolean) {
    setError(null)
    try {
      await api.updateSettings(on)
      await refresh()
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  // The form goes away once it is saved: say so where focus can land.
  async function chosen(saved: string) {
    setSavedHandle(saved)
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

  async function deleteAccount(event: FormEvent) {
    event.preventDefault()
    setDeleting(true)
    setError(null)
    try {
      await api.deleteAccount(confirm, removePosts)
      // Together (moving page is a transition too): signed out but still here,
      // they would be sent to /login.
      navigate('/goodbye')
      startTransition(forget)
    } catch (e) {
      setError(errorMessage(e))
      setDeleting(false)
    }
  }

  return (
    <div className="settings">
      <h1>Settings</h1>
      <nav aria-label="Settings" className="tabs" onClick={hush}>
        <NavLink to="/settings" end>
          Account
        </NavLink>
        <NavLink to="/settings/reminders">Reminders</NavLink>
        <NavLink to="/settings/data">Apps and data</NavLink>
      </nav>
      <FormError message={error} />
      <p role="status" ref={noticeRef} tabIndex={-1}>
        {notice}
      </p>

      {part === 'account' && (
        <>
          <section aria-labelledby="account-h">
            <h2 id="account-h">Account</h2>
            <dl>
              <dt>Email</dt>
              <dd>
                {me.email} {me.email_verified ? <span className="badge ok">confirmed</span> : <span className="badge warn">not confirmed</span>}
              </dd>
              <dt>Handle</dt>
              <dd>{handle ?? (me.email_verified ? 'Not chosen yet' : 'You can choose one once your email is confirmed')}</dd>
            </dl>
            {handle === null && me.email_verified && <ChooseHandle onChosen={chosen} />}
            {!me.email_verified && (
              <button type="button" onClick={resend}>
                Send a new confirmation link
              </button>
            )}
          </section>
          <section aria-labelledby="colours-h">
            <h2 id="colours-h">Colours</h2>
            <ThemeChoice />
          </section>
        </>
      )}

      {part === 'reminders' && (
        <>
          <section aria-labelledby="reminders-h">
            <h2 id="reminders-h">Reminders</h2>
            <label className="check">
              <input type="checkbox" checked={me.reminder_opt_in} onChange={(e) => void toggleReminders(e.target.checked)} />
              Email me one digest each morning when deadlines are in the next 3 days
            </label>
            {preview && (
              <div className="preview">
                <h3>Next digest</h3>
                {preview.will_send ? (
                  <ul>
                    {/* By place: nothing else about two roles has to differ. */}
                    {preview.items.map((i, place) => (
                      <li key={place}>
                        {i.role_title} at {i.company_name}: {dueLabel(i.deadline)}
                      </li>
                    ))}
                    {preview.more && <li>and more: see your tracker</li>}
                  </ul>
                ) : (
                  <ul className="muted">
                    {preview.reasons.map((r) => (
                      <li key={r}>{r}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </section>

          {dira && <CheckinSettings />}
        </>
      )}

      {part === 'data' && (
        <>
          <section aria-labelledby="apps-h">
            <h2 id="apps-h">Connected apps</h2>
            <p>See which AI apps you have allowed into your account, and disconnect them.</p>
            <Link className="button" to="/connected-apps">
              Manage connected apps
            </Link>
          </section>

          <section aria-labelledby="export-h">
            <h2 id="export-h">Your data</h2>
            <p>
              Download everything we hold about you: your account details, every application and its stage history, the
              roles you shared on the board, the reports you filed, your Dira check-ins, entries and map, if any, and the apps you connected, as JSON.
            </p>
            <a className="button" href="/api/account/export" download>
              Download my data
            </a>
          </section>

          <section aria-labelledby="delete-h" className="danger-zone">
            <h2 id="delete-h">Delete account</h2>
            <p>
              This permanently deletes your account, every application and its history. It can't be undone, so download your data first.
              Roles you shared on the board stay up, shown as posted by deleted-user, unless you tick the box below.
            </p>
            <p>
              If a role you shared was ever up on the board, nobody can choose your handle for 12 months, you included, so
              no one can pass as you. For that we keep only a scrambled code of the handle and the day it ends.
            </p>
            <form onSubmit={deleteAccount}>
              <Field
                label={
                  handle !== null
                    ? `Type your handle (${handle}) to confirm`
                    : // No handle chosen yet: the account's temporary name stands in for it.
                      `Type your account's temporary name (${confirmAs}) to confirm`
                }
                autoComplete="off"
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
              />
              <label className="check">
                <input type="checkbox" checked={removePosts} onChange={(e) => setRemovePosts(e.target.checked)} />
                Also delete the roles I shared on the board
              </label>
              <button className="danger" disabled={deleting || confirm.trim().toLowerCase() !== confirmAs}>
                {deleting ? 'Deleting…' : 'Delete my account for good'}
              </button>
            </form>
          </section>
        </>
      )}
    </div>
  )
}

export function GoodbyePage() {
  useTitle('Account deleted')
  return (
    <section className="auth-card">
      <h1>Your account is deleted</h1>
      <p>Your account and everything in your tracker are gone. Thank you for trying us, and good luck with your search.</p>
    </section>
  )
}

function CheckinSettings() {
  const [current, setCurrent] = useState<DiraSettings | null>(null)
  const [weeks, setWeeks] = useState('')
  const [target, setTarget] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  useEffect(() => {
    api.dira().then(
      (d) => {
        setCurrent(d.settings)
        setWeeks(d.settings.checkin_interval_weeks ? String(d.settings.checkin_interval_weeks) : '')
        setTarget(d.settings.weekly_target ? String(d.settings.weekly_target) : '')
      },
      (e: unknown) => setError(errorMessage(e)),
    )
  }, [])

  async function save(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setNotice(null)
    try {
      const next = await api.updateDiraSettings(
        weeks ? (Number(weeks) as CheckinInterval) : null,
        weeks && target ? Number(target) : null,
      )
      setCurrent(next)
      setNotice(
        next.checkin_interval_weeks
          ? `Saved. Next check-in from ${formatDate(next.next_checkin_on ?? '')}.`
          : 'Saved. Check-ins are off.',
      )
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  return (
    <section aria-labelledby="checkins-h">
      <h2 id="checkins-h">Career check-ins</h2>
      <p>
        Every few weeks, a short check-in on where you want your career to go. Off unless you turn it on. One reminder
        per check-in, inside the morning email when you get one that day.
      </p>
      <form onSubmit={save}>
        <div className="field">
          <label htmlFor="checkin-interval">Check-ins</label>
          <select id="checkin-interval" disabled={current === null} value={weeks} onChange={(e) => setWeeks(e.target.value)}>
            <option value="">Off</option>
            <option value="4">Every 4 weeks</option>
            <option value="6">Every 6 weeks</option>
            <option value="8">Every 8 weeks</option>
          </select>
        </div>
        {weeks && (
          <Field
            label="Weekly target of well-fit applications (optional)"
            type="number"
            inputMode="numeric"
            min={1}
            max={20}
            hint="Shown on your Dira page as a gentle guide. Leave empty for none."
            value={target}
            onChange={(e) => setTarget(e.target.value)}
          />
        )}
        <FormError message={error} />
        {notice && <p role="status">{notice}</p>}
        <button disabled={current === null}>Save check-in settings</button>
      </form>
    </section>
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
          <button type="button" className="primary" disabled={busy} onClick={save}>
            {busy ? 'Saving…' : 'Yes, save it'}
          </button>
          <button type="button" disabled={busy} onClick={goBack}>
            Go back
          </button>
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
