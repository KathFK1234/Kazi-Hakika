import { STAGE_LABELS, STAGES, type Application, type Stage } from '../api'

export type Move = (id: string, stage: Stage, from: Stage, byKeyboard?: boolean) => void

/** The stage of one role, to change where the role is shown. */
export function MoveMenu({ app, onMove }: { app: Application; onMove: Move }) {
  return (
    <label className="move">
      <span className="visually-hidden">Move {app.role_title} to</span>
      <select id={`move-${app.id}`} value={app.stage} onChange={(e) => onMove(app.id, e.target.value as Stage, app.stage, true)}>
        {STAGES.map((s) => (
          <option key={s} value={s}>
            {STAGE_LABELS[s]}
          </option>
        ))}
      </select>
    </label>
  )
}
