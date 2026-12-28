import { lazy, useEffect, useRef, useState, type ReactNode } from 'react'
import { BrowserRouter, Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router'
import { api, type Meta } from './api'
import { AuthProvider } from './auth'
import { FormError } from './components/Field'
import { ThemeSwitch } from './components/ThemeSwitch'
import { Unsure } from './components/Unsure'
import { useAuth } from './auth-context'
import { AdminPage } from './pages/AdminPage'
import { ApplicationPage } from './pages/ApplicationPage'
import { BoardPage } from './pages/BoardPage'
import { BoardPostPage, MyPostsPage } from './pages/BoardPostPage'
import { CheckerPage } from './pages/CheckerPage'
import { CheckinPage } from './pages/CheckinPage'
import { DiraPage } from './pages/DiraPage'
import { MapPage } from './pages/MapPage'
import { PatternsPage } from './pages/PatternsPage'
import { SupportPage } from './pages/SupportPage'
import { FeaturesContext, LinksContext, NO_LINKS } from './features'
import { LandingPage } from './pages/LandingPage'
import { ForgotPasswordPage, LoginPage, ResetPasswordPage, SignupPage, VerifyEmailPage } from './pages/AuthPages'
import { PrivacyPage } from './pages/PrivacyPage'
import { TermsPage } from './pages/TermsPage'
import { TipsPage } from './pages/TipsPage'
import { GoodbyePage, SettingsPage } from './pages/SettingsPage'
import { TrackerPage } from './pages/TrackerPage'
import { comeBackTo } from './comeBack'
import { ConnectPage } from './pages/ConnectPage'
import { ConnectedAppsPage } from './pages/ConnectedAppsPage'
import { ConsentPage } from './pages/ConsentPage'
import { Part } from './components/Part'
import { useTitle } from './useTitle'

// The chat and what it needs load only on /ask.
const AskPage = lazy(() => import('./pages/AskPage'))

// The chat on the tracker is in no build but a trial one (`vite build --mode
// trial`, for its browser tests). It waits for AI Connect 0.1.28: until then a
// conversation stays in the tab after signing out, for whoever signs in next.
const AskTrackerPage =
  import.meta.env.MODE === 'production' ? null : lazy(() => import('./pages/AskTrackerPage'))

const FALLBACK: Meta = { name: 'Kazi Hakika', tagline: 'verified roles, tracked your way.' }

function useMeta(): Meta {
  const [meta, setMeta] = useState<Meta>(FALLBACK)
  useEffect(() => {
    let active = true
    api.meta().then(
      (m) => {
        if (active) setMeta(m)
      },
      () => {
        // Keep the fallback name; the page still works, with nothing optional.
        if (active) setMeta({ ...FALLBACK, features: { dira: false, connector: false } })
      },
    )
    return () => {
      active = false
    }
  }, [])
  return meta
}

/** With comeBack, signing in returns here (the consent page, mid-connection). */
function RequireAuth({ children, comeBack = false }: { children: ReactNode; comeBack?: boolean }) {
  const { me, loading, unsure } = useAuth()
  const { pathname, search } = useLocation()
  if (loading) return <p aria-busy="true">Loading…</p>
  if (unsure) return <Unsure />
  if (!me) return <Navigate to="/login" replace state={comeBack ? { from: pathname + search } : null} />
  return children
}

/** "/" is the tracker when signed in, and the landing page otherwise. */
function Home() {
  const { me, loading, unsure } = useAuth()
  if (loading) return <p aria-busy="true">Loading…</p>
  if (unsure) return <Unsure />
  return me ? <TrackerPage /> : <LandingPage />
}

function GuestOnly({ children }: { children: ReactNode }) {
  const { me, loading, unsure } = useAuth()
  const { state } = useLocation()
  if (loading) return <p aria-busy="true">Loading…</p>
  if (unsure) return <Unsure />
  if (me) return <Navigate to={comeBackTo(state)} replace />
  return children
}

function Header({ meta, dira }: { meta: Meta; dira: boolean }) {
  const { me, logout } = useAuth()
  const navigate = useNavigate()
  const [stuck, setStuck] = useState(false)

  function signOut() {
    setStuck(false)
    logout().then(
      () => navigate('/login'),
      () => setStuck(true),
    )
  }

  return (
    <header className="site-header">
      <div className="brand-block">
        <Link to="/" className="brand">
          {meta.name}
        </Link>
        <span className="tagline">{meta.tagline}</span>
      </div>
      <div className="header-tools">
        {me && (
          <nav aria-label="Main">
            <NavLink to="/" end>
              Applications
            </NavLink>
            <NavLink to="/board">Board</NavLink>
            <NavLink to="/check">Check a job</NavLink>
            {dira && <NavLink to="/dira">Dira</NavLink>}
            {me.is_admin && <NavLink to="/admin">Moderation</NavLink>}
            <NavLink to="/settings">Settings</NavLink>
            <button type="button" className="link" onClick={signOut}>
              Sign out
            </button>
          </nav>
        )}
        {!me && (
          <nav aria-label="Main">
            <NavLink to="/board">Board</NavLink>
            <NavLink to="/check">Check a job</NavLink>
            <NavLink to="/login">Sign in</NavLink>
            <NavLink to="/signup">Create account</NavLink>
          </nav>
        )}
        <ThemeSwitch />
      </div>
      <FormError message={me && stuck ? "We couldn't sign you out, so you're still signed in. Please try again." : null} />
    </header>
  )
}

function UnverifiedBanner() {
  const { me } = useAuth()
  if (!me || me.email_verified) return null
  return (
    <p className="banner" role="status">
      Confirm your email to get deadline reminders. Check your inbox, or <Link to="/settings">send a new link</Link>.
    </p>
  )
}

function NotFound() {
  useTitle('Page not found')
  const { me } = useAuth()
  return (
    <section>
      <h1>Page not found</h1>
      <p>That link may be old or mistyped.</p>
      <Link className="button primary" to="/">
        {me ? 'Go to your applications' : 'Go to the home page'}
      </Link>
    </section>
  )
}

/** After in-app navigation, move focus to the new page so it's announced. */
function useFocusMainOnNavigate() {
  const { pathname } = useLocation()
  const first = useRef(true)
  useEffect(() => {
    if (first.current) {
      first.current = false
      return
    }
    document.getElementById('main')?.focus()
  }, [pathname])
}

export function AppRoutes() {
  const meta = useMeta()
  const dira = meta.features?.dira ?? false
  const connector = meta.features?.connector ?? false
  const assistant = meta.features?.assistant ?? false
  const invite_only = meta.features?.invite_only ?? false
  const terms = meta.features?.terms ?? false
  const counts = meta.features?.counts ?? false
  const email = meta.features?.email ?? null
  const links = meta.links ?? NO_LINKS
  const tips = Boolean(links.tip_kenya || links.tip_international)
  useFocusMainOnNavigate()
  return (
    <FeaturesContext.Provider value={{ dira, connector, assistant, invite_only, terms, counts, email }}>
    <LinksContext.Provider value={links}>
    <div className="shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <Header meta={meta} dira={dira} />
      <UnverifiedBanner />
      <main id="main" tabIndex={-1}>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/applications/new" element={<RequireAuth><ApplicationPage /></RequireAuth>} />
          <Route path="/applications/:id" element={<RequireAuth><ApplicationPage /></RequireAuth>} />
          <Route path="/settings" element={<RequireAuth><SettingsPage /></RequireAuth>} />
          <Route path="/connect" element={<ConnectPage />} />
          <Route path="/connected-apps" element={<RequireAuth><ConnectedAppsPage /></RequireAuth>} />
          <Route path="/oauth/authorize" element={<RequireAuth comeBack><ConsentPage /></RequireAuth>} />
          <Route path="/board" element={<BoardPage />} />
          <Route path="/board/new" element={<RequireAuth><BoardPostPage /></RequireAuth>} />
          <Route path="/board/mine" element={<RequireAuth><MyPostsPage /></RequireAuth>} />
          <Route path="/check" element={<CheckerPage />} />
          {(assistant || !meta.features) && (
            <Route path="/ask" element={assistant ? <Part name="The chat"><AskPage /></Part> : <p aria-busy="true">Loading…</p>} />
          )}
          {assistant && AskTrackerPage && (
            <Route path="/ask/tracker" element={<RequireAuth><Part name="The chat"><AskTrackerPage /></Part></RequireAuth>} />
          )}
          <Route path="/admin" element={<RequireAuth><AdminPage /></RequireAuth>} />
          {dira && (
            <>
              <Route path="/dira" element={<RequireAuth><DiraPage /></RequireAuth>} />
              <Route path="/dira/checkin" element={<RequireAuth><CheckinPage /></RequireAuth>} />
              <Route path="/dira/map" element={<RequireAuth><MapPage /></RequireAuth>} />
              <Route path="/dira/patterns" element={<RequireAuth><PatternsPage /></RequireAuth>} />
              <Route path="/support" element={<SupportPage />} />
            </>
          )}
          <Route path="/login" element={<GuestOnly><LoginPage /></GuestOnly>} />
          <Route path="/signup" element={<GuestOnly><SignupPage /></GuestOnly>} />
          <Route path="/forgot-password" element={<ForgotPasswordPage />} />
          <Route path="/reset-password" element={<ResetPasswordPage />} />
          <Route path="/verify-email" element={<VerifyEmailPage />} />
          <Route path="/goodbye" element={<GoodbyePage />} />
          {terms && <Route path="/terms" element={<TermsPage />} />}
          {tips && <Route path="/tips" element={<TipsPage />} />}
          <Route path="/privacy" element={<PrivacyPage />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
      <footer className="site-footer">
        <p>
          {meta.name}: {meta.tagline} We never apply for you and never promise a job.{' '}
          <Link to="/privacy">Your data</Link>
          {' · '}
          <Link to="/connect">Use your own AI</Link>
          {dira && (
            <>
              {' · '}
              <Link to="/support">Support</Link>
            </>
          )}
          {terms && (
            <>
              {' · '}
              <Link to="/terms">Terms</Link>
            </>
          )}
          {tips && (
            <>
              {' · '}
              <Link to="/tips">Buy us a coffee</Link>
            </>
          )}
          {links.feedback && (
            <>
              {' · '}
              {/* rel: a form on another site shouldn't learn which page this was. */}
              <a href={links.feedback} rel="noopener noreferrer">
                Send feedback
              </a>
            </>
          )}
        </p>
      </footer>
    </div>
    </LinksContext.Provider>
    </FeaturesContext.Provider>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </BrowserRouter>
  )
}
