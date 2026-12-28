import { useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { Link, NavLink } from 'react-router'
import type { Meta } from '../api'
import { useAuth } from '../auth-context'
import { move } from '../motion'
import { isSlim, setSlim } from '../pane'
import { useFeatures } from '../features'
import { Avatar } from './Avatar'
import { Icon, type IconName } from './Icon'
import { ThemeSwitch } from './ThemeSwitch'

type ItemProps = { to: string; icon: IconName; end?: boolean; wide?: boolean; children: ReactNode }

/** `wide`: only where there is room for it. */
function Item({ to, icon, end, wide, children }: ItemProps) {
  return (
    <NavLink to={to} end={end} className={wide ? 'wide-only' : undefined}>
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
 *  On a phone the same parts sit elsewhere: the name, the theme and the
 *  profile on top, the main places in a bar at the bottom. What that bar has
 *  no room for is on the profile page too. */
export function Pane({ meta, dira, admin }: { meta: Meta; dira: boolean; admin: boolean }) {
  const { me } = useAuth()
  const { assistant } = useFeatures()
  const [slim, setSlimState] = useState(isSlim)
  // Escape puts a tooltip away until the pointer or the focus moves on.
  const [hushed, setHushed] = useState(false)
  const handle = me?.handle_chosen ? me.handle : null

  // Folded or not, the page takes its new width at once and slides there.
  const from = useRef<number | null>(null)
  const main = () => document.getElementById('main')
  function fold() {
    from.current = main()?.getBoundingClientRect().left ?? null
    setSlim(!slim)
    setSlimState(!slim)
  }

  useLayoutEffect(() => {
    if (from.current === null) return
    const by = from.current - (main()?.getBoundingClientRect().left ?? 0)
    from.current = null
    move(main(), [{ transform: `translateX(${by}px)` }, { transform: 'none' }])
    // Past the window's edge meanwhile, without a scrollbar coming and going.
    move(document.documentElement, [{ overflowX: 'clip' }, { overflowX: 'clip' }])
  }, [slim])

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === 'Escape') setHushed(true)
  }

  const speak = () => setHushed(false)
  return (
    <header className="pane" data-hushed={hushed} onKeyDown={onKeyDown} onPointerOver={speak} onBlur={speak}>
      <div className="pane-top">
        <Brand meta={meta} />
        <button type="button" className="pane-fold" aria-expanded={!slim} aria-controls="pane-places pane-more" onClick={fold}>
          <Icon name="fold" />
          <span className="label">Side menu</span>
        </button>
      </div>
      <nav aria-label="Main" id="pane-places" className="places">
        <Item to="/" end icon="home">
          Home
        </Item>
        <Item to="/applications" icon="applications">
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
        {/* Five places are as many as a phone's bar holds. */}
        {dira && (
          <Item to="/dira" icon="dira" wide>
            Dira
          </Item>
        )}
        {admin && (
          <Item to="/admin" icon="moderation" wide>
            Moderation
          </Item>
        )}
      </nav>
      <div id="pane-more" className="pane-more">
        <ThemeSwitch />
        <nav aria-label="Account">
          <NavLink to="/profile" className="to-profile">
            <Avatar handle={handle} />
            <span className="label">
              {handle && <span className="visually-hidden">Profile:</span>} {handle ?? 'Profile'}
            </span>
          </NavLink>
        </nav>
      </div>
    </header>
  )
}
