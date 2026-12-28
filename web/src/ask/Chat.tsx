import type { AiConnect, ApprovalPolicy, ToolSource } from '@tensorpass/aiconnect'
import { AiChatInline, AiConnectProvider, type AiModuleProps, type ChatTurn } from '@tensorpass/aiconnect-react'
import '@tensorpass/aiconnect-react/styles.css'
import { useMemo, useState, type MouseEvent, type ReactNode } from 'react'
import './ask.css'
import { LinkBook } from './linkBook'
import { SAFE_ANSWER } from './prompt'
import { Results } from './Results'
import { guarded } from './tools'

type Props = {
  client: AiConnect
  title: string
  tools: ToolSource
  /** What the AI is told, and what the chat is about. */
  system: string
  scope: string
  placeholder: string
  suggestions: string[]
  toolLabels: Record<string, string>
  approval?: ApprovalPolicy
  approvalDetails?: AiModuleProps['approvalDetails']
  notice: ReactNode
}

/** AI Connect's chat with the site's rules: which links it may open, and the
 * site's own results under each answer. */
export function Chat({ client, tools, scope, notice, ...chat }: Props) {
  const [book] = useState(() => new LinkBook())
  const guardedTools = useMemo(() => guarded(tools, book), [tools, book])
  const guards = useMemo(
    // A whole job ad can be pasted, as on /check.
    () => ({ scope, safeAnswer: SAFE_ANSWER, maxInputLength: 10_000 }),
    [scope],
  )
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
    <>
      <div onClickCapture={keepShut} onAuxClickCapture={keepShut}>
        <AiConnectProvider client={client} locale="en">
          <AiChatInline
            {...chat}
            className="ask-chat"
            tools={guardedTools}
            intro="What would you like to know?"
            guards={guards}
            toolImages={false}
            renderToolResults={results}
            footer={<p className="hint ask-notice">{notice}</p>}
          />
        </AiConnectProvider>
      </div>
      <p role="alert">{refused && "Our check flagged that link as a likely scam, so we didn't open it."}</p>
    </>
  )
}
