import { useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { Link, NavLink, useLocation, useNavigate } from 'react-router'
import type { Meta } from '../api'
import { useAuth } from '../auth-context'
import { isSlim, setSlim } from '../pane'
import { useFeatures } from '../features'
import { FormError } from './Field'
import { Icon, type IconName } from './Icon'
import { ThemeSwitch } from './ThemeSwitch'

function Item({ to, icon, end, children }: { to: string; icon: IconName; end?: boolean; children: ReactNode }) {
  return (
    <NavLink to={to} end={end}>
      <Icon name={icon} />
      <span className="label">{children}</span>
    </NavLink>
  )
}

function Brand({ meta }: { meta: Meta }) {
  return (
    <Link to="/" className="brand">
      <Icon name="mark" />
      <span className="label">{meta.name}</span>
    </Link>
  )
}

/** For visitors: one slim bar on top. There is nothing of theirs to move
 *  between yet, so a pane would only take room from the page. On a phone the
 *  places sit in a bar at the bottom, as they do after signing in. */
export function VisitorBar({ meta }: { meta: Meta }) {
  const { assistant } = useFeatures()
  return (
    <header className="visitor-bar">
      <Brand meta={meta} />
      <nav aria-label="Main" className="places">
        <Item to="/board" icon="board">
          Board
        </Item>
        <Item to="/check" icon="check">
          Check a job
        </Item>
        {assistant && (
          <Item to="/ask" icon="ask">
            Ask
          </Item>
        )}
        <Item to="/login" icon="signin">
          Sign in
        </Item>
        <Item to="/signup" icon="signup">
          Create account
        </Item>
      </nav>
      <ThemeSwitch />
    </header>
  )
}

/** For someone signed in: a pane on the left, which folds to a row of icons.
 *  On a phone the same parts sit elsewhere: the name on top, the main places
 *  in a bar at the bottom, the rest behind Menu. */
export function Pane({ meta, dira, admin }: { meta: Meta; dira: boolean; admin: boolean }) {
  const { logout } = useAuth()
  const { assistant } = useFeatures()
  const navigate = useNavigate()
  const { key } = useLocation()
  const [slim, setSlimState] = useState(isSlim)
  // Escape puts a tooltip away until the pointer or the focus moves on.
  const [hushed, setHushed] = useState(false)
  const [stuck, setStuck] = useState(false)
  // The page Menu was opened on, so going anywhere closes it.
  const [openOn, setOpenOn] = useState<string | null>(null)
  const open = openOn === key
  const menu = useRef<HTMLButtonElement>(null)

  function signOut() {
    setStuck(false)
    logout().then(
      () => navigate('/login'),
      () => setStuck(true),
    )
  }

  function fold() {
    setSlim(!slim)
    setSlimState(!slim)
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key !== 'Escape') return
    setHushed(true)
    if (!open) return
    setOpenOn(null)
    menu.current?.focus()
  }

  const moderation = admin && (
    <Item to="/admin" icon="moderation">
      Moderation
    </Item>
  )
  // Five places are as many as a phone's bar holds.
  const crowded = Boolean(dira && assistant)

  const speak = () => setHushed(false)
  return (
    <header className="pane" data-hushed={hushed} onKeyDown={onKeyDown} onPointerOver={speak} onBlur={speak}>
      <div className="pane-top">
        <Brand meta={meta} />
        <button type="button" className="pane-fold" aria-expanded={!slim} aria-controls="pane-places pane-more" onClick={fold}>
          <Icon name="fold" />
          <span className="label">Side menu</span>
        </button>
        <button
          ref={menu}
          type="button"
          className="pane-menu"
          aria-expanded={open}
          aria-controls="pane-more"
          onClick={() => setOpenOn(open ? null : key)}
        >
          <Icon name="menu" />
          Menu
        </button>
      </div>
      <nav aria-label="Main" id="pane-places" className="places">
        <Item to="/" end icon="applications">
          Applications
        </Item>
        <Item to="/board" icon="board">
          Board
        </Item>
        <Item to="/check" icon="check">
          Check a job
        </Item>
        {assistant && (
          <Item to="/ask" icon="ask">
            Ask
          </Item>
        )}
        {dira && (
          <Item to="/dira" icon="dira">
            Dira
          </Item>
        )}
        {!crowded && moderation}
      </nav>
      <div id="pane-more" className="pane-more" data-open={open}>
        <nav aria-label="Account">
          {crowded && moderation}
          <Item to="/settings" icon="settings">
            Settings
          </Item>
          <button type="button" className="link" onClick={signOut}>
            <Icon name="signout" />
            <span className="label">Sign out</span>
          </button>
        </nav>
        <ThemeSwitch />
        <FormError message={stuck ? "We couldn't sign you out, so you're still signed in. Please try again." : null} />
      </div>
    </header>
  )
}
