import { useCallback, useEffect, useId, useRef, useState, type ChangeEvent } from 'react'
import { Link, Navigate } from 'react-router'
import { api, type AdminRole, type ModerationQueue, type NeaStatus, type Reported, type ReportedCompany } from '../api'
import { useAuth } from '../auth-context'
import { CountsPanel, InvitesPanel } from '../components/AdminLaunch'
import { WhenKnown } from '../components/WhenKnown'
import { CheckList, StatusBadge } from '../components/Checks'
import { Confirmed, ConfirmRole } from '../components/Confirmation'
import { FormError } from '../components/Field'
import { LoadFailed } from '../components/LoadFailed'
import { JobLink } from '../components/JobLink'
import { errorMessage } from '../errors'
import { useNewest } from '../useNewest'
import { useTitle } from '../useTitle'
import { withdraw } from '../withdraw'
import { RoleMeta } from './BoardPage'
import { chunkCsv } from '../csv'
import { Loading } from '../components/Loading'

type Action = 'approve' | 'hide' | 'restore'

export function AdminPage() {
  useTitle('Moderation')
  const { me } = useAuth()
  const [queue, setQueue] = useState<ModerationQueue | null>(null)
  const [nea, setNea] = useState<NeaStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const fileId = useId()
  const heading = useRef<HTMLHeadingElement>(null)

  const newestQueue = useNewest()
  const newestNea = useNewest()
  const refresh = useCallback(() => {
    void newestQueue(api.moderationQueue(), setQueue, (e) => setError(errorMessage(e)))
    void newestNea(api.neaStatus(), setNea, (e) => setError(errorMessage(e)))
  }, [newestQueue, newestNea])

  const retry = () =>
    void newestQueue(
      api.moderationQueue(),
      (list) => {
        setQueue(list)
        setError(null)
        void newestNea(api.neaStatus(), setNea, (e) => setError(errorMessage(e)))
      },
      (e) => setError(errorMessage(e)),
    )

  useEffect(() => {
    if (me?.is_admin) refresh()
  }, [me?.is_admin, refresh])

  if (!me?.is_admin) return <Navigate to="/" replace />

  async function act(role: AdminRole, action: Action) {
    setError(null)
    try {
      if (action === 'hide' ? !(await withdraw(role)) : !(await api.moderate(role.id, action))) return
      setNotice(`${role.title}: ${DONE[action]}.`)
      // The button that had focus is gone. The page stays where it is.
      heading.current?.focus({ preventScroll: true })
      refresh()
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  function confirmed(_: AdminRole, message: string) {
    setError(null)
    setNotice(message)
    heading.current?.focus({ preventScroll: true })
    refresh()
  }

  async function companyDone(company: ReportedCompany) {
    setError(null)
    try {
      await api.companyDone(company.company_key, company.reports.at(-1)?.created_at ?? '')
      setNotice(`${company.company_name}: reports cleared.`)
      heading.current?.focus({ preventScroll: true })
      refresh()
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (!file) return
    setError(null)
    setNotice(null)
    try {
      const chunks = chunkCsv(await file.text())
      const upload = `${Date.now()}-${Math.random().toString(36).slice(2)}`
      let status: NeaStatus | null = null
      for (const [index, chunk] of chunks.entries()) {
        status = await api.uploadNea(chunk, upload, index, chunks.length)
      }
      // As the newest answer, so one asked for before the upload can't replace it.
      void newestNea(Promise.resolve(status), setNea, (e) => setError(errorMessage(e)))
      setNotice(`Loaded the NEA list: ${status?.total ?? 0} agencies.`)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      event.target.value = ''
    }
  }

  return (
    <div className="admin">
      <h1 ref={heading} tabIndex={-1}>
        Moderation
      </h1>
      {queue === null && error ? <LoadFailed message={error} onRetry={retry} /> : <FormError message={error} />}
      {notice && <p role="status">{notice}</p>}
      {queue === null && !error && <Loading />}
      {queue && (
        <>
          <QueueSection title="Waiting for review" roles={queue.pending} actions={['approve', 'hide']} onAct={act} onConfirm={confirmed} />
          <QueueSection title="Reported, still on the board" roles={queue.reported} actions={['hide']} onAct={act} onConfirm={confirmed} />
          <CompanySection companies={queue.companies} onAct={act} onDone={companyDone} />
          <QueueSection title="Hidden after reports" roles={queue.hidden} actions={['restore', 'hide']} onAct={act} onConfirm={confirmed} />
          <QueueSection title="Withdrawn by a moderator" roles={queue.withdrawn} actions={['restore']} onAct={act} onConfirm={confirmed} />
          <QueueSection title="Flagged by the checks" roles={queue.flagged} actions={[]} onAct={act} onConfirm={confirmed} />
        </>
      )}
      <WhenKnown>
        <InvitesPanel />
        <CountsPanel />
      </WhenKnown>
      <section className="settings-like" aria-labelledby="nea-h">
        <h2 id="nea-h">NEA licensed agencies</h2>
        <p>
          {nea?.total ? `${nea.total} agencies loaded` : 'No list loaded yet'}
          {nea?.synced_at ? `, last on ${new Date(nea.synced_at).toLocaleDateString()}` : ''}. Upload the list from
          neaims.go.ke as a CSV with a Name (or Agency) column and, if available, a status column. It replaces the
          current list.
        </p>
        <div className="field">
          <label htmlFor={fileId}>Upload the CSV</label>
          <input id={fileId} type="file" accept=".csv,text/csv" onChange={(e) => void upload(e)} />
        </div>
      </section>
    </div>
  )
}

const ACTION_LABEL: Record<Action, string> = { approve: 'Approve', hide: 'Withdraw', restore: 'Put back' }
const DONE: Record<Action, string> = { approve: 'approved', hide: 'withdrawn', restore: 'put back' }

function Reports({ reports }: { reports: Reported[] }) {
  if (reports.length === 0) return null
  return (
    <ul className="reports">
      {reports.map((r, i) => (
        <li key={`${i}:${r.created_at}`}>
          Reported: {r.reason}
          {r.note ? `: ${r.note}` : ''}
        </li>
      ))}
    </ul>
  )
}

function CompanySection({
  companies,
  onAct,
  onDone,
}: {
  companies: ReportedCompany[]
  onAct: (role: AdminRole, action: Action) => Promise<void>
  onDone: (company: ReportedCompany) => Promise<void>
}) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="queue">
      <h2 id={id}>
        Reported companies <span className="count">({companies.length})</span>
      </h2>
      {companies.length === 0 ? (
        <p className="muted">Nothing here.</p>
      ) : (
        <p className="hint">
          The company may not be behind these: anyone can post a role under its name. Look at the link first.
        </p>
      )}
      <ul className="role-list">
        {companies.map((company) => (
          <li key={company.company_key}>
            <article className="role-card" aria-label={company.company_name}>
              <h3 className="role-title">{company.company_name}</h3>
              <p className="card-company">
                {company.reports.length} report{company.reports.length === 1 ? '' : 's'} ·{' '}
                {company.roles.length || 'no'} role{company.roles.length === 1 ? '' : 's'} on the board
              </p>
              <Reports reports={company.reports} />
              {company.roles.map((role) => (
                <div key={role.id} className="role-actions">
                  <span>{role.title}</span>
                  <JobLink url={role.job_url} />
                  <button type="button" aria-label={`Withdraw ${role.title}`} className="danger" onClick={() => void onAct(role, 'hide')}>
                    Withdraw
                  </button>
                </div>
              ))}
              <div className="role-actions">
                <button type="button" aria-label={`Done with the reports about ${company.company_name}`} onClick={() => void onDone(company)}>
                  Done
                </button>
              </div>
            </article>
          </li>
        ))}
      </ul>
    </section>
  )
}

function QueueSection({
  title,
  roles,
  actions,
  onAct,
  onConfirm,
}: {
  title: string
  roles: AdminRole[]
  actions: Action[]
  onAct: (role: AdminRole, action: Action) => Promise<void>
  onConfirm: (role: AdminRole, message: string) => void
}) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="queue">
      <h2 id={id}>
        {title} <span className="count">({roles.length})</span>
      </h2>
      {roles.length === 0 && <p className="muted">Nothing here.</p>}
      <ul className="role-list">
        {roles.map((role) => (
          <li key={role.id}>
            <article className="role-card" aria-label={role.title}>
              <div className="role-head">
                <h3 className="role-title">{role.title}</h3>
                <StatusBadge status={role.status} />
              </div>
              <p className="card-company">
                {role.company_name} · shared by {role.posted_by}
              </p>
              <RoleMeta role={role} />
              {role.edited && (
                <p className="hint">
                  Edited by {role.edited.by ?? 'a moderator who has left'} on {new Date(role.edited.at).toLocaleString()}
                </p>
              )}
              <Confirmed role={role} />
              <Reports reports={role.reports} />
              <details className="check-details">
                <summary>Checks</summary>
                <CheckList checks={role.checks} notes={role.notes} />
              </details>
              {role.confirmed_by_moderator ? (
                <ConfirmRole role={role} onDone={onConfirm} />
              ) : (
                (role.status === 'unverified' || role.status === 'flagged') && (
                  <details className="check-details">
                    <summary aria-label={`Confirm this role yourself: ${role.title}`}>Confirm this role yourself</summary>
                    <ConfirmRole role={role} onDone={onConfirm} />
                  </details>
                )
              )}
              <div className="role-actions">
                <JobLink url={role.job_url} />
                <Link className="button" to={`/board/${role.id}/edit`} aria-label={`Edit ${role.title}`}>
                  Edit
                </Link>
                {actions.map((a) => (
                  <button key={a} type="button" aria-label={`${ACTION_LABEL[a]} ${role.title}`} className={a === 'hide' ? 'danger' : ''} onClick={() => void onAct(role, a)}>
                    {ACTION_LABEL[a]}
                  </button>
                ))}
              </div>
            </article>
          </li>
        ))}
      </ul>
    </section>
  )
}
