import { useEffect, useRef } from 'react'
import { Link } from 'react-router'
import { STAGE_LABELS, STAGES, type Application, type Stage } from '../api'
import { dueLabel, formatDate } from '../dates'
import { JobLink } from './JobLink'
import { MoveMenu, type Move } from './MoveMenu'
import { StageMark } from './StageMark'

type Props = {
  apps: Application[]
  /** The one just moved, which settles where it went. */
  moved: string | null
  /** The one stage shown, or null for all of them. */
  only: Stage | null
  onOnly: (stage: Stage | null) => void
  folded: ReadonlySet<Stage>
  onFold: (stage: Stage) => void
  onMove: Move
}

/** The tracker as a list, grouped by how far each role is. */
export function StageList({ apps, moved, only, onOnly, folded, onFold, onMove }: Props) {
  const inStage = (stage: Stage) => apps.filter((a) => a.stage === stage)
  // On a phone the chosen one may be past the edge.
  const filter = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const chosen = filter.current?.querySelector<HTMLElement>('[aria-pressed="true"]')
    if (filter.current && chosen) filter.current.scrollLeft = chosen.offsetLeft - filter.current.clientWidth / 2
  }, [only])
  return (
    <div className="stage-list">
      <div ref={filter} className="stage-filter" role="group" aria-label="Show">
        {[null, ...STAGES].map((stage) => (
          <button key={stage ?? 'all'} type="button" aria-pressed={only === stage} onClick={() => onOnly(stage)}>
            {stage && <StageMark stage={stage} />}
            {stage ? STAGE_LABELS[stage] : 'All'} <span className="count">{(stage ? inStage(stage) : apps).length}</span>
          </button>
        ))}
      </div>
      {(only ? [only] : STAGES).map((stage) => {
        const group = inStage(stage)
        const open = only !== null || !folded.has(stage)
        const name = (
          <>
            <StageMark stage={stage} />
            {STAGE_LABELS[stage]} <span className="count">{group.length}</span>
          </>
        )
        return (
          <section key={stage} className={group.some((a) => a.id === moved) ? 'stage-group received' : 'stage-group'} aria-labelledby={`group-${stage}`}>
            <h2 id={`group-${stage}`}>
              {only === null && group.length > 0 ? (
                <button type="button" aria-expanded={open} aria-controls={`rows-${stage}`} onClick={() => onFold(stage)}>
                  {name}
                </button>
              ) : (
                <span className="stage-name">{name}</span>
              )}
            </h2>
            {only !== null && group.length === 0 && (
              <p className="muted">
                Nothing here right now.{' '}
                <button
                  type="button"
                  className="link inline"
                  onClick={() => {
                    onOnly(null)
                    // This button goes away with the empty stage.
                    filter.current?.querySelector('button')?.focus()
                  }}
                >
                  Show all
                </button>
              </p>
            )}
            <ul id={`rows-${stage}`} hidden={!open || group.length === 0}>
              {group.map((a) => (
                <li key={a.id} className={a.id === moved ? 'row settles' : 'row'}>
                  <div className="row-name">
                    <Link to={`/applications/${a.id}`} className="card-title">
                      {a.role_title}
                    </Link>
                    <span className="card-company">{a.company_name}</span>
                  </div>
                  <span className="due">{a.deadline ? `${formatDate(a.deadline)} · ${dueLabel(a.deadline)}` : 'No deadline'}</span>
                  <span className="row-ad">
                    <JobLink url={a.job_url} />
                  </span>
                  <MoveMenu app={a} onMove={onMove} />
                </li>
              ))}
            </ul>
          </section>
        )
      })}
    </div>
  )
}
