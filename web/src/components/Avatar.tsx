import { Icon } from './Icon'

/** The handle's first letter, or a person without one. Beside the name. */
export function Avatar({ handle }: { handle: string | null }) {
  return (
    <span className="avatar" aria-hidden="true">
      {handle ? handle[0].toUpperCase() : <Icon name="profile" />}
    </span>
  )
}
