import { AiConnect } from '@tensorpass/aiconnect'
import { Link } from 'react-router'
import { Chat } from '../ask/Chat'
import { PROMPT, SUGGESTIONS, TOOL_LABELS } from '../ask/prompt'
import { SITE_KEY } from '../ask/siteKey'
import { boardTools } from '../ask/tools'
import { useTitle } from '../useTitle'

const tools = boardTools()
let client: AiConnect | null = null

/** One for the page's life: it holds the visitor's connection. */
function visitorsAi(): AiConnect {
  return (client ??= new AiConnect({
    ...(SITE_KEY && { siteKey: SITE_KEY }),
    signInCallback: '/aiconnect/callback',
  }))
}

export default function AskPage() {
  useTitle('Ask Kazi Hakika')
  return (
    <section className="ask-page">
      <h1>Ask Kazi Hakika</h1>
      <p className="lead-small">
        Ask about roles on the <Link to="/board">board</Link>, or paste a job ad to have it checked. The answers come
        from your own AI account{SITE_KEY && ', or from outside AI models for a few free ones a day'}. They use our
        board and our checks, but AI can be wrong, so read the check results yourself, and never pay to apply.
      </p>
      <Chat
        client={visitorsAi()}
        title="Ask Kazi Hakika"
        tools={tools}
        system={PROMPT}
        scope="jobs on the Kazi Hakika board, and whether a job ad or link looks real"
        placeholder="Ask about a role, or paste a job ad"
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
    </section>
  )
}
