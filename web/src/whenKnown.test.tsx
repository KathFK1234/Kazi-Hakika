import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { vi } from 'vitest'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { ME, META, mockApi } from './test/mockApi'
import { heldBack } from './test/heldBack'

// What a page says about the site depends on what is switched on. While that
// isn't known, or can't be, no page may guess.

const ALL_ON = {
  ...META,
  features: { dira: true, connector: true, assistant: true, invite_only: true, terms: true, counts: true, email: 'brevo' },
}
const GUESSES =
  /Resend|Brevo|isn.t switched on|don.t keep any counts|Page not found|short notice while|Being built now|codes aren.t asked|Counting is off/

const PAGES: [path: string, signedIn: boolean, once: RegExp][] = [
  ['/privacy', false, /Brevo, a service based in France/],
  ['/signup', false, /Invite code/],
  ['/connect', false, /Every app asks for this address/],
  ['/connected-apps', true, /No apps are connected/],
  ['/terms', false, /Terms/],
  ['/admin', true, /Only people with a code can sign up/],
]

function open(path: string, signedIn: boolean, meta: () => unknown) {
  mockApi({
    'GET /api/meta': meta as () => { status?: number; body?: unknown },
    'GET /api/auth/me': () => (signedIn ? { body: { ...ME, is_admin: true } } : { status: 401, body: { detail: 'Please sign in.' } }),
    'GET /api/connections': [],
    'GET /api/admin/queue': { pending: [], reported: [], companies: [], hidden: [], withdrawn: [], flagged: [] },
    'GET /api/admin/nea': { total: 0, synced_at: null },
    'GET /api/admin/invites': { items: [], places_left: 50, max_places: 50 },
    'GET /api/admin/counts': () => ({ body: [] }),
  })
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
}
const text = () => screen.getByRole('main').textContent ?? ''

describe.each(PAGES)('%s', (path, signedIn, once) => {
  it('guesses nothing while the answer is on its way', async () => {
    const meta = heldBack(1)
    open(path, signedIn, meta.answer)
    await waitFor(() => expect(document.querySelector('.shell')).not.toHaveAttribute('data-frame', 'wait'))
    // The page's own loading line may come first and go: wait for the lasting one.
    await waitFor(() => expect(screen.getByText('Loading…')).toBeInTheDocument())
    expect(text()).not.toMatch(GUESSES)
    await meta.late({ body: ALL_ON })
    await waitFor(() => expect(text()).toMatch(once))
    // The part about the chat loads by itself, a moment later.
    await waitFor(() => expect(screen.queryByText('Loading…')).toBeNull())
  })

  it('says so when there is no answer, and tries again', async () => {
    let works = false
    open(path, signedIn, () => (works ? { body: ALL_ON } : { status: 503, body: { detail: 'Busy.' } }))
    const again = await screen.findByRole('button', { name: 'Try again' })
    expect(screen.getByText("This part didn't load")).toBeInTheDocument()
    expect(text()).not.toMatch(GUESSES)
    works = true
    await userEvent.click(again)
    await waitFor(() => expect(text()).toMatch(once))
    expect(screen.getByRole('main')).toHaveFocus()
  })
})

it('names who is responsible even when the rest of /privacy cannot load', async () => {
  open('/privacy', false, () => ({ status: 503, body: {} }))
  await screen.findByRole('button', { name: 'Try again' })
  expect(screen.getByRole('heading', { name: 'Who is responsible' })).toBeInTheDocument()
})

it('says nothing on the front page about what is coming until it is known', async () => {
  open('/', false, () => ({ status: 503, body: {} }))
  await screen.findByText('What does it cost?')
  expect(screen.queryByText('What is coming next?')).toBeNull()
})

it('says so when no answer ever comes, and still takes a late one', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    const meta = heldBack(1)
    open('/signup', false, meta.answer)
    await screen.findByText('Loading…')
    await act(() => vi.advanceTimersByTimeAsync(15_000))
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
    await meta.late({ body: ALL_ON })
    expect(await screen.findByLabelText(/Invite code/)).toBeInTheDocument()
  } finally {
    vi.useRealTimers()
  }
})

it('names the tab when the whole page is missing', async () => {
  document.title = 'Board · Kazi Hakika'
  open('/ask', false, () => ({ status: 503, body: {} }))
  await screen.findByRole('button', { name: 'Try again' })
  // Set by an effect, which may run just after the button appears.
  await waitFor(() => expect(document.title).toBe("This page didn't load · Kazi Hakika"))
})

it('takes an answer without a feature list for no answer', async () => {
  open('/signup', false, () => ({ body: { name: 'Kazi Hakika', tagline: '' } }))
  expect(await screen.findByRole('button', { name: 'Try again' })).toBeInTheDocument()
})

it('leaves a page that has loaded alone, however long it stays open', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    open('/signup', false, () => ({ body: ALL_ON }))
    await screen.findByLabelText(/Invite code/)
    await act(() => vi.advanceTimersByTimeAsync(60_000))
    expect(screen.getByLabelText(/Invite code/)).toBeInTheDocument()
  } finally {
    vi.useRealTimers()
  }
})
