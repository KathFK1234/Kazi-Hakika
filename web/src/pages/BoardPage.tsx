import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, type BoardRole, type ReportAbout, type ReportReason } from '../api'
import { useAuth } from '../auth-context'
import { roleCheckSummary } from '../checks'
import { StatusBadge } from '../components/Checks'
import { FormError } from '../components/Field'
import { JobLink } from '../components/JobLink'
import { dueLabel } from '../dates'
import { errorMessage } from '../errors'
import { useFeatures } from '../features'
import { useArrival } from '../useArrival'
import { useTitle } from '../useTitle'
import { withdraw } from '../withdraw'
import { Waiting } from '../components/Loading'
import { Confirmed, RoleChecks } from '../components/Confirmation'
import { ActionButton } from '../components/ActionButton'

const REASONS: { value: ReportReason; label: string }[] = [
  { value: 'fee', label: 'It asks for money' },
  { value: 'fake', label: 'The company or role looks fake' },
  { value: 'expired', label: 'The role has closed' },
  { value: 'duplicate', label: 'It is posted twice' },
  { value: 'other', label: 'Something else' },
]

const FILTER_KEYS = ['q', 'location', 'remote', 'due_within_days', 'verified_only'] as const
const TYPING_PAUSE_MS = 500

export function BoardPage() {
  useTitle('Board')
  const { assistant } = useFeatures()
  const { me } = useAuth()
  const [params, setParams] = useSearchParams()
  const [roles, setRoles] = useState<BoardRole[]>([])
  // null: not known, because the search failed.
  const [total, setTotal] = useState<number | null>(0)
  const [nextOffset, setNextOffset] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const setArrival = useArrival()
  const [notice, setNotice] = useState<string | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  // Goes up to ask for the same search again after it failed.
  const [attempt, setAttempt] = useState(0)

  const queryFor = useCallback(
    (offset: number) => {
      const query = new URLSearchParams()
      for (const key of FILTER_KEYS) {
        const value = params.get(key)
        if (value) query.set(key, value)
      }
      query.set('offset', String(offset))
      return query
    },
    [params],
  )

  const moreActive = FILTER_KEYS.some((k) => k !== 'q' && params.get(k))
  const [openAtFirst] = useState(moreActive)
  const moreFilters = useRef<HTMLDetailsElement>(null)
  // The search the form itself just asked for.
  const applied = useRef<string | null>(null)
  // The last search asked for by typing a location, and the wait before the next.
  const typed = useRef<string | null>(null)
  const pause = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(pause.current), [])

  // The fields keep what was typed, so after Back, or the Board link, they
  // are set to the filters in use. Not after the form's own search: someone
  // may still be typing.
  const form = useRef<HTMLFormElement>(null)
  useEffect(() => {
    const own = applied.current === params.toString()
    applied.current = null
    if (own) return
    window.clearTimeout(pause.current)
    // Opened for filters that are in use, never closed under someone's hand.
    if (moreActive && moreFilters.current) moreFilters.current.open = true
    for (const key of FILTER_KEYS) {
      const field = form.current?.elements.namedItem(key)
      const value = params.get(key) ?? ''
      if (field instanceof HTMLInputElement && field.type === 'checkbox') field.checked = value === 'true'
      else if (field instanceof HTMLInputElement || field instanceof HTMLSelectElement) field.value = value
    }
  }, [params, moreActive])

  // Goes up with every new search, so a late "more" knows it's out of date.
  const search = useRef(0)

  // First page for the current filters; a slower, older reply never wins.
  useEffect(() => {
    let active = true
    search.current += 1
    api.listBoard(queryFor(0)).then(
      (page) => {
        if (!active) return
        setRoles(page.items)
        setTotal(page.total)
        setNextOffset(page.next_offset)
        setError(null)
        setLoading(false)
      },
      (e: unknown) => {
        if (!active) return
        // The roles shown answered an earlier search, not this one.
        setRoles([])
        setTotal(null)
        setNextOffset(null)
        setError(errorMessage(e))
        setLoading(false)
      },
    )
    return () => {
      active = false
    }
  }, [queryFor, attempt])

  async function more(offset: number) {
    const mine = search.current
    setLoading(true)
    try {
      const page = await api.listBoard(queryFor(offset))
      if (mine !== search.current) return
      setRoles((prev) => [...prev, ...page.items])
      setNextOffset(page.next_offset)
      if (page.next_offset === null) setArrival(page.items[0]?.id)
      setError(null)
    } catch (e) {
      if (mine === search.current) setError(errorMessage(e))
    } finally {
      if (mine === search.current) setLoading(false)
    }
  }

  function withdrawn(role: BoardRole) {
    setRoles((list) => list.filter((r) => r.id !== role.id))
    setTotal((n) => n && n - 1)
    // Everything after it moved up one place.
    setNextOffset((o) => o && o - 1)
    setNotice(`Withdrawn: ${role.title}.`)
    // The button that had focus is gone. The page stays where it is.
    heading.current?.focus({ preventScroll: true })
  }

  function applyFilters(typing = false) {
    window.clearTimeout(pause.current)
    if (!form.current) return
    const fields = new FormData(form.current)
    const next = new URLSearchParams()
    for (const key of FILTER_KEYS) {
      const value = String(fields.get(key) ?? '').trim()
      if (value) next.set(key, value)
    }
    const sameSearch = next.toString() === params.toString()
    if (sameSearch && !error) return
    setLoading(true)
    if (sameSearch) {
      setAttempt((n) => n + 1)
      return
    }
    applied.current = next.toString()
    // One step back for a whole location, however many pauses it took.
    const replace = typing && typed.current === params.toString()
    if (typing) typed.current = next.toString()
    setParams(next, { replace })
  }

  function submitFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    applyFilters()
  }

  // The wait ends in a later render than the one it began in.
  const latestApply = useRef(applyFilters)
  useEffect(() => {
    latestApply.current = applyFilters
  })

  function locationTyped() {
    window.clearTimeout(pause.current)
    pause.current = window.setTimeout(() => latestApply.current(true), TYPING_PAUSE_MS)
  }

  return (
    <div className="board-page">
      <div className="toolbar">
        <h1 ref={heading} tabIndex={-1}>
          Board
        </h1>
        <div className="toolbar-actions">
          <Link className="button primary" to={me ? '/board/new' : '/login'}>
            Share a role
          </Link>
          {me && (
            <Link className="button" to="/board/mine">
              My posts
            </Link>
          )}
        </div>
      </div>
      <div className="with-side side-first">
        <div className="side">
          <form ref={form} className="filters" onSubmit={submitFilters} aria-label="Filter roles">
            <div className="filter-search">
              <div className="field">
                <label htmlFor="f-q">Search</label>
                <input id="f-q" name="q" type="search" maxLength={100} defaultValue={params.get('q') ?? ''} placeholder="Role or company" />
              </div>
              <button>Show roles</button>
            </div>
            <details ref={moreFilters} className="more-filters" open={openAtFirst}>
              <summary>More filters{moreActive ? ' (in use)' : ''}</summary>
              <div className="more-filters-body">
                <div className="field">
                  <label htmlFor="f-location">Location</label>
                  <input id="f-location" name="location" maxLength={100} defaultValue={params.get('location') ?? ''} onChange={locationTyped} placeholder="e.g. Nairobi" />
                </div>
                <div className="field">
                  <label htmlFor="f-due">Deadline</label>
                  <select id="f-due" name="due_within_days" defaultValue={params.get('due_within_days') ?? ''} onChange={() => applyFilters()}>
                    <option value="">Any time</option>
                    <option value="7">Closing within 7 days</option>
                    <option value="30">Closing within 30 days</option>
                  </select>
                </div>
                <label className="check">
                  <input type="checkbox" name="remote" value="true" defaultChecked={params.get('remote') === 'true'} onChange={() => applyFilters()} />
                  Remote only
                </label>
                <label className="check">
                  <input type="checkbox" name="verified_only" value="true" defaultChecked={params.get('verified_only') === 'true'} onChange={() => applyFilters()} />
                  Verified only
                </label>
              </div>
            </details>
          </form>
          <div className="board-notes">
            <p>
              Every post goes through the same automatic checks as <Link to="/check">Is this job real?</Link>{' '}
              &ldquo;Verified&rdquo; means the automatic checks passed, or a moderator checked it and said why. A label is
              a guide, not a guarantee: never pay to apply.
            </p>
            {assistant && (
              <p className="lone">
                <Link to="/ask">Ask about these roles in a chat</Link>
              </p>
            )}
          </div>
        </div>
        <div>
          <FormError message={error} />
          {notice && <p role="status">{notice}</p>}
          <p aria-busy={loading && roles.length === 0 ? true : undefined} className="count-line" role="status" aria-live="polite">
            {loading && roles.length === 0 ? 'Loading roles…' : total !== null && `${total} role${total === 1 ? '' : 's'}`}
          </p>

          {loading && roles.length === 0 && <Waiting shape="roles" count={3} />}
          {!loading && roles.length === 0 && !error && (
            <div className="empty">
              <p>{params.get('q') || moreActive ? 'No roles match your search.' : 'No roles on the board yet.'}</p>
              {me && <Link to="/board/new">Share one you found</Link>}
            </div>
          )}

          <ul className="role-list">
            {roles.map((role) => (
              <li key={role.id} id={role.id} tabIndex={-1}>
                <RoleCard role={role} signedIn={Boolean(me)} onWithdrawn={me?.is_admin ? () => withdrawn(role) : undefined} />
              </li>
            ))}
          </ul>

          {roles.length > 0 && nextOffset === null && (
            <div className="board-end">
              <p>Seen another good one? Share it, and others can find it too.</p>
              <Link className="button" to={me ? '/board/new' : '/login'}>
                Share another role
              </Link>
            </div>
          )}

          {nextOffset !== null && (
            <ActionButton type="button" busy={loading} onClick={() => void more(nextOffset)}>
              {loading ? 'Loading…' : 'Show more roles'}
            </ActionButton>
          )}
        </div>
      </div>
    </div>
  )
}

export function RoleMeta({ role }: { role: BoardRole }) {
  const bits = [
    role.location,
    role.remote ? 'Remote' : null,
    role.deadline ? dueLabel(role.deadline) : null,
    ...(role.notes ?? []),
  ].filter(Boolean)
  return bits.length ? <p className="role-meta">{bits.join(' · ')}</p> : null
}

type CardProps = {
  role: BoardRole
  signedIn: boolean
  /** Given to a moderator only, who may edit and withdraw. */
  onWithdrawn?: () => void
}

function RoleCard({ role, signedIn, onWithdrawn }: CardProps) {
  const headingId = useId()
  const [notice, setNotice] = useState<{ text: string; to?: string } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reporting, setReporting] = useState(false)
  // The report is sent or left: its button is back, and so is the focus.
  const [reportClosed, setReportClosed] = useState(false)
  const [busy, setBusy] = useState(false)

  async function save() {
    setError(null)
    setBusy(true)
    try {
      const app = await api.saveRole(role.id)
      setNotice({ text: 'Saved to your tracker.', to: `/applications/${app.id}` })
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  async function takeDown() {
    setError(null)
    try {
      if (await withdraw(role)) onWithdrawn?.()
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  return (
    <article className="role-card" aria-labelledby={headingId}>
      <div className="role-head">
        <h2 id={headingId} className="role-title">
          {role.title}
        </h2>
        <StatusBadge status={role.status} pending={role.pending_review} />
      </div>
      <p className="card-company">{role.company_name}</p>
      <RoleMeta role={role} />
      <Confirmed role={role} />
      <details className="check-details">
        <summary>Checks: {roleCheckSummary(role)}</summary>
        <RoleChecks role={role} />
      </details>
      <div className="role-actions">
        <JobLink url={role.job_url} />
        {signedIn ? (
          <ActionButton type="button" onClick={() => void save()} busy={busy}>
            Save to my tracker
          </ActionButton>
        ) : (
          <Link className="button" to="/login">
            Sign in to save
          </Link>
        )}
        {signedIn && !role.mine && !reporting && (
          <button type="button" className="link" autoFocus={reportClosed} onClick={() => setReporting(true)}>
            Report
          </button>
        )}
        {onWithdrawn && (
          <>
            <Link className="button" to={`/board/${role.id}/edit`} aria-label={`Edit ${role.title}`}>
              Edit
            </Link>
            <button type="button" className="danger" aria-label={`Withdraw ${role.title}`} onClick={() => void takeDown()}>
              Withdraw
            </button>
          </>
        )}
        <span className="hint shared-by">Shared by {role.posted_by}</span>
      </div>
      {notice && (
        <p role="status">
          {notice.text} {notice.to && <Link to={notice.to}>Open it</Link>}
        </p>
      )}
      <FormError message={error} />
      {reporting && (
        <ReportForm
          role={role}
          onDone={(text) => {
            setReporting(false)
            setReportClosed(true)
            if (text) setNotice({ text })
          }}
        />
      )}
    </article>
  )
}

function ReportForm({ role, onDone }: { role: BoardRole; onDone: (message: string | null) => void }) {
  const aboutId = useId()
  const reasonId = useId()
  const noteId = useId()
  const [about, setAbout] = useState<ReportAbout>('role')
  const [reason, setReason] = useState<ReportReason>('fee')
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const result = await api.reportRole(role.id, about, reason, note.trim() || null)
      onDone(result.detail)
    } catch (e) {
      setError(errorMessage(e))
      setBusy(false)
    }
  }

  return (
    <form className="report-form" onSubmit={submit} aria-label="Report this role or its company">
      <div className="field">
        <label htmlFor={aboutId}>What is it about?</label>
        <select id={aboutId} autoFocus value={about} onChange={(e) => setAbout(e.target.value as ReportAbout)}>
          <option value="role">This role</option>
          <option value="company">The company, {role.company_name}</option>
        </select>
      </div>
      <div className="field">
        <label htmlFor={reasonId}>What's wrong?</label>
        <select id={reasonId} value={reason} onChange={(e) => setReason(e.target.value as ReportReason)}>
          {REASONS.map((r) => (
            <option key={r.value} value={r.value}>
              {r.label}
            </option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={noteId}>Anything a moderator should know? (optional)</label>
        <textarea id={noteId} rows={2} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
      </div>
      <FormError message={error} />
      <div className="form-actions">
        <ActionButton className="primary" busy={busy}>
          {busy ? 'Sending…' : 'Send report'}
        </ActionButton>
        <button type="button" onClick={() => onDone(null)}>
          Cancel
        </button>
      </div>
    </form>
  )
}
