import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../auth-context'
import { FormError } from './Field'
import { ActionButton } from './ActionButton'

/** In place of a page that depends on who is signed in, when the server
 *  couldn't say (a weak connection, a restart). Neither the page nor the
 *  sign-in form: they may well be signed in. */
export function Unsure() {
  const { refresh } = useAuth()
  const [busy, setBusy] = useState(false)
  const [again, setAgain] = useState(false)
  const tried = useRef(false)

  // The button goes away with this page: put focus on the one that replaces it.
  useEffect(
    () => () => {
      if (tried.current) document.getElementById('main')?.focus()
    },
    [],
  )

  async function retry() {
    tried.current = true
    setBusy(true)
    setAgain(false)
    // Once there is an answer, the page asked for takes this one's place.
    await refresh()
    setBusy(false)
    setAgain(true)
  }

  return (
    <section>
      <h1>We couldn't check whether you're signed in</h1>
      <p>The server didn't answer. Check your connection, then try again.</p>
      <FormError message={again ? 'Still no answer. Please try again in a moment.' : null} />
      <ActionButton type="button" className="primary" busy={busy} onClick={() => void retry()}>
        {busy ? 'Trying…' : 'Try again'}
      </ActionButton>
    </section>
  )
}
