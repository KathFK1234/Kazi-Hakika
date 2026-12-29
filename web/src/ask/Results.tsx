import { isToolError } from '@tensorpass/aiconnect'
import type { ChatTurn, ToolActivity } from '@tensorpass/aiconnect-react'
import { Link } from 'react-router'
import { checkSummary, pausedText, VERDICT_TITLE } from '../checks'
import { CheckList } from '../components/Checks'
import { resultData, type Checked, type Found } from './linkBook'

/** What the site itself found, under the AI's words: the AI can get a result
 * wrong, leave it out or be stopped, and these still say what the checks said. */
export function Results({ turn }: { turn: ChatTurn }) {
  const cards = turn.tools.map((activity, i) => <Card key={`${i}:${activity.call.id}`} activity={activity} />)
  return (
    <>
      {gaveNothing(turn) && (
        <p className="hint">
          Your AI sent no answer. Try asking another way, or in English. You can also search the{' '}
          <Link to="/board">board</Link> or use <Link to="/check">Is this job real?</Link> yourself.
        </p>
      )}
      {cards}
    </>
  )
}

/** Ended by itself, without a word. The chat says why for the other ways an answer can be missing. */
const gaveNothing = ({ answer, blocked, stopped, failed, tools }: ChatTurn) =>
  !answer.trim() && !blocked && !stopped && !failed && tools.every(({ result }) => result !== null)

const PUBLIC = ['search_board', 'check_job']

function Card({ activity: { call, result } }: { activity: ToolActivity }) {
  if (result === null) return null
  if (isToolError(result) && !PUBLIC.includes(call.name)) {
    const change = call.name === 'add_application' || call.name === 'update_application'
    return (
      <p className="hint">
        {change
          ? "That change was declined, or we got no word that it was made."
          : "Looking in your tracker didn't go through, so the answer may be missing something."}{' '}
        <Link to="/applications">Your tracker</Link> shows how things stand.
      </p>
    )
  }
  if (isToolError(result)) {
    return (
      <p className="hint">
        {call.name === 'check_job' ? 'The check' : 'The search'} didn&apos;t go through, so the answer may be missing
        something. You can always use the <Link to="/board">board</Link> and{' '}
        <Link to="/check">Is this job real?</Link> yourself.
      </p>
    )
  }
  if (call.name === 'check_job') {
    const checked = resultData<Checked>(result)
    return checked && VERDICT_TITLE[checked.verdict] ? <Verdict checked={checked} /> : null
  }
  // The tracker's own messages are for the AI.
  const message = call.name === 'search_board' && resultData<Found>(result)?.message
  return message ? (
    <p className="hint">
      {message} See the <Link to="/board">board</Link>.
    </p>
  ) : null
}

function Verdict({ checked }: { checked: Checked }) {
  return (
    <section className={`verdict verdict-${checked.verdict}`} aria-label="Our check">
      <p>
        <strong>{VERDICT_TITLE[checked.verdict]}</strong>
        {checked.checked_site && ` (${checked.checked_site})`}. {checked.summary}
      </p>
      {checked.lookups_paused && <p className="hint">{pausedText(checked.paused_reason)}</p>}
      <details className="check-details">
        <summary>Our checks: {checkSummary(checked.checks)}</summary>
        <CheckList checks={checked.checks} notes={checked.notes} />
      </details>
      <p className="hint">Automatic checks, not a guarantee.</p>
    </section>
  )
}
