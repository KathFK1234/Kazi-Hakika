import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { api, type CheckerResult, type CheckInput } from '../api'
import { CheckList } from '../components/Checks'
import { Field, FormError } from '../components/Field'
import { fieldError, formError, toProblem, type Problem } from '../errors'
import { pausedText, VERDICT_TITLE } from '../checks'
import { useFeatures } from '../features'
import { useTitle } from '../useTitle'
import { ActionButton } from '../components/ActionButton'

const EMPTY: CheckInput = { url: null, text: '', company: '', agency: null }
const TEXT_MAX = 10_000
const FIELDS = ['url', 'company', 'agency'] as const
const orNull = (v: string) => (v.trim() === '' ? null : v)

export function CheckerPage() {
  useTitle('Is this job real?')
  const { assistant } = useFeatures()
  const [form, setForm] = useState<CheckInput>(EMPTY)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<CheckerResult | null>(null)
  const [moreOpen, setMoreOpen] = useState(false)
  // A mistake in a folded field is never out of sight.
  const moreWrong = Boolean(fieldError(problem, 'company') || fieldError(problem, 'agency'))
  const textId = useId()
  const resultRef = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    if (result) resultRef.current?.focus()
  }, [result])

  function set<K extends keyof CheckInput>(key: K, value: CheckInput[K]) {
    setForm((f) => ({ ...f, [key]: value }))
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setProblem(null)
    setResult(null)
    try {
      setResult(await api.checkJob(form))
    } catch (e) {
      setProblem(toProblem(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="with-side even checker">
      <div className="form-page">
        <h1>Is this job real?</h1>
        <p className="lead-small">
          Paste a job ad, its link, or both. No account needed, and we don't save what you paste.
        </p>
        {assistant && (
          <p className="lone">
            <Link to="/ask">Or ask about it in a chat</Link>
          </p>
        )}
        <form onSubmit={submit} noValidate>
          <Field
            label="Link to the ad"
            name="url"
            type="url"
            inputMode="url"
            placeholder="https://"
            maxLength={2048}
            error={fieldError(problem, 'url')}
            value={form.url ?? ''}
            onChange={(e) => set('url', orNull(e.target.value))}
          />
          <div className="field">
            <label htmlFor={textId}>The ad's text</label>
            <textarea id={textId} rows={8} maxLength={TEXT_MAX} value={form.text} onChange={(e) => set('text', e.target.value)} aria-describedby={`${textId}-hint`} />
            <p className="hint" id={`${textId}-hint`}>
              Include the contact details and anything about payment. Used for this check only, then discarded.
            </p>
          </div>
          <details className="more-fields" open={moreOpen || moreWrong} onToggle={(e) => setMoreOpen(e.currentTarget.open)}>
            <summary>Add the company or agency</summary>
            <div className="field-row">
              <Field label="Company named in the ad (optional)" name="company" maxLength={200} error={fieldError(problem, 'company')} value={form.company} onChange={(e) => set('company', e.target.value)} />
              <Field label="Recruiting agency, for jobs abroad (optional)" name="agency" maxLength={200} error={fieldError(problem, 'agency')} value={form.agency ?? ''} onChange={(e) => set('agency', orNull(e.target.value))} />
            </div>
          </details>
          <FormError message={formError(problem, FIELDS)} />
          <ActionButton className="primary" busy={busy}>
            {busy ? 'Checking… (up to 10 seconds)' : 'Check this job'}
          </ActionButton>
        </form>

      </div>
      <div className="side">
        {!result && (
          <section aria-labelledby="look-h">
            <h2 id="look-h">What we look for</h2>
            <ul className="plain-list">
              <li>Fees to apply, train or get a medical</li>
              <li>Personal email addresses, or WhatsApp-only contact</li>
              <li>New websites, and links that don&apos;t open</li>
              <li>Overseas recruiters without a licence</li>
            </ul>
          </section>
        )}
        {result && (
          <section className={`verdict verdict-${result.verdict}`} aria-labelledby="verdict-h">
            <h2 id="verdict-h" tabIndex={-1} ref={resultRef}>
              {VERDICT_TITLE[result.verdict]}
            </h2>
            <p>{result.summary}</p>
            {result.lookups_paused && (
              <p className="hint">{pausedText(result.paused_reason)}</p>
            )}
            <CheckList checks={result.checks} notes={result.notes} />
            <p className="hint">
              These are automatic checks, not a guarantee. Real employers never ask you to pay to apply, train or get a
              medical. See also the <Link to="/board">board</Link> of roles others have shared.
            </p>
          </section>
        )}
      </div>
    </section>
  )
}
