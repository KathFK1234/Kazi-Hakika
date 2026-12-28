import { useTitle } from '../useTitle'
import { LearningPrompt } from '../components/LearningPrompt'
import { useFeatures } from '../features'
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from 'react'
import { Link } from 'react-router'
import { api, listAll, STAGE_LABELS, STAGES, type Application, type Stage } from '../api'
import { FormError } from '../components/Field'
import { JobLink } from '../components/JobLink'
import { StageMark } from '../components/StageMark'
import { errorMessage } from '../errors'
import { daysUntil, dueLabel, dueSoon, formatDate } from '../dates'

type View = 'board' | 'list'
const VIEW_KEY = 'kazi.view'
// Where a role still needs something from you, and where it no longer does.
const CLOSED: readonly Stage[] = ['rejected', 'withdrawn']
const OPEN = STAGES.filter((s) => !CLOSED.includes(s))

function loadView(): View {
  try {
    return localStorage.getItem(VIEW_KEY) === 'list' ? 'list' : 'board'
  } catch {
    return 'board'
  }
}

function saveView(view: View) {
  try {
    localStorage.setItem(VIEW_KEY, view)
  } catch {
    // private mode: the choice just isn't remembered
  }
}

export function TrackerPage() {
  useTitle('My applications')
  const [apps, setApps] = useState<Application[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [view, setView] = useState<View>(loadView)

  useEffect(() => {
    let active = true
    listAll(new URLSearchParams({ sort: 'deadline' })).then(
      (items) => {
        if (active) setApps(items)
      },
      (e: unknown) => {
        if (active) setError(errorMessage(e))
      },
    )
    return () => {
      active = false
    }
  }, [])

  const [announcement, setAnnouncement] = useState('')
  const [showClosed, setShowClosed] = useState(false)
  const { dira } = useFeatures()
  // A role just moved to Rejected (Dira on): offer one optional learning prompt.
  const [rejected, setRejected] = useState<{ id: string; title: string } | null>(null)
  // The card's menu to refocus once it re-renders in its new column.
  const refocus = useRef<string | null>(null)

  useEffect(() => {
    if (!refocus.current) return
    document.getElementById(`move-${refocus.current}`)?.focus()
    refocus.current = null
  }, [apps])

  const moveTo = useCallback(async (id: string, stage: Stage, from: Stage, byKeyboard = false) => {
    let title = ''
    const setStage = (target: Stage) =>
      setApps(
        (list) =>
          list?.map((a) => {
            if (a.id !== id) return a
            title = a.role_title
            return { ...a, stage: target }
          }) ?? null,
      )
    if (byKeyboard) refocus.current = id
    // A card never vanishes from under the hand that moved it.
    if (CLOSED.includes(stage)) setShowClosed(true)
    setStage(stage)
    setError(null)
    try {
      const updated = await api.updateApplication(id, { stage })
      setApps((list) => list?.map((a) => (a.id === id ? updated : a)) ?? null)
      const offerPrompt = dira && stage === 'rejected' && from !== 'rejected'
      setAnnouncement(
        `Moved ${updated.role_title || title} to ${STAGE_LABELS[stage]}.` +
          (offerPrompt ? ' An optional question about it is above the board.' : ''),
      )
      if (offerPrompt) setRejected({ id, title: updated.role_title || title })
    } catch (e) {
      // Put back only this card; other moves made meanwhile stay.
      if (byKeyboard) refocus.current = id
      setStage(from)
      setError(errorMessage(e))
      setAnnouncement(`Couldn't move ${title}. It's back in ${STAGE_LABELS[from]}.`)
    }
  }, [dira])

  function choose(next: View) {
    setView(next)
    saveView(next)
  }

  if (apps === null) {
    return error ? <FormError message={error} /> : <p aria-busy="true">Loading your tracker…</p>
  }

  return (
    <div className="tracker">
      <div className="toolbar">
        <h1>My applications</h1>
        <div className="toolbar-actions">
          <div className="segmented" role="group" aria-label="View">
            <button aria-pressed={view === 'board'} onClick={() => choose('board')}>
              Board
            </button>
            <button aria-pressed={view === 'list'} onClick={() => choose('list')}>
              List
            </button>
          </div>
          <Link className="button primary" to="/applications/new">
            + Add role
          </Link>
        </div>
      </div>
      <FormError message={error} />
      <p className="visually-hidden" role="status" aria-live="polite">
        {announcement}
      </p>
      {dira && rejected && (
        <LearningPrompt
          key={rejected.id}
          applicationId={rejected.id}
          roleTitle={rejected.title}
          autoFocus={false}
          onDone={(saved) => {
            setRejected(null)
            if (saved) setAnnouncement('Learning saved.')
          }}
        />
      )}
      <div className="tracker-panes">
        {apps.length > 0 && <DuePanel apps={apps} />}
        {apps.length === 0 ? (
          <div className="empty">
            <p>No roles yet. Add the first job you're interested in, with its deadline, and we'll remind you before it closes.</p>
            <Link className="button primary" to="/applications/new">
              Add your first role
            </Link>
          </div>
        ) : view === 'board' ? (
          <Board apps={apps} onMove={moveTo} showClosed={showClosed} onShowClosed={setShowClosed} />
        ) : (
          <ListView apps={apps} />
        )}
      </div>
    </div>
  )
}

function DuePanel({ apps }: { apps: Application[] }) {
  const due = useMemo(() => dueSoon(apps), [apps])
  return (
    <section className="due-panel" aria-labelledby="due-heading">
      <h2 id="due-heading">Due in the next 7 days</h2>
      {due.length === 0 ? (
        <p className="muted">Nothing due this week.</p>
      ) : (
        <ul>
          {due.map((a) => (
            <li key={a.id} className={daysUntil(a.deadline ?? '') < 0 ? 'overdue' : undefined}>
              <Link to={`/applications/${a.id}`}>
                {a.role_title} · {a.company_name}
              </Link>
              <span className="due">{dueLabel(a.deadline ?? '')}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function Board({
  apps,
  onMove,
  showClosed,
  onShowClosed,
}: {
  apps: Application[]
  onMove: (id: string, stage: Stage, from: Stage, byKeyboard?: boolean) => void
  showClosed: boolean
  onShowClosed: (show: boolean) => void
}) {
  const [over, setOver] = useState<Stage | null>(null)
  const byStage = useMemo(() => {
    const groups = Object.fromEntries(STAGES.map((s) => [s, [] as Application[]])) as Record<Stage, Application[]>
    for (const a of apps) groups[a.stage].push(a)
    return groups
  }, [apps])

  function drop(stage: Stage, event: DragEvent) {
    event.preventDefault()
    setOver(null)
    const id = event.dataTransfer.getData('text/plain')
    const app = apps.find((a) => a.id === id)
    if (app && app.stage !== stage) onMove(id, stage, app.stage)
  }

  return (
    <div className="stages">
      <div className={`board${showClosed ? ' with-closed' : ''}`} role="group" aria-label="Applications by stage">
        {(showClosed ? STAGES : OPEN).map((stage) => (
          <section
            key={stage}
            className={`column${over === stage ? ' drop-target' : ''}`}
            aria-labelledby={`col-${stage}`}
            onDragOver={(e) => {
              e.preventDefault()
              setOver(stage)
            }}
            onDragLeave={() => setOver((s) => (s === stage ? null : s))}
            onDrop={(e) => drop(stage, e)}
          >
            <h2 id={`col-${stage}`}>
              <StageMark stage={stage} />
              {STAGE_LABELS[stage]} <span className="count">{byStage[stage].length}</span>
            </h2>
            <ul>
              {byStage[stage].map((a) => (
                <li
                  key={a.id}
                  className="card"
                  draggable
                  onDragStart={(e) => {
                    e.dataTransfer.setData('text/plain', a.id)
                    e.dataTransfer.effectAllowed = 'move'
                  }}
                >
                  <Link to={`/applications/${a.id}`} className="card-title">
                    {a.role_title}
                  </Link>
                  <span className="card-company">{a.company_name}</span>
                  {a.deadline && <span className="due">{dueLabel(a.deadline)}</span>}
                  <div className="card-foot">
                    <label className="move">
                      <span className="visually-hidden">Move {a.role_title} to</span>
                      <select
                        id={`move-${a.id}`}
                        value={a.stage}
                        onChange={(e) => onMove(a.id, e.target.value as Stage, a.stage, true)}
                      >
                        {STAGES.map((s) => (
                          <option key={s} value={s}>
                            {STAGE_LABELS[s]}
                          </option>
                        ))}
                      </select>
                    </label>
                    <JobLink url={a.job_url} short />
                  </div>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
      <button type="button" className="link closed-toggle" aria-expanded={showClosed} onClick={() => onShowClosed(!showClosed)}>
        {showClosed ? 'Hide' : 'Show'} rejected and withdrawn ({byStage.rejected.length + byStage.withdrawn.length})
      </button>
    </div>
  )
}

function ListView({ apps }: { apps: Application[] }) {
  return (
    <ul className="list-view" aria-label="Applications sorted by deadline">
      {apps.map((a) => (
        <li key={a.id} className="row">
          <Link to={`/applications/${a.id}`} className="card-title">
            {a.role_title}
          </Link>
          <span className="card-company">{a.company_name}</span>
          <span className="stage">
            <StageMark stage={a.stage} />
            {STAGE_LABELS[a.stage]}
          </span>
          <span className="due">{a.deadline ? `${formatDate(a.deadline)} · ${dueLabel(a.deadline)}` : 'No deadline'}</span>
          <JobLink url={a.job_url} />
        </li>
      ))}
    </ul>
  )
}
