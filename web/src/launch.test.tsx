import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { answer } from './test/answer'
import { ME, META, mockApi } from './test/mockApi'

const signedOut = () => ({ status: 401, body: { detail: 'Please sign in.' } })
const features = (f: object) => ({ ...META, features: { dira: false, connector: false, ...f } })

function open(path: string, routes: Record<string, object>) {
  const calls = mockApi({ 'GET /api/auth/me': signedOut, ...routes })
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
  return { calls, user: userEvent.setup() }
}

afterEach(() => window.history.replaceState(null, '', '/'))

describe('invites', () => {
  it('asks for no code, and sends none, while sign-up is open', async () => {
    const { calls, user } = open('/signup', { 'GET /api/meta': META, 'POST /api/auth/signup': { detail: 'Check your email.' } })
    await user.type(await screen.findByLabelText('Email'), 'a@example.com')
    expect(screen.queryByLabelText('Invite code')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')?.body).not.toHaveProperty('invite_code')
  })

  it('takes the code from an invite link, and off the address bar', async () => {
    window.history.replaceState(null, '', '/signup#invite=ABCDE-FGHJK')
    const { calls, user } = open('/signup', {
      'GET /api/meta': features({ invite_only: true }),
      'POST /api/auth/signup': { detail: 'Check your email.' },
    })
    expect(await screen.findByLabelText('Invite code')).toHaveValue('ABCDE-FGHJK')
    await waitFor(() => expect(window.location.hash).toBe(''))
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'POST')?.body).toMatchObject({ invite_code: 'ABCDE-FGHJK' }))
  })

  it('says why a code was refused', async () => {
    const { user } = open('/signup', {
      'GET /api/meta': features({ invite_only: true }),
      'POST /api/auth/signup': () => ({ status: 403, body: { detail: "That invite code isn't valid, or has been used up or expired." } }),
    })
    await user.type(await screen.findByLabelText('Invite code'), 'NOPE')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByRole('alert')).toHaveTextContent("isn't valid")
  })
})

describe('the admin page', () => {
  const routes = {
    'GET /api/meta': features({ invite_only: true }),
    'GET /api/auth/me': { ...ME, is_admin: true },
    'GET /api/admin/queue': { pending: [], reported: [], companies: [], hidden: [], withdrawn: [], flagged: [] },
    'GET /api/admin/nea': { total: 0, synced_at: null },
    'GET /api/admin/invites': {
      items: [
        { id: 'i1', max_uses: 5, used_count: 2, expires_at: '2099-01-02T09:00:00Z' },
        { id: 'i2', max_uses: 1, used_count: 1, expires_at: '2099-01-02T09:00:00Z' },
        { id: 'i3', max_uses: 1, used_count: 0, expires_at: '2020-01-02T09:00:00Z' },
      ],
      places_left: 43,
      max_places: 50,
    },
    'GET /api/admin/counts': () => ({
      body: [
        { day: '2026-12-01', name: 'check', count: 4 },
        { day: '2026-12-01', name: 'tool:list_applications', count: 7 },
        { day: '2026-11-30', name: 'check', count: 2 },
      ],
    }),
  }

  it('makes a code, shows it once and lists only those that still work', async () => {
    const { calls, user } = open('/admin', {
      ...routes,
      'POST /api/admin/invites': { id: 'i4', max_uses: 3, used_count: 0, expires_at: '2099-01-02T09:00:00Z', code: 'ABCDE-FGHJK' },
    })
    expect(await screen.findByText(/43 of 50 places are left/)).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /Stop the code/ })).toHaveLength(1)
    const uses = screen.getByLabelText('People it lets in')
    await user.clear(uses)
    await user.type(uses, '3')
    await user.click(screen.getByRole('button', { name: 'Make a code' }))
    expect(await screen.findByText('ABCDE-FGHJK')).toBeInTheDocument()
    expect(screen.getByText(/signup#invite=ABCDE-FGHJK/)).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ uses: 3, days: 30 })
  })

  it('stops a code only after asking', async () => {
    const { calls, user } = open('/admin', { ...routes, 'POST /api/admin/invites/i1/revoke': { id: 'i1' } })
    const stop = await screen.findByRole('button', { name: /Stop the code/ })
    await user.click(stop)
    await answer('Cancel')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.click(stop)
    await answer('Stop it')
    await waitFor(() => expect(calls.some((c) => c.path === '/api/admin/invites/i1/revoke')).toBe(true))
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Invites' })).toHaveFocus())
  })

  it('says when counting is off, and not when it is on', async () => {
    open('/admin', routes)
    expect(await screen.findByText(/Counting is off/)).toBeInTheDocument()
    cleanup()
    open('/admin', { ...routes, 'GET /api/meta': features({ invite_only: true, counts: true }) })
    await screen.findByRole('table')
    expect(screen.queryByText(/Counting is off/)).toBeNull()
  })

  it('shows the totals, a day a row', async () => {
    open('/admin', routes)
    const table = await screen.findByRole('table')
    const rows = within(table).getAllByRole('row')
    expect(rows.map((r) => [...r.querySelectorAll('th, td')].map((c) => c.textContent))).toEqual([
      ['Day', 'Jobs checked', 'AI tool: list applications'],
      ['All 30 days', '6', '7'],
      [expect.stringContaining('2026'), '4', '7'],
      [expect.stringContaining('2026'), '2', '0'],
    ])
  })
})

describe('what /privacy says is counted', () => {
  it('says nothing is counted while counting is off', async () => {
    open('/privacy', { 'GET /api/meta': META })
    expect(await screen.findByText(/don.t keep any counts/)).toBeInTheDocument()
    expect(screen.queryByText(/One number a day/)).toBeNull()
  })

  it('says what is counted once it is on', async () => {
    open('/privacy', { 'GET /api/meta': features({ counts: true }) })
    expect(await screen.findByText(/One number a day/)).toBeInTheDocument()
    expect(screen.queryByText(/don.t keep any counts/)).toBeNull()
  })

  it('says the host logs IP addresses, while the app never saves them', async () => {
    open('/privacy', { 'GET /api/meta': META })
    expect(await screen.findByText(/logs\s+each request to the app: your IP address/)).toBeInTheDocument()
    expect(screen.getByText(/never saves it/)).toBeInTheDocument()
    expect(screen.queryByText(/it isn.t saved\./)).toBeNull()
  })

  it('says board links are visited again while the role is on the board', async () => {
    open('/privacy', { 'GET /api/meta': META })
    expect(await screen.findByText(/visits its link again about once a day/)).toBeInTheDocument()
    expect(screen.queryByText(/visits it once/)).toBeNull()
  })

  it('says invite codes are kept hashed, never with who used them', async () => {
    open('/privacy', { 'GET /api/meta': features({ invite_only: true }) })
    expect(await screen.findByText(/each code only scrambled \(hashed\).*never which account used it/)).toBeInTheDocument()
  })
})

describe('the owner’s links and the terms', () => {
  it('shows none of them until they are set', async () => {
    open('/', { 'GET /api/meta': META })
    const footer = await screen.findByRole('contentinfo')
    expect(within(footer).queryByText(/Terms|coffee|feedback/)).toBeNull()
  })

  it.each([['/terms'], ['/tips']])('has no %s page until then', async (path) => {
    open(path, { 'GET /api/meta': META })
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  })

  it('shows them on every page once set', async () => {
    const { user } = open('/privacy', {
      'GET /api/meta': {
        ...features({ terms: true }),
        links: { feedback: 'mailto:hello@example.com', tip_kenya: 'https://example.com/ke', tip_international: null },
      },
    })
    const footer = await screen.findByRole('contentinfo')
    expect(await within(footer).findByRole('link', { name: 'Send feedback' })).toHaveAttribute('href', 'mailto:hello@example.com')
    expect(screen.queryByText(/come before launch/)).toBeNull()
    await user.click(within(footer).getByRole('link', { name: 'Buy us a coffee' }))
    const tip = await screen.findByRole('link', { name: 'Tip with M-Pesa' })
    expect(tip).toHaveAttribute('href', 'https://example.com/ke')
    expect(tip).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.queryByRole('link', { name: 'Tip from outside Kenya' })).toBeNull()
    await user.click(within(footer).getByRole('link', { name: 'Terms' }))
    expect(await screen.findByRole('heading', { name: 'Terms, in plain words' })).toBeInTheDocument()
  })

  it('mentions the terms at sign-up only when there are some', async () => {
    open('/signup', { 'GET /api/meta': features({ terms: true }) })
    expect(await screen.findByText(/you agree to the/)).toBeInTheDocument()
  })
})

it.each([[true], [false]])('the notice says what is counted once counting is on (connector %s)', async (connector) => {
  open('/privacy', { 'GET /api/meta': features({ connector, counts: true }) })
  const heading = await screen.findByRole('heading', { name: 'What we count' })
  const text = heading.nextElementSibling?.textContent ?? ''
  expect(text).toContain('Nothing in Dira is counted')
  await waitFor(() => expect(heading.nextElementSibling?.textContent?.includes('a connected app can do')).toBe(connector))
})

it.each([[true, true], [true, false], [false, true], [false, false]])(
  'no page of text runs two sentences together (dira %s, connector %s)',
  async (dira, connector) => {
    for (const path of ['/privacy', '/terms', '/connect']) {
      open(path, { 'GET /api/meta': features({ dira, connector, terms: true, counts: true, invite_only: true }) })
      const heading = await screen.findByRole('heading', { level: 1 })
      await screen.findByRole('link', { name: 'Terms' })
      const blocks = [...(heading.closest('article')?.querySelectorAll('p, li') ?? [])]
      expect(blocks.map((b) => b.textContent).filter((t) => /[a-z)][.;:,][A-Z]/.test(t ?? ''))).toEqual([])
      cleanup()
    }
  },
)
