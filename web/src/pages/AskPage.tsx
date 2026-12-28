import { AiConnect } from '@tensorpass/aiconnect'
import { Link } from 'react-router'
import { Chat } from '../ask/Chat'
import { PROMPT, SUGGESTIONS, TOOL_LABELS } from '../ask/prompt'
import { held } from '../ask/liveAi'
import { SITE_KEY } from '../ask/siteKey'
import { boardTools } from '../ask/tools'
import { useAuth } from '../auth-context'
import { useFeatures } from '../features'
import { useTitle } from '../useTitle'

const tools = boardTools()
let client: AiConnect | null = null

/** One for the page's life: it holds the visitor's connection. */
function visitorsAi(): AiConnect {
  return (client ??= held(
    new AiConnect({
      ...(SITE_KEY && { siteKey: SITE_KEY }),
      signInCallback: '/aiconnect/callback',
    }),
  ))
}

export default function AskPage() {
  useTitle('Ask Kazi Hakika')
  const { connector, assistant_tracker } = useFeatures()
  const { me, loading, unsure } = useAuth()
  // With the chat on the tracker on, both chats end with the sign-in.
  const visitor = !assistant_tracker || loading || unsure ? undefined : (me?.id ?? null)
  return (
    <section className="ask-page">
      <Chat
        client={visitorsAi()}
        visitor={visitor}
        title="Ask Kazi Hakika"
        tools={tools}
        system={PROMPT}
        scope="jobs on the Kazi Hakika board, and whether a job ad or link looks real"
        placeholder="Ask, or paste a job ad"
        suggestions={SUGGESTIONS}
        toolLabels={TOOL_LABELS}
        notice={
          <>
            {SITE_KEY
              ? "Free answers are written by outside AI models that may learn from your question. Don't paste personal details. "
              : "Your question goes to the AI account you connect. Don't paste personal details. "}
            <Link to="/privacy">Your data</Link>
          </>
        }
      />
      <p className="ask-about">
        Ask about roles on the <Link to="/board">board</Link>, or paste a job ad to have it checked. The answers come
        from your own AI account{SITE_KEY && ', or from outside AI models for a few free ones a day'}. They use our
        board and our checks, but AI can be wrong, so read the check results yourself, and never pay to apply.
        {assistant_tracker && (
          <>
            {' '}
            For your own applications, <Link to="/ask/tracker">ask about your tracker</Link>.
          </>
        )}
        {connector && (
          <>
            {' '}
            To let your own AI app work with your tracker, <Link to="/connect">connect it</Link>.
          </>
        )}
      </p>
    </section>
  )
}
