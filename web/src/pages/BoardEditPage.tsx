import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link, Navigate, useParams } from 'react-router'
import { api, type AdminRole, type BoardRole, type RoleInput } from '../api'
import { useAuth } from '../auth-context'
import { ActionButton } from '../components/ActionButton'
import { CheckList } from '../components/Checks'
import { FormError } from '../components/Field'
import { LoadFailed } from '../components/LoadFailed'
import { Loading } from '../components/Loading'
import { RoleFields } from '../components/RoleFields'
import { errorMessage, formError, toProblem, type Problem } from '../errors'
import { ROLE_FIELDS } from '../roleFields'
import { useNewest } from '../useNewest'
import { useTitle } from '../useTitle'
import { RoleSummary } from './BoardPostPage'

function fieldsOf(role: BoardRole): RoleInput {
  const { title, company_name, job_url, location, remote, deadline } = role
  return { title, company_name, job_url, location, remote, deadline }
}

export function BoardEditPage() {
  useTitle('Edit a role')
  const { me } = useAuth()
  const { id = '' } = useParams()
  // As it was when it was opened: the server saves only if it still is.
  const [before, setBefore] = useState<RoleInput | null>(null)
  const [form, setForm] = useState<RoleInput | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<{ role: AdminRole; message: string } | null>(null)
  const newest = useNewest()

  const load = useCallback(
    () =>
      void newest(
        api.boardRole(id),
        (role) => {
          setBefore(fieldsOf(role))
          setForm(fieldsOf(role))
          setFailed(null)
          setProblem(null)
        },
        (e) => setFailed(errorMessage(e)),
      ),
    [id, newest],
  )
  useEffect(() => {
    if (me?.is_admin) load()
  }, [me?.is_admin, load])

  if (!me?.is_admin) return <Navigate to="/" replace />

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!form || !before) return
    setBusy(true)
    setProblem(null)
    try {
      setResult(await api.editRole(id, form, before))
    } catch (e) {
      setProblem(toProblem(e))
    } finally {
      setBusy(false)
    }
  }

  const back = (
    <p className="lone">
      <Link to="/board">← Board</Link> · <Link to="/admin">Moderation</Link>
    </p>
  )

  if (result) {
    return (
      <section className="form-page">
        {back}
        <h1>Edit a role</h1>
        <p role="status">{result.message}</p>
        <RoleSummary role={result.role} />
        <h2>What the checks found</h2>
        <CheckList checks={result.role.checks} notes={result.role.notes} />
      </section>
    )
  }

  return (
    <section className="form-page">
      {back}
      <h1>Edit a role</h1>
      {failed && !form && <LoadFailed message={failed} onRetry={load} />}
      {!failed && !form && <Loading />}
      {form && (
        <form onSubmit={submit} noValidate>
          <RoleFields form={form} onChange={(change) => setForm((f) => f && { ...f, ...change })} problem={problem} />
          <p className="hint">
            The label comes from the checks. If you change the link or the company, the checks that depend on it run again.
            Roles people saved to their own tracker stay as they are.
          </p>
          <FormError message={formError(problem, ROLE_FIELDS) ?? failed} />
          <div className="form-actions">
            <ActionButton className="primary" busy={busy}>
              {busy ? 'Saving… (up to 10 seconds)' : 'Save changes'}
            </ActionButton>
            <button type="button" onClick={load}>
              Start again from what&apos;s on the board
            </button>
          </div>
        </form>
      )}
    </section>
  )
}
