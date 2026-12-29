import type { AiConnect, ApprovalPolicy } from '@tensorpass/aiconnect'
import { AiChatInline, AiConnectProvider, ConnectButton, useAiConnect, type AiModuleProps, type ChatTurn } from '@tensorpass/aiconnect-react'
import '@tensorpass/aiconnect-react/styles.css'
import { useMemo, useState, type MouseEvent, type ReactNode, type SyntheticEvent } from 'react'
import './ask.css'
import { guardsFor } from './guards'
import { LinkBook } from './linkBook'
import { Results } from './Results'
import { guarded, type SiteTools } from './tools'
import { useWarmUp } from './useWarmUp'

type Props = {
  client: AiConnect
  /** Who is signed in to the site: null for nobody, undefined while that isn't
   *  known. A conversation kept for someone else is not shown, but dropped. */
  visitor?: string | null
  /** The page's title. */
  title: string
  tools: SiteTools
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

/** The page's title and, until an account answers, the way to connect one. AI
 *  Connect shows its own only before the first question, and visitors looked
 *  for it after a few free answers. */
function Top({ title }: { title: string }) {
  const { state } = useAiConnect()
  return (
    <header className="ask-top">
      <h1>{title}</h1>
      {/* Not while it looks for a wallet: the button would go again at once. */}
      {state.status !== 'checking' && <ConnectButton className="ask-connect" />}
    </header>
  )
}

/** AI Connect's chat with the site's rules: which links it may open, and the
 * site's own results under each answer. */
export function Chat({ client, title, tools, scope, notice, ...chat }: Props) {
  const [book] = useState(() => new LinkBook())
  const guardedTools = useMemo(() => guarded(tools, book), [tools, book])
  const guards = useMemo(() => guardsFor(scope), [scope])
  const [refused, setRefused] = useState(false)
  useWarmUp(tools)

  function results(turn: ChatTurn) {
    book.readTurn(turn)
    return <Results turn={turn} />
  }

  // The chat hands over a turn only once its answer has ended, and a check may
  // come before that. So a question is read as it leaves the box.
  function readBox(event: SyntheticEvent<HTMLElement>) {
    const box = event.currentTarget.querySelector('textarea')
    if (box) book.readQuestion(box.value)
  }

  // Whatever the answer links to, a link our check flagged is not opened from here.
  function before(event: MouseEvent) {
    const at = event.target instanceof Element ? event.target : null
    // Nobody approves a change before the card shows what it would replace.
    if (at?.closest('.aic-approval-button[data-primary]')?.closest('.aic-approval')?.querySelector('[data-unseen]')) {
      event.stopPropagation()
      return
    }
    const link = at?.closest('a') ?? null
    const flagged = link !== null && book.isFlagged(link.href)
    if (flagged) event.preventDefault()
    setRefused(flagged)
  }

  return (
    <>
      <div
        onFocusCapture={tools.warmUp}
        onPointerDownCapture={tools.warmUp}
        onClickCapture={before}
        onAuxClickCapture={before}
        onSubmitCapture={readBox}
        onKeyDownCapture={(event) => event.key === 'Enter' && readBox(event)}
      >
        <AiConnectProvider client={client} locale="en">
          <Top title={title} />
          <AiChatInline
            {...chat}
            title="Chat"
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
