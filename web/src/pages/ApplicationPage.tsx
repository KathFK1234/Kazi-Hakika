import { useNewest } from '../useNewest'
import { useTitle } from '../useTitle'
import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { askFirst } from '../askFirst'
import { api, ApiError, STAGE_LABELS, STAGES, type ApplicationDetail, type ApplicationInput, type Entry, type Stage } from '../api'
import { ContextPackButton } from '../components/ContextPack'
import { Field, FormError } from '../components/Field'
import { JobLink } from '../components/JobLink'
import { StageMark } from '../components/StageMark'
import { LearningPrompt } from '../components/LearningPrompt'
import { formatDate, todayInKenya } from '../dates'
import { useFeatures } from '../features'
import { halfTypedDate, orNull } from '../roleFields'
import { parseTags } from '../tags'
import { errorMessage, fieldError, formError, toProblem, type Problem } from '../errors'
import { Loading } from '../components/Loading'
import { ActionButton } from '../components/ActionButton'
import { LoadFailed } from '../components/LoadFailed'

const EMPTY: ApplicationInput = {
  role_title: '',
  company_name: '',
  job_url: null,
  stage: 'saved',
  deadline: null,
  applied_on: null,
  salary_note: null,
  notes: '',
  tags: [],
}

const NOTES_MAX = 5000

/** What the person changed. Sending the rest too would undo a change made
 *  meanwhile in another tab or by a connected app. */
function changes(from: ApplicationInput, to: ApplicationInput): Partial<ApplicationInput> {
  const keys = Object.keys(to) as (keyof ApplicationInput)[]
  return Object.fromEntries(
    keys.filter((k) => JSON.stringify(from[k]) !== JSON.stringify(to[k])).map((k) => [k, to[k]]),
  )
}

function toInput(a: ApplicationDetail): ApplicationInput {
  return {
    role_title: a.role_title,
    company_name: a.company_name,
    job_url: a.job_url,
    stage: a.stage,
    deadline: a.deadline,
    applied_on: a.applied_on,
    salary_note: a.salary_note,
    notes: a.notes,
    tags: a.tags,
  }
}

// Fields that show their own save errors; others go in the form-level alert.
const FIELD_NAMES = ['role_title', 'company_name', 'job_url', 'deadline', 'applied_on', 'salary_note', 'tags'] as const

export function ApplicationPage() {
  const { id } = useParams()
  const isNew = id === undefined
  const navigate = useNavigate()
  const [form, setForm] = useState<ApplicationInput>(EMPTY)
  const [detail, setDetail] = useState<ApplicationDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  // Save errors, shown under the field they're about when there is one.
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  const [loaded, setLoaded] = useState(isNew)
  const [tries, setTries] = useState(0)
  // Deleted, say: asking again would not bring it back.
  const [gone, setGone] = useState(false)
  const [tagText, setTagText] = useState('')
  // Set after a save that moved the role to Rejected (Dira on): offer one prompt.
  const [rejected, setRejected] = useState<{ id: string; title: string } | null>(null)
  const { dira } = useFeatures()
  useTitle(isNew ? 'Add a role' : 'Edit role')
  const [moreOpen, setMoreOpen] = useState(false)
  // A mistake in one of the folded fields is never out of sight either.
  const moreWrong = ['applied_on', 'salary_note', 'tags'].some((name) => fieldError(problem, name))
  const [basicsOpen, setBasicsOpen] = useState(false)
  const basicsWrong = ['role_title', 'company_name', 'job_url'].some((name) => fieldError(problem, name))
  const stageId = useId()
  const notesId = useId()

  useEffect(() => {
    if (isNew) return
    api
      .getApplication(id)
      .then((a) => {
        setDetail(a)
        setError(null)
        setForm(toInput(a))
        setTagText(a.tags.join(', '))
        // What is filled in is never out of sight.
        setMoreOpen(Boolean(a.applied_on || a.salary_note || a.tags.length))
      })
      .catch((e: unknown) => {
        setError(errorMessage(e))
        setGone(e instanceof ApiError && e.status === 404)
      })
      .finally(() => setLoaded(true))
  }, [id, isNew, tries])

  function set<K extends keyof ApplicationInput>(key: K, value: ApplicationInput[K]) {
    setForm((f) => ({ ...f, [key]: value }))
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const half = halfTypedDate(event.currentTarget)
    if (half) return setProblem(half)
    setBusy(true)
    setError(null)
    setProblem(null)
    try {
      const input = { ...form, tags: parseTags(tagText) }
      const saved =
        isNew || !detail
          ? await api.createApplication(input)
          : await api.updateApplication(id, changes(toInput(detail), input))
      const newlyRejected = saved.stage === 'rejected' && (isNew || detail?.stage !== 'rejected')
      if (dira && newlyRejected) {
        setRejected({ id: saved.id, title: saved.role_title })
        return
      }
      navigate('/applications')
    } catch (e) {
      setProblem(toProblem(e))
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    if (isNew) return
    if (!(await askFirst({ title: 'Delete this application?', text: 'Its history goes too. This cannot be undone.', yes: 'Delete' }))) return
    try {
      await api.deleteApplication(id)
      navigate('/applications')
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  if (rejected) {
    return (
      <section className="form-page">
        <h1>Saved</h1>
        <LearningPrompt applicationId={rejected.id} roleTitle={rejected.title} onDone={() => navigate('/applications')} />
      </section>
    )
  }

  if (!loaded) return <Loading />
  if (!isNew && !detail) {
    return (
      <section>
        {error && !gone ? <LoadFailed message={error} onRetry={() => setTries((n) => n + 1)} /> : <FormError message={error ?? 'Application not found.'} />}
        <Link to="/applications">Back to my applications</Link>
      </section>
    )
  }

  // First when adding; folded after that, when the stage and the notes are
  // what changes and the page's top already says which role this is.
  const basics = (
    <>
      <Field label="Role title" name="role_title" error={fieldError(problem, 'role_title')} required maxLength={200} value={form.role_title} onChange={(e) => set('role_title', e.target.value)} />
      <Field label="Company" name="company_name" error={fieldError(problem, 'company_name')} required maxLength={200} value={form.company_name} onChange={(e) => set('company_name', e.target.value)} />
      <Field
        label="Job link"
        name="job_url"
        error={fieldError(problem, 'job_url')}
        type="url"
        inputMode="url"
        placeholder="https://"
        maxLength={2048}
        value={form.job_url ?? ''}
        onChange={(e) => set('job_url', orNull(e.target.value))}
      />
    </>
  )

  return (
    <section className={detail ? 'with-side' : undefined}>
      <div className="form-page">
        <p className="lone">
          <Link to="/applications">← My applications</Link>
        </p>
        {detail ? (
          <div className="role-top">
            <h1>{detail.role_title}</h1>
            <div className="role-line">
              <span>{detail.company_name}</span>
              <span className="stage">
                <StageMark stage={detail.stage} />
                {STAGE_LABELS[detail.stage]}
              </span>
              <JobLink url={detail.job_url} />
            </div>
          </div>
        ) : (
          <h1>Add a role</h1>
        )}
        <form onSubmit={save} noValidate>
          {isNew && basics}
          <div className="field-row">
            <div className="field">
              <label htmlFor={stageId}>Stage</label>
              <select id={stageId} value={form.stage} onChange={(e) => set('stage', e.target.value as Stage)}>
                {STAGES.map((s) => (
                  <option key={s} value={s}>
                    {STAGE_LABELS[s]}
                  </option>
                ))}
              </select>
            </div>
            <Field label="Deadline" name="deadline" error={fieldError(problem, 'deadline')} type="date" value={form.deadline ?? ''} onChange={(e) => set('deadline', orNull(e.target.value))} />
          </div>
          <div className="field">
            <label htmlFor={notesId}>Notes</label>
            <textarea
              id={notesId}
              rows={4}
              maxLength={NOTES_MAX}
              value={form.notes}
              onChange={(e) => set('notes', e.target.value)}
              aria-describedby={`${notesId}-count`}
            />
            <p className="hint" id={`${notesId}-count`}>
              {form.notes.length.toLocaleString()} / {NOTES_MAX.toLocaleString()} characters. Don't paste your CV here; keep it to notes about this role.
            </p>
          </div>
          {!isNew && (
            <details className="more-fields" open={basicsOpen || basicsWrong} onToggle={(e) => setBasicsOpen(e.currentTarget.open)}>
              <summary>Title, company and link</summary>
              {basics}
            </details>
          )}
          <details className="more-fields" open={moreOpen || moreWrong} onToggle={(e) => setMoreOpen(e.currentTarget.open)}>
            <summary>Applied date, salary and tags</summary>
            <Field label="Applied on" name="applied_on" error={fieldError(problem, 'applied_on')} type="date" max={todayInKenya()} value={form.applied_on ?? ''} onChange={(e) => set('applied_on', orNull(e.target.value))} />
            <Field
              label="Salary note"
              name="salary_note"
              error={fieldError(problem, 'salary_note')}
              maxLength={200}
              placeholder="e.g. KSh 150k–180k gross, from the ad"
              value={form.salary_note ?? ''}
              onChange={(e) => set('salary_note', orNull(e.target.value))}
            />
            <Field
              label="Tags (optional)"
              name="tags"
              error={fieldError(problem, 'tags')}
              placeholder="e.g. backend, ai-infra"
              hint={`Up to 5, separated by commas.${dira ? ' They group your roles in Dira patterns.' : ''}`}
              maxLength={200}
              value={tagText}
              onChange={(e) => setTagText(e.target.value)}
            />
          </details>
          <FormError message={error ?? formError(problem, FIELD_NAMES)} />
          <div className="form-actions">
            <ActionButton className="primary" busy={busy}>
              {busy ? 'Saving…' : isNew ? 'Add role' : 'Save changes'}
            </ActionButton>
            {!isNew && (
              <button type="button" className="danger" onClick={remove}>
                Delete
              </button>
            )}
          </div>
        </form>
      </div>
      {detail && (
        <div className="side">
          {detail.events.length > 0 && (
            <section aria-labelledby="history-heading">
              <h2 id="history-heading">Stage history</h2>
              <ol className="stage-history">
                {detail.events.map((e) => (
                  <li key={`${e.at}-${e.to_stage}`}>
                    <StageMark stage={e.to_stage} />
                    <span>
                    {new Date(e.at).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })}: {e.from_stage ? `${STAGE_LABELS[e.from_stage]} → ` : 'Added as '}
                    {STAGE_LABELS[e.to_stage]}
                    </span>
                  </li>
                ))}
              </ol>
            </section>
          )}
          {dira && <RoleEntries applicationId={detail.id} />}
          <section aria-labelledby="pack-heading">
            <h2 id="pack-heading">Use this with any chatbot</h2>
            <p>
              Copies the coaching rules, a summary of your applications and this role as last saved, with your notes.
              Nothing is sent anywhere until you paste it.
            </p>
            <ContextPackButton applicationId={detail.id} label="Copy context pack for this role" />
          </section>
        </div>
      )}
    </section>
  )
}

function RoleEntries({ applicationId }: { applicationId: string }) {
  const id = useId()
  const [entries, setEntries] = useState<Entry[] | null>(null)
  const [kind, setKind] = useState<'learning' | 'win'>('learning')
  const [text, setText] = useState('')
  const sending = useRef(false)
  const [error, setError] = useState<string | null>(null)

  const newest = useNewest()
  const load = useCallback(() => {
    void newest(api.entries(new URLSearchParams({ application_id: applicationId })), setEntries, (e) => setError(errorMessage(e)))
  }, [applicationId, newest])
  useEffect(load, [load])

  async function add(event: FormEvent) {
    event.preventDefault()
    // A second tap before the answer would add it twice.
    if (!text.trim() || sending.current) return
    sending.current = true
    setError(null)
    try {
      const entry = await api.addEntry(kind, text.trim(), applicationId)
      // With no list yet (it failed, or is on its way), the new one alone
      // would look like all there is.
      if (entries === null) load()
      else setEntries((list) => [entry, ...(list ?? [])])
      setText('')
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      sending.current = false
    }
  }

  return (
    <section aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`}>Learnings and wins from this role</h2>
      {entries && entries.length > 0 && (
        <ul className="entries">
          {entries.map((e) => (
            <li key={e.id}>
              <span className={`badge kind-${e.kind}`}>{e.kind === 'win' ? 'Win' : e.kind === 'goal' ? 'Goal' : 'Learning'}</span>{' '}
              {e.text} <span className="hint">{formatDate(e.happened_on)}</span>
            </li>
          ))}
        </ul>
      )}
      <form className="entry-form" onSubmit={add}>
        <div className="field">
          <label htmlFor={`${id}-kind`}>Kind</label>
          <select id={`${id}-kind`} value={kind} onChange={(e) => setKind(e.target.value as 'learning' | 'win')}>
            <option value="learning">Learning</option>
            <option value="win">Win</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-text`}>Note it down</label>
          <input id={`${id}-text`} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        <button>Add</button>
      </form>
      <FormError message={error} />
    </section>
  )
}
