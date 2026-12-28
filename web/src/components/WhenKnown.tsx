import type { ReactNode } from 'react'
import { useMetaState } from '../features'
import { useTitle } from '../useTitle'
import { Loading } from './Loading'

/** For words that depend on what is switched on: nothing is claimed until the
 *  server has said so, and if it can't be asked, that is what we say.
 *  `page`: it is all there is on the page. `ifFailed`: what holds either way. */
export function WhenKnown({ children, page = false, ifFailed }: { children: ReactNode; page?: boolean; ifFailed?: ReactNode }) {
  const { state, retry } = useMetaState()
  if (state === 'ready') return children
  if (state === 'loading') return <Loading />
  const Heading = page ? 'h1' : 'h2'
  return (
    <>
      {page && <Title />}
      <section className="not-known" role="alert">
        <Heading>This part didn&apos;t load</Heading>
        <p>We couldn&apos;t reach our server, so we can&apos;t show you what applies right now. Check your connection.</p>
        <button
          type="button"
          onClick={() => {
            // The button goes away; the page keeps the focus.
            document.getElementById('main')?.focus({ preventScroll: true })
            retry()
          }}
        >
          Try again
        </button>
      </section>
      {ifFailed}
    </>
  )
}

/** The tab would keep the name of the page before. */
function Title() {
  useTitle("This page didn't load")
  return null
}
