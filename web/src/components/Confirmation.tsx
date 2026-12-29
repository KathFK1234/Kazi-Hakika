import { useId, useState, type FormEvent } from 'react'
import { api, type AdminRole, type BoardRole } from '../api'
import { askFirst } from '../askFirst'
import { errorMessage } from '../errors'
import { ActionButton } from './ActionButton'
import { CheckList } from './Checks'
import { FormError } from './Field'

const flagsOf = (role: BoardRole) => role.checks.filter((c) => c.result === 'flag')

/** On a role a moderator confirmed, for everyone: beside the label, which stays
 *  as the checks left it, and with any red flag in sight. */
export function Confirmed({ role }: { role: BoardRole }) {
  const reason = role.confirmed_by_moderator?.reason
  if (!reason) return null
  return (
    <div className="notice">
      <p>
        <strong>A moderator checked and confirmed this role.</strong> Their reason: {reason}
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
  const [looked, setLooked] = useState(false)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const flags = flagsOf(role)
  const confirmed = Boolean(role.confirmed_by_moderator)

  if (!confirmed && role.status !== 'unverified' && role.status !== 'flagged') return null

  async function send(change: () => Promise<AdminRole>, message: string) {
    setError(null)
    setBusy(true)
    try {
      onDone(await change(), message)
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
          : `"${role.title}" keeps its label, without the line about a moderator.`,
      yes: 'Take it back',
    })
    if (sure) await send(() => api.takeBackConfirmation(role.id), `${role.title}: confirmation taken back.`)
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
    await send(() => api.confirmRole(role, why), `${role.title}: confirmed. It's on the board as Unverified, with your reason.`)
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
      <p>What didn&apos;t pass:</p>
      <CheckList checks={role.checks.filter((c) => c.result !== 'pass')} />
      <label className="check">
        <input type="checkbox" checked={looked} onChange={(e) => setLooked(e.target.checked)} />I checked this role myself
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
          This reason is public, without your name. 10 to 300 characters. The label and the checks stay as they are.
        </p>
      </div>
      <FormError message={error} />
      <ActionButton busy={busy} aria-label={`Confirm ${role.title}`}>
        Confirm
      </ActionButton>
    </form>
  )
}
