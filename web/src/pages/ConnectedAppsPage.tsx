import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { askFirst } from '../askFirst'
import { api, SCOPE_LABELS, type ConnectedApp } from '../api'
import { FormError } from '../components/Field'
import { LoadFailed } from '../components/LoadFailed'
import { errorMessage } from '../errors'
import { formatDate, todayIso } from '../dates'
import { WhenKnown } from '../components/WhenKnown'
import { useFeatures } from '../features'
import { useTitle } from '../useTitle'
import { Loading } from '../components/Loading'

// A moment, shown as the day it was here (its first 10 letters are the UTC day).
const day = (iso: string) => formatDate(todayIso(new Date(iso)))

export function ConnectedAppsPage() {
  useTitle('Connected apps')
  const { connector } = useFeatures()
  const [apps, setApps] = useState<ConnectedApp[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)

  const load = useCallback(() => {
    api.connections().then(
      (list) => {
        setApps(list)
        setError(null)
      },
      (e: unknown) => setError(errorMessage(e)),
    )
  }, [])
  useEffect(load, [load])

  async function disconnect(app: ConnectedApp) {
    if (!(await askFirst({ title: `Disconnect ${app.client_name}?`, text: 'It loses access straight away.', yes: 'Disconnect' }))) return
    setError(null)
    try {
      await api.disconnect(app.id)
      setApps((list) => (list ?? []).filter((a) => a.id !== app.id))
      setNotice(`${app.client_name} is disconnected.`)
      // The button that had focus is gone. The page stays where it is.
      heading.current?.focus({ preventScroll: true })
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  return (
    <section className="form-page">
      <p className="lone">
        <Link to="/settings/data">← Settings</Link>
      </p>
      <h1 ref={heading} tabIndex={-1}>
        Connected apps
      </h1>
      <p>AI apps you have allowed into your account. Disconnecting one ends its access straight away.</p>
      {apps === null && error ? <LoadFailed message={error} onRetry={load} /> : <FormError message={error} />}
      {notice && <p role="status">{notice}</p>}
      {apps === null && !error && <Loading />}
      {apps?.length === 0 && (
        <WhenKnown>
          <p className="empty">
            {connector ? 'No apps are connected.' : "No apps are connected. Connecting AI apps isn't switched on yet."}
          </p>
          {connector && (
            <p>
              <Link className="button primary" to="/connect">
                Connect your AI app
              </Link>
            </p>
          )}
        </WhenKnown>
      )}
      {apps && apps.length > 0 && (
        <ul className="app-list">
          {apps.map((app) => (
            <li key={app.id}>
              <h2>
                <bdi>{app.client_name}</bdi>
              </h2>
              <p className="hint">
                Sends you back to {app.redirect_hosts.join(', ')}. Connected {day(app.created_at)},{' '}
                {app.last_used_at ? `last used ${day(app.last_used_at)}` : 'not used yet'}.
              </p>
              <p>It may: {app.scopes.map((s) => SCOPE_LABELS[s].label.toLowerCase()).join('; ')}.</p>
              <button
                type="button"
                className="danger"
                aria-label={`Disconnect ${app.client_name}, connected ${day(app.created_at)}`}
                onClick={() => void disconnect(app)}
              >
                Disconnect
              </button>
            </li>
          ))}
        </ul>
      )}
      <p className="hint">
        Resetting your password disconnects every app. <Link to="/connect">How connecting works</Link>
      </p>
    </section>
  )
}
