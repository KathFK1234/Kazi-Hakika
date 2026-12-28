import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { useAuth } from '../auth-context'
import { AccountDetails } from '../components/AccountDetails'
import { Avatar } from '../components/Avatar'
import { FormError } from '../components/Field'
import { Icon, type IconName } from '../components/Icon'
import { useFeatures } from '../features'
import { useTitle } from '../useTitle'

/** What is about the person rather than their search: who they are here, and
 *  the way to everything of theirs that isn't in the main menu. */
export function ProfilePage() {
  useTitle('Profile')
  const { me, logout } = useAuth()
  const { connector, dira } = useFeatures()
  const navigate = useNavigate()
  const [savedHandle, setSavedHandle] = useState<string | null>(null)
  const [stuck, setStuck] = useState(false)
  if (!me) return null
  const handle = me.handle_chosen ? me.handle : savedHandle

  function signOut() {
    setStuck(false)
    logout().then(
      () => navigate('/login'),
      () => setStuck(true),
    )
  }

  const places: [boolean, string, IconName, string, string][] = [
    [true, '/board/mine', 'board', 'My posts', 'Roles you shared on the board'],
    [true, '/settings', 'settings', 'Settings', 'Colours, reminders, your data'],
    [Boolean(connector), '/connected-apps', 'ask', 'Connected apps', 'AI apps you let into your tracker'],
    [Boolean(dira), '/dira', 'dira', 'Dira', 'Your career compass'],
    [Boolean(me.is_admin), '/admin', 'moderation', 'Moderation', 'Posts and reports to look at'],
  ]
  return (
    <div className="profile">
      <div className="profile-top">
        <Avatar handle={handle} />
        <h1>{handle ?? 'Your profile'}</h1>
      </div>
      <section className="panel" aria-label="Account">
        <AccountDetails handle={handle} onHandle={setSavedHandle} />
      </section>
      <ul className="profile-links">
        {places.map(
          ([on, to, icon, name, what]) =>
            on && (
              <li key={to}>
                <Link to={to} aria-describedby={`about-${icon}`}>
                  <Icon name={icon} />
                  <span className="profile-name">{name}</span>
                </Link>
                <span id={`about-${icon}`} className="muted">
                  {what}
                </span>
              </li>
            ),
        )}
      </ul>
      <button type="button" onClick={signOut}>
        <Icon name="signout" />
        Sign out
      </button>
      <FormError message={stuck ? "We couldn't sign you out, so you're still signed in. Please try again." : null} />
    </div>
  )
}
