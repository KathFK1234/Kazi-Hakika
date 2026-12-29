import { Fragment, lazy, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from 'react-router'
import { api, type Meta } from './api'
import { useLeaveAi } from './ask/useLeaveAi'
import { AuthProvider } from './auth'
import { Pane, VisitorBar } from './components/Frame'
import { Unsure } from './components/Unsure'
import { WhenKnown } from './components/WhenKnown'
import { useAuth } from './auth-context'
import { AdminPage } from './pages/AdminPage'
import { ApplicationPage } from './pages/ApplicationPage'
import { BoardPage } from './pages/BoardPage'
import { BoardEditPage } from './pages/BoardEditPage'
import { BoardPostPage, MyPostsPage } from './pages/BoardPostPage'
import { CheckerPage } from './pages/CheckerPage'
import { CheckinPage } from './pages/CheckinPage'
import { DiraPage } from './pages/DiraPage'
import { MapPage } from './pages/MapPage'
import { PatternsPage } from './pages/PatternsPage'
import { SupportPage } from './pages/SupportPage'
import { FeaturesContext, LinksContext, MetaStateContext, NO_LINKS, type MetaState } from './features'
import { HomePage } from './pages/HomePage'
import { LandingPage } from './pages/LandingPage'
import { ForgotPasswordPage, LoginPage, ResetPasswordPage, SignupPage, VerifyEmailPage } from './pages/AuthPages'
import { PrivacyPage } from './pages/PrivacyPage'
import { TermsPage } from './pages/TermsPage'
import { TipsPage } from './pages/TipsPage'
import { GoodbyePage, SettingsPage } from './pages/SettingsPage'
import { ProfilePage } from './pages/ProfilePage'
import { TrackerPage } from './pages/TrackerPage'
import { comeBackTo } from './comeBack'
import { ConnectPage } from './pages/ConnectPage'
import { ConnectedAppsPage } from './pages/ConnectedAppsPage'
import { ConsentPage } from './pages/ConsentPage'
import { Part } from './components/Part'
import { useTitle } from './useTitle'
import { Loading, Sunrise } from './components/Loading'

// The chat and what it needs load only on /ask.
const AskPage = lazy(() => import('./pages/AskPage'))

const AskTrackerPage = lazy(() => import('./pages/AskTrackerPage'))

const FALLBACK: Meta = { name: 'Kazi Hakika', tagline: 'verified roles, tracked your way.' }

// Long enough for the server to wake up. An answer that comes later still counts.
const META_WAIT_MS = 15_000

function useMeta(): { meta: Meta } & MetaState {
  const [meta, setMeta] = useState<Meta>(FALLBACK)
  const [state, setState] = useState<MetaState['state']>('loading')
  const [tries, setTries] = useState(0)
  useEffect(() => {
    let active = true
    const waited = window.setTimeout(() => setState('failed'), META_WAIT_MS)
    api.meta().then(
      (m) => {
        window.clearTimeout(waited)
        if (!active) return
        setMeta(m)
        setState(m.features ? 'ready' : 'failed')
      },
      () => {
        window.clearTimeout(waited)
        // The fallback name stays; what is optional stays away.
        if (active) setState('failed')
      },
    )
    return () => {
      window.clearTimeout(waited)
      active = false
    }
  }, [tries])
  const retry = useCallback(() => {
    setState('loading')
    setTries((n) => n + 1)
  }, [])
  return { meta, state, retry }
}

/** With comeBack, signing in returns here (the consent page, mid-connection). */
function RequireAuth({ children, comeBack = false }: { children: ReactNode; comeBack?: boolean }) {
  const { me, loading, unsure } = useAuth()
  const { pathname, search } = useLocation()
  if (loading) return <Loading />
  if (unsure) return <Unsure />
  if (!me) return <Navigate to="/login" replace state={comeBack ? { from: pathname + search } : null} />
  // Someone else signed in, maybe in another tab: nothing on the page stays.
  return <Fragment key={me.id}>{children}</Fragment>
}

/** "/" is their own Home when signed in, and the landing page otherwise. */
function Home() {
  const { me, loading, unsure } = useAuth()
  if (loading) return <Loading />
  if (unsure) return <Unsure />
  return me ? <HomePage key={me.id} /> : <LandingPage />
}

function GuestOnly({ children }: { children: ReactNode }) {
  const { me, loading, unsure } = useAuth()
  const { state } = useLocation()
  if (loading) return <Loading />
  if (unsure) return <Unsure />
  if (me) return <Navigate to={comeBackTo(state)} replace />
  return children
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
  return (
    <section className="lost">
      <h1>Page not found</h1>
      <p>That link may be old or mistyped.</p>
      <Link className="button primary" to="/">
        Go to the home page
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
    // From its very top: by itself, the focus would scroll the heading under the bar.
    document.getElementById('main')?.focus({ preventScroll: true })
    document.documentElement.scrollTop = 0
  }, [pathname])
}

export function AppRoutes() {
  const { meta, state, retry } = useMeta()
  const metaState = useMemo(() => ({ state, retry }), [state, retry])
  const dira = meta.features?.dira ?? false
  const connector = meta.features?.connector ?? false
  const assistant = meta.features?.assistant ?? false
  const assistant_tracker = meta.features?.assistant_tracker ?? false
  const invite_only = meta.features?.invite_only ?? false
  const terms = meta.features?.terms ?? false
  const counts = meta.features?.counts ?? false
  const email = meta.features?.email ?? null
  const links = meta.links ?? NO_LINKS
  const tips = Boolean(links.tip_kenya || links.tip_international)
  const { me, loading } = useAuth()
  const front = useLocation().pathname === '/' && !me
  useLeaveAi(assistant_tracker)
  useFocusMainOnNavigate()
  // Until it is known who is here, neither frame is right: showing one and
  // then the other would move the whole page. The page loads meanwhile.
  const frame = loading ? 'wait' : me ? 'pane' : 'bar'
  return (
    <MetaStateContext.Provider value={metaState}>
    <FeaturesContext.Provider value={{ dira, connector, assistant, assistant_tracker, invite_only, terms, counts, email }}>
    <LinksContext.Provider value={links}>
    <div className={`shell${front ? ' front' : ''}`} data-frame={frame}>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      {loading ? (
        <div className="splash" aria-hidden="true">
          {meta.name}
          <Sunrise />
        </div>
      ) : me ? (
        <Pane meta={meta} dira={dira} admin={me.is_admin} />
      ) : (
        <VisitorBar meta={meta} />
      )}
      <div className="page">
        <UnverifiedBanner />
        <main id="main" tabIndex={-1}>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/applications" element={<RequireAuth><TrackerPage /></RequireAuth>} />
            <Route path="/profile" element={<RequireAuth><ProfilePage /></RequireAuth>} />
            <Route path="/applications/new" element={<RequireAuth><ApplicationPage /></RequireAuth>} />
            <Route path="/applications/:id" element={<RequireAuth><ApplicationPage /></RequireAuth>} />
            <Route path="/settings" element={<RequireAuth><SettingsPage /></RequireAuth>} />
            <Route path="/settings/reminders" element={<RequireAuth><SettingsPage part="reminders" /></RequireAuth>} />
            <Route path="/settings/data" element={<RequireAuth><SettingsPage part="data" /></RequireAuth>} />
            <Route path="/connect" element={<ConnectPage />} />
            <Route path="/connected-apps" element={<RequireAuth><ConnectedAppsPage /></RequireAuth>} />
            <Route path="/oauth/authorize" element={<RequireAuth comeBack><ConsentPage /></RequireAuth>} />
            <Route path="/board" element={<BoardPage />} />
            <Route path="/board/new" element={<RequireAuth><BoardPostPage /></RequireAuth>} />
            <Route path="/board/:id/edit" element={<RequireAuth><BoardEditPage /></RequireAuth>} />
            <Route path="/board/mine" element={<RequireAuth><MyPostsPage /></RequireAuth>} />
            <Route path="/check" element={<CheckerPage />} />
            {assistant && <Route path="/ask" element={<Part name="The chat"><AskPage /></Part>} />}
            {assistant_tracker && (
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
            {/* Until the features are known, this may be the address of one. */}
            <Route path="*" element={<WhenKnown page><NotFound /></WhenKnown>} />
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
    </div>
    </LinksContext.Provider>
    </FeaturesContext.Provider>
    </MetaStateContext.Provider>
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
