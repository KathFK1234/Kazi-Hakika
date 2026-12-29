import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent } from 'react'
import { askFirst } from '../askFirst'
import { api, type DailyCount, type Invite, type Invites } from '../api'
import { formatDate, todayIso } from '../dates'
import { errorMessage } from '../errors'
import { useFeatures } from '../features'
import { useNewest } from '../useNewest'
import { FormError } from './Field'
import { ActionButton } from './ActionButton'

const day = (iso: string) => formatDate(todayIso(new Date(iso)))

export function InvitesPanel() {
  const id = useId()
  const { invite_only } = useFeatures()
  const [data, setData] = useState<Invites | null>(null)
  const [uses, setUses] = useState('1')
  const [days, setDays] = useState('30')
  const [made, setMade] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const [error, setError] = useState<string | null>(null)

  const newest = useNewest()
  const load = useCallback(() => newest(api.invites(), setData, (e) => setError(errorMessage(e))), [newest])
  useEffect(() => void load(), [load])

  async function create(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    setMade(null)
    try {
      const { code } = await api.createInvite(Number(uses), Number(days))
      setMade(code)
      await load()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  async function revoke(invite: Invite) {
    if (!(await askFirst({ title: 'Stop this code working?', text: 'Accounts it let in stay.', yes: 'Stop it' }))) return
    setError(null)
    try {
      await api.revokeInvite(invite.id)
      // The button that had focus is gone. The page stays where it is.
      heading.current?.focus({ preventScroll: true })
      await load()
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const live = data?.items.filter((i) => new Date(i.expires_at) > new Date() && i.used_count < i.max_uses) ?? []
  return (
    <section className="settings-like" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`} ref={heading} tabIndex={-1}>
        Invites
      </h2>
      <p>
        {invite_only ? 'Only people with a code can sign up.' : 'Anyone can sign up: codes aren’t asked for until INVITE_ONLY is set.'}{' '}
        {data && `${data.places_left} of ${data.max_places} places are left to give out.`}
      </p>
      <form onSubmit={create}>
        <div className="field-row">
          <div className="field">
            <label htmlFor={`${id}-uses`}>People it lets in</label>
            <input id={`${id}-uses`} type="number" inputMode="numeric" min={1} max={50} required value={uses} onChange={(e) => setUses(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-days`}>Days it works for</label>
            <input id={`${id}-days`} type="number" inputMode="numeric" min={1} max={90} required value={days} onChange={(e) => setDays(e.target.value)} />
          </div>
        </div>
        <ActionButton busy={busy}>Make a code</ActionButton>
      </form>
      <FormError message={error} />
      <div role="status">
        {made && (
          <p className="notice">
            <strong>{made}</strong>
            <br />
            Copy it now: it can&apos;t be shown again. As a link: {`${window.location.origin}/signup#invite=${made}`}
          </p>
        )}
      </div>
      {live.length > 0 && (
        <ul className="entries">
          {live.map((i) => (
            <li key={i.id}>
              Made for {i.max_uses}, used by {i.used_count}, works until {day(i.expires_at)}
              <span className="entry-actions">
                <button type="button" className="link" aria-label={`Stop the code that works until ${day(i.expires_at)}, used by ${i.used_count} of ${i.max_uses}`} onClick={() => void revoke(i)}>
                  Stop it
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

const NAMES: Record<string, string> = {
  sign_up: 'Sign-ups',
  application_added: 'Applications added',
  board_post: 'Roles shared',
  check: 'Jobs checked',
}
const nameOf = (name: string) => NAMES[name] ?? name.replace(/^tool:/, 'AI tool: ').replaceAll('_', ' ')

export function CountsPanel() {
  const id = useId()
  const { counts } = useFeatures()
  const [rows, setRows] = useState<DailyCount[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.dailyCounts().then(setRows, (e: unknown) => setError(errorMessage(e)))
  }, [])

  const { names, days } = useMemo(() => {
    const all = rows ?? []
    return {
      names: [...new Set(all.map((r) => r.name))].sort((a, b) => Number(a.includes(':')) - Number(b.includes(':')) || a.localeCompare(b)),
      days: [...new Set(all.map((r) => r.day))],
    }
  }, [rows])
  const count = (day: string, name: string) => rows?.find((r) => r.day === day && r.name === name)?.count ?? 0
  const total = (name: string) => (rows ?? []).filter((r) => r.name === name).reduce((sum, r) => sum + r.count, 0)

  return (
    <section className="settings-like" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`}>Use, the last 30 days</h2>
      <p className="hint">Totals a day. They hold nothing about anyone, and Dira is never counted.</p>
      {!counts && <p className="muted">Counting is off (DAILY_COUNTS_ENABLED). Nothing new is added until it is switched on.</p>}
      <FormError message={error} />
      {rows?.length === 0 && <p className="muted">Nothing yet.</p>}
      {names.length > 0 && (
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Totals a day, scrolls sideways">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Day</th>
                {names.map((n) => (
                  <th key={n} scope="col">
                    {nameOf(n)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">All 30 days</th>
                {names.map((n) => (
                  <td key={n}>{total(n)}</td>
                ))}
              </tr>
              {days.map((d) => (
                <tr key={d}>
                  <th scope="row">{formatDate(d)}</th>
                  {names.map((n) => (
                    <td key={n}>{count(d, n)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
