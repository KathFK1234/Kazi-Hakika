import type { Stage } from '../api'

// How far round the ring each open stage is. The closed ones have a sign of
// their own, so no stage is told by its colour alone.
const ROUND: Partial<Record<Stage, number>> = { saved: 0, applied: 25, screening: 50, interview: 75, offer: 100 }

/** A small ring that fills as an application moves on. Always beside its word. */
export function StageMark({ stage }: { stage: Stage }) {
  const round = ROUND[stage]
  return (
    <svg className={`stage-mark stage-${stage}`} viewBox="0 0 20 20" aria-hidden="true" focusable="false">
      <circle cx="10" cy="10" r="8" className="ring" />
      {round !== undefined && round > 0 && (
        <circle cx="10" cy="10" r="4" className="fill" pathLength="100" strokeDasharray={`${round} 100`} transform="rotate(-90 10 10)" />
      )}
      {stage === 'offer' && <path d="M6.4 10.2l2.5 2.5 4.8-5" className="tick" />}
      {stage === 'rejected' && <path d="M7 7l6 6M13 7l-6 6" className="sign" />}
      {stage === 'withdrawn' && <path d="M6.5 10h7" className="sign" />}
    </svg>
  )
}
