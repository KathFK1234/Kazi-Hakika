import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router'
import { listAll, STAGE_LABELS, STAGES, type Application, type Stage } from '../api'
import { useAuth } from '../auth-context'
import { FormError } from '../components/Field'
import { Hills } from '../components/Hills'
import { Waiting } from '../components/Loading'
import { StageMark } from '../components/StageMark'
import { daysUntil, dueLabel, dueSoon } from '../dates'
import { errorMessage } from '../errors'
import { useFeatures } from '../features'
import { useTitle } from '../useTitle'

const CLOSED: readonly Stage[] = ['rejected', 'withdrawn']
const OPEN = STAGES.filter((s) => !CLOSED.includes(s))
const SHOWN = 4

function greeting(hour = new Date().getHours()) {
  if (hour >= 4 && hour < 12) return 'Good morning'
  return hour >= 12 && hour < 17 ? 'Good afternoon' : 'Good evening'
}

/** Where someone signed in starts: what is due, how things stand, what to do
 *  next. All of it from their own applications; nothing is kept for it. */
export function HomePage() {
  useTitle('Home')
  const { me } = useAuth()
  const { assistant } = useFeatures()
  const [apps, setApps] = useState<Application[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [tries, setTries] = useState(0)

  useEffect(() => {
    let active = true
    listAll(new URLSearchParams({ sort: 'deadline' })).then(
      (items) => {
        if (!active) return
        setApps(items)
        setError(null)
      },
      (e: unknown) => active && setError(errorMessage(e)),
    )
    return () => {
      active = false
    }
  }, [tries])

  // The button stays until there is an answer: it has the focus.
  const retry = useCallback(() => setTries((n) => n + 1), [])

  const due = apps ? dueSoon(apps) : []
  return (
    <div className="home">
      <section className="home-top" aria-labelledby="home-title">
        <Hills />
        <h1 id="home-title">
          {greeting()}
          {me?.handle_chosen && (
            <>
              , <span className="home-name">{me.handle}</span>
            </>
          )}
        </h1>
        <p className="lead" aria-busy={!apps && !error}>
          {apps ? <NextUp apps={apps} next={due[0]} /> : error ? 'Every role in its stage, with its deadline.' : 'Looking at what is due…'}
        </p>
        <div className="cta">
          <Link className="button primary" to="/applications/new">
            {apps?.length === 0 ? 'Add your first role' : 'Add a role'}
          </Link>
          <Link className="button quiet" to="/check">
            Check a job ad
          </Link>
          {assistant && (
            <Link className="button quiet" to="/ask">
              Ask a question
            </Link>
          )}
        </div>
      </section>
      <div className="home-more">
        {error && (
          <div>
            <FormError message={error} />
            <button type="button" onClick={retry}>
              Try again
            </button>
          </div>
        )}
        {!apps && !error && <Waiting shape="counts" count={5} />}
        {apps && (apps.length > 0 ? <Standing apps={apps} due={due} /> : <FirstDay />)}
      </div>
    </div>
  )
}

function NextUp({ apps, next }: { apps: Application[]; next?: Application }) {
  if (apps.length === 0) return 'Start with one job you like. We keep its deadline for you.'
  if (!next) return 'Nothing is due in the next 7 days.'
  return (
    <>
      Next up: <Link to={`/applications/${next.id}`}>{next.role_title}</Link> at {next.company_name}.{' '}
      {dueLabel(next.deadline ?? '')}.
    </>
  )
}

function Standing({ apps, due }: { apps: Application[]; due: Application[] }) {
  const count = (stage: Stage) => apps.filter((a) => a.stage === stage).length
  const closed = CLOSED.filter((stage) => count(stage) > 0)
  return (
    <>
      <section aria-labelledby="stand-title">
        <h2 id="stand-title">Where you stand</h2>
        <ul className="standing">
          {OPEN.map((stage) => (
            <li key={stage}>
              <Link to={`/applications?stage=${stage}`}>
                <span className="standing-count">{count(stage)}</span>{' '}
                <span className="standing-stage">
                  <StageMark stage={stage} />
                  {STAGE_LABELS[stage]}
                </span>
              </Link>
            </li>
          ))}
        </ul>
        <p className="standing-more">
          <Link to="/applications">All my applications</Link>
          {closed.map((stage) => (
            <Link key={stage} to={`/applications?stage=${stage}`}>
              {STAGE_LABELS[stage]}: {count(stage)}
            </Link>
          ))}
        </p>
      </section>
      <section aria-labelledby="next-title">
        <h2 id="next-title">Due in the next 7 days</h2>
        {due.length === 0 ? (
          <p className="muted">Nothing. Roles with a deadline show up here a week before.</p>
        ) : (
          <ul className="next-list">
            {due.slice(0, SHOWN).map((a) => (
              <li key={a.id}>
                <span>
                  <Link to={`/applications/${a.id}`} className="card-title">
                    {a.role_title}
                  </Link>
                  <span className="card-company">{a.company_name}</span>
                </span>
                <span className={daysUntil(a.deadline ?? '') < 0 ? 'due overdue' : 'due'}>{dueLabel(a.deadline ?? '')}</span>
              </li>
            ))}
          </ul>
        )}
        {due.length > SHOWN && (
          <p className="standing-more">
            <Link to="/applications">And {due.length - SHOWN} more</Link>
          </p>
        )}
      </section>
    </>
  )
}

function FirstDay() {
  return (
    <section className="first-day" aria-labelledby="first-title">
      <h2 id="first-title">A good first day</h2>
      <ol>
        <li>
          <h3>Find a role</h3>
          <p>Look at what others have shared, or bring one you found yourself.</p>
          <Link to="/board">See the board</Link>
        </li>
        <li>
          <h3>Check that it is real</h3>
          <p>Paste the ad and get plain warnings. Never pay to apply.</p>
          <Link to="/check">Check a job ad</Link>
        </li>
        <li>
          <h3>Keep track of it</h3>
          <p>Add it with its deadline, and move it along as things happen.</p>
          <Link to="/applications/new">Add a role</Link>
        </li>
      </ol>
    </section>
  )
}
