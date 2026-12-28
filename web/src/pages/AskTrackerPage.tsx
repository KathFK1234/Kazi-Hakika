import { useEffect, useMemo, useState } from 'react'
import { flushSync } from 'react-dom'
import { Link } from 'react-router'
import { useAuth } from '../auth-context'
import { ChangeCard } from '../ask/ChangeCard'
import { Chat } from '../ask/Chat'
import { held, letGo } from '../ask/liveAi'
import { trackerTools } from '../ask/tools'
import { APPROVAL, TRACKER_LABELS, TRACKER_PROMPT, TRACKER_SUGGESTIONS, trackerAi } from '../ask/trackerChat'
import { Loading } from '../components/Loading'
import { useTitle } from '../useTitle'

/** The conversation, its connection and its tools, for one sign-in. They go
 *  together: nothing here outlives it, and no call goes out as someone else. */
function TheirChat({ id, token, onRefused }: { id: string; token: string; onRefused: () => void }) {
  const [client] = useState(trackerAi)
  useEffect(() => {
    held(client)
    return () => void letGo(client)
  }, [client])
  const tools = useMemo(() => trackerTools(token, onRefused), [token, onRefused])
  return (
    <Chat
      client={client}
      visitor={id}
      title="Ask about my applications"
      tools={tools}
      system={TRACKER_PROMPT}
      scope="the person's own job applications, jobs on the Kazi Hakika board, and whether a job ad or link looks real"
      placeholder="Ask about your roles"
      suggestions={TRACKER_SUGGESTIONS}
      toolLabels={TRACKER_LABELS}
      approval={APPROVAL}
      approvalDetails={(call) => <ChangeCard key={call.id} call={call} />}
      notice={
        <>
          What the chat reads in your tracker, notes included, goes to the AI account you connected.{' '}
          <Link to="/privacy">Your data</Link>
        </>
      }
    />
  )
}

export default function AskTrackerPage() {
  useTitle('Ask about my applications')
  const { me, refresh } = useAuth()
  const [away, setAway] = useState(false)

  useEffect(() => {
    // Browsers keep a page that was left, to show it at once on Back. It is
    // kept without the conversation, which comes back only once the server has
    // said that the same person is signed in.
    const leave = (event: PageTransitionEvent) => {
      if (event.persisted) flushSync(() => setAway(true))
    }
    // No answer, as without a network, brings nothing back: asked again later.
    const ask = () => void refresh().then((someone) => someone && setAway(false))
    const comeBack = (event: PageTransitionEvent) => {
      if (event.persisted) ask()
    }
    const look = () => {
      if (document.visibilityState === 'visible') ask()
    }
    window.addEventListener('pagehide', leave)
    window.addEventListener('pageshow', comeBack)
    window.addEventListener('online', ask)
    document.addEventListener('visibilitychange', look)
    return () => {
      window.removeEventListener('pagehide', leave)
      window.removeEventListener('pageshow', comeBack)
      window.removeEventListener('online', ask)
      document.removeEventListener('visibilitychange', look)
    }
  }, [refresh])

  return (
    <section className="ask-page">
      {me && !away ? <TheirChat key={me.csrf_token} id={me.id} token={me.csrf_token} onRefused={refresh} /> : <Loading />}
      <p className="ask-about">
        Ask what&apos;s due, or have a role added or moved in <Link to="/applications">your tracker</Link>. Nothing changes until
        you approve it. The answers come from your own AI account and can be wrong.
      </p>
    </section>
  )
}
