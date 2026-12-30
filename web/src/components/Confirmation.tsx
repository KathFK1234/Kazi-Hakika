import { useId, useState, type FormEvent } from 'react'
import { api, type AdminRole, type BoardRole } from '../api'
import { askFirst } from '../askFirst'
import { errorMessage } from '../errors'
import { ActionButton } from './ActionButton'
import { CheckList } from './Checks'
import { FormError } from './Field'

const flagsOf = (role: BoardRole) => role.checks.filter((c) => c.result === 'flag')

const SAID = 'A moderator checked and confirmed this role.'

/** What the checks of a role on the board found. If a moderator confirmed it, what
 *  didn't pass comes first and apart, with their word on it: it never looks passed. */
export function RoleChecks({ role }: { role: BoardRole }) {
  const reason = role.confirmed_by_moderator?.reason
  if (!reason || flagsOf(role).length > 0) return <CheckList checks={role.checks} notes={role.notes} />
  const open = role.checks.filter((c) => c.result !== 'pass')
  return (
    <>
      {open.length > 0 && <CheckList title="Couldn't be verified automatically" checks={open} />}
      <p className="notice">
        <strong>{SAID}</strong> Their reason: {reason}
      </p>
      <CheckList title="Passed automatically" checks={role.checks.filter((c) => c.result === 'pass')} notes={role.notes} />
    </>
  )
}

/** A confirmed role with a red flag stays unverified, and both are in sight without opening anything. */
export function Confirmed({ role }: { role: BoardRole }) {
  const reason = role.confirmed_by_moderator?.reason
  if (!reason || flagsOf(role).length === 0) return null
  return (
    <div className="notice">
      <p>
        <strong>{SAID}</strong> Their reason: {reason}
      </p>
      {flagsOf(role).map((c) => (
        <p key={c.id}>
          <strong>The automatic checks found a red flag.</strong> {c.detail}
        </p>
      ))}
    </div>
  )
}

/** For a moderator: say a role is real although the checks didn't pass it, or take that back. */
export function ConfirmRole({
  role,
  onDone,
}: {
  role: BoardRole & Pick<Partial<AdminRole>, 'confirmed'>
  onDone: (role: AdminRole, message: string) => void
}) {
  const id = useId()
  // The tick is for the role as it was looked at: loaded again and different, it goes.
  const inSight = [role.job_url, role.company_name, ...role.checks.map((c) => `${c.id} ${c.result} ${c.detail}`)].join('\n')
  const [lookedAt, setLookedAt] = useState<string | null>(null)
  const looked = lookedAt === inSight
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const flags = flagsOf(role)
  const confirmed = Boolean(role.confirmed_by_moderator)

  if (!confirmed && role.status !== 'unverified' && role.status !== 'flagged') return null

  async function send(change: () => Promise<AdminRole>, message: (now: AdminRole) => string) {
    setError(null)
    setBusy(true)
    try {
      const now = await change()
      onDone(now, message(now))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  async function takeBack() {
    const sure = await askFirst({
      title: 'Take back the confirmation?',
      text:
        flags.length > 0 && role.status !== 'hidden'
          ? `"${role.title}" is flagged again and goes from the board.`
          : `"${role.title}" goes back to the label its automatic checks gave it.`,
      yes: 'Take it back',
    })
    if (sure) await send(() => api.takeBackConfirmation(role.id), () => `${role.title}: confirmation taken back.`)
  }

  async function confirm(event: FormEvent) {
    event.preventDefault()
    setError(null)
    const why = reason.trim().replace(/\s+/g, ' ')
    if (!looked) return setError('Tick "I checked this role myself" first.')
    if (why.length < 10) return setError('Give a reason of at least 10 characters.')
    if (flags.length > 0) {
      const sure = await askFirst({
        title: 'Put a role flagged as a likely scam on the board?',
        text: `The checks found: ${flags.map((c) => c.detail).join(' ')} Everyone will see this beside your reason.`,
        yes: 'Confirm it anyway',
      })
      if (!sure) return
    }
    await send(
      () => api.confirmRole(role, why),
      (now) =>
        `${role.title}: confirmed. It's on the board as ${now.status === 'verified' ? 'Verified, with' : 'Unverified, with the red flag and'} your reason.`,
    )
  }

  if (confirmed) {
    return (
      <div>
        {role.confirmed && (
          <p className="hint">
            Confirmed by {role.confirmed.by ?? 'a moderator who has left'} on {new Date(role.confirmed.at).toLocaleString()}
          </p>
        )}
        <FormError message={error} />
        <ActionButton type="button" busy={busy} aria-label={`Take back the confirmation of ${role.title}`} onClick={() => void takeBack()}>
          Take back the confirmation
        </ActionButton>
      </div>
    )
  }

  return (
    <form onSubmit={(e) => void confirm(e)} noValidate>
      <CheckList title="What didn't pass" checks={role.checks.filter((c) => c.result !== 'pass')} />
      <label className="check">
        <input type="checkbox" checked={looked} onChange={(e) => setLookedAt(e.target.checked ? inSight : null)} />I checked this role myself
      </label>
      <div className="field">
        <label htmlFor={`${id}-why`}>Why it&apos;s real</label>
        <textarea
          id={`${id}-why`}
          rows={3}
          maxLength={300}
          required
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          aria-describedby={`${id}-hint`}
        />
        <p className="hint" id={`${id}-hint`}>
          This reason is public, without your name. 10 to 300 characters.{' '}
          {flags.length > 0
            ? 'With a red flag the role stays Unverified, and everyone sees the flag.'
            : "The role is then shown as Verified, with your reason beside what couldn't be verified automatically."}
        </p>
      </div>
      <FormError message={error} />
      <ActionButton busy={busy} aria-label={`Confirm ${role.title}`}>
        Confirm
      </ActionButton>
    </form>
  )
}
