import type { AiConnect } from '@tensorpass/aiconnect'
import { Link } from 'react-router'
import { ChangeCard } from '../ask/ChangeCard'
import { Chat } from '../ask/Chat'
import { trackerTools } from '../ask/tools'
import { APPROVAL, TRACKER_LABELS, TRACKER_PROMPT, TRACKER_SUGGESTIONS, trackerAi } from '../ask/trackerChat'
import { useTitle } from '../useTitle'

const tools = trackerTools()
let client: AiConnect | null = null

/** One for the page's life: it holds the person's connection. */
const theirAi = (): AiConnect => (client ??= trackerAi())

export default function AskTrackerPage() {
  useTitle('Ask about my applications')
  return (
    <section className="ask-page">
      <h1>Ask about my applications</h1>
      <p className="lead-small">
        Ask what&apos;s due, or have a role added or moved in <Link to="/">your tracker</Link>. Nothing changes until
        you approve it. The answers come from your own AI account and can be wrong.
      </p>
      <Chat
        client={theirAi()}
        title="Ask about my applications"
        tools={tools}
        system={TRACKER_PROMPT}
        scope="the person's own job applications, jobs on the Kazi Hakika board, and whether a job ad or link looks real"
        placeholder="Ask about your applications"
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
    </section>
  )
}
