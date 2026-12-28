import { AiConnect } from '@tensorpass/aiconnect'
import { AiChatInline, AiConnectProvider, type ChatTurn } from '@tensorpass/aiconnect-react'
import '@tensorpass/aiconnect-react/styles.css'
import { useMemo, useState, type MouseEvent } from 'react'
import { Link } from 'react-router'
import '../ask/ask.css'
import { LinkBook } from '../ask/linkBook'
import { PROMPT, SAFE_ANSWER, SUGGESTIONS, TOOL_LABELS } from '../ask/prompt'
import { Results } from '../ask/Results'
import { SITE_KEY } from '../ask/siteKey'
import { boardTools, guarded } from '../ask/tools'
import { useTitle } from '../useTitle'

const GUARDS = {
  scope: 'jobs on the Kazi Hakika board, and whether a job ad or link looks real',
  safeAnswer: SAFE_ANSWER,
  // A whole job ad can be pasted, as on /check.
  maxInputLength: 10_000,
}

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
  const [book] = useState(() => new LinkBook())
  const tools = useMemo(() => guarded(boardTools(), book), [book])
  const [refused, setRefused] = useState(false)

  function results(turn: ChatTurn) {
    book.readTurn(turn)
    return <Results turn={turn} />
  }

  // Whatever the answer links to, a link our check flagged is not opened from here.
  function keepShut(event: MouseEvent) {
    const link = event.target instanceof Element ? event.target.closest('a') : null
    const flagged = link !== null && book.isFlagged(link.href)
    if (flagged) event.preventDefault()
    setRefused(flagged)
  }

  return (
    <section className="ask-page">
      <h1>Ask Kazi Hakika</h1>
      <p className="lead-small">
        Ask about roles on the <Link to="/board">board</Link>, or paste a job ad to have it checked. The answers come
        from your own AI account, using our board and our checks. AI can be wrong, so read the check results yourself,
        and never pay to apply.
      </p>
      <div onClickCapture={keepShut} onAuxClickCapture={keepShut}>
        <AiConnectProvider client={visitorsAi()} locale="en">
          <AiChatInline
            className="ask-chat"
            system={PROMPT}
            tools={tools}
            title="Ask Kazi Hakika"
            intro="What would you like to know?"
            placeholder="Ask about a role, or paste a job ad"
            suggestions={SUGGESTIONS}
            toolLabels={TOOL_LABELS}
            guards={GUARDS}
            toolImages={false}
            renderToolResults={results}
            footer={<Notice />}
          />
        </AiConnectProvider>
      </div>
      <p role="alert">
        {refused && "Our check flagged that link as a likely scam, so we didn't open it."}
      </p>
    </section>
  )
}

function Notice() {
  return (
    <p className="hint ask-notice">
      {SITE_KEY
        ? "Free answers are written by outside AI models that may learn from your question. Don't paste personal details. "
        : "Your question goes to the AI account you connect. Don't paste personal details. "}
      <Link to="/privacy">Your data</Link>
    </p>
  )
}
