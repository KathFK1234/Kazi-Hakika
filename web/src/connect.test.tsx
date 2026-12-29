import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { vi } from 'vitest'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { comeBackTo } from './comeBack'
import { answer } from './test/answer'
import { ME, META, mockApi } from './test/mockApi'

vi.mock('./leave', () => ({ leaveTo: vi.fn() }))
const { leaveTo } = await import('./leave')

const ON = { ...META, features: { dira: false, connector: true } }
const QUERY =
  '?client_id=c1&redirect_uri=https%3A%2F%2Fapp.example%2Fcb&response_type=code&code_challenge=x' +
  '&code_challenge_method=S256&scope=tracker%3Aread+tracker%3Awrite+board%3Awrite&resource=r&state=s&prompt=consent'
const INFO = {
  client_name: 'Assistant',
  redirect_host: 'app.example',
  loopback: false,
  scopes: ['tracker:read', 'tracker:write', 'board:write'],
}
const BASE = {
  'GET /api/meta': ON,
  'GET /api/auth/me': ME,
  'POST /api/oauth/request': INFO,
  'POST /api/oauth/decision': { return_to: 'https://app.example/cb?code=1' },
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
}

beforeEach(() => vi.mocked(leaveTo).mockClear())

describe('consent page', () => {
  it('says who is asking, where the answer goes and what it may do', async () => {
    mockApi(BASE)
    renderAt('/oauth/authorize' + QUERY)
    expect(await screen.findByText('Assistant')).toBeInTheDocument()
    expect(screen.getByText('Assistant').tagName).toBe('BDI')
    expect(screen.getByText('app.example')).toBeInTheDocument()
    expect(screen.getByText(/haven't checked this app/)).toBeInTheDocument()
    const boxes = within(screen.getByRole('group', { name: 'It may' })).getAllByRole('checkbox')
    expect(boxes).toHaveLength(3)
    expect(screen.getByText(/may be outside Kenya/)).toBeInTheDocument()
    // A new tab: following it must not lose the request.
    expect(screen.getByRole('link', { name: /how your data is used/ })).toHaveAttribute('target', '_blank')
    // Reading only: both write permissions wait to be ticked.
    expect(boxes.map((b) => (b as HTMLInputElement).checked)).toEqual([true, false, false])
  })

  it('sends only what was ticked, with the CSRF token, then goes to the returned address', async () => {
    const calls = mockApi(BASE)
    renderAt('/oauth/authorize' + QUERY)
    const user = userEvent.setup()
    const allow = await screen.findByRole('button', { name: 'Allow' })
    // Until the page has settled, a click does nothing, but focus stays.
    expect(allow).toHaveAttribute('aria-disabled', 'true')
    await user.click(allow)
    expect(allow).toHaveFocus()
    expect(calls.some((c) => c.path === '/api/oauth/decision')).toBe(false)
    await waitFor(() => expect(allow).toHaveAttribute('aria-disabled', 'false'), { timeout: 2000 })
    await user.click(allow)
    await waitFor(() => expect(leaveTo).toHaveBeenCalledWith('https://app.example/cb?code=1'))
    const call = calls.find((c) => c.path === '/api/oauth/decision')
    expect(call?.headers['X-CSRF-Token']).toBe('csrf-123')
    expect(call?.body).toEqual({
      client_id: 'c1',
      redirect_uri: 'https://app.example/cb',
      response_type: 'code',
      code_challenge: 'x',
      code_challenge_method: 'S256',
      scope: 'tracker:read tracker:write board:write',
      resource: 'r',
      state: 's',
      approve: true,
      scopes: ['tracker:read'],
    })
  })

  it('unticking reading also unticks updating, and updating brings reading back', async () => {
    mockApi(BASE)
    renderAt('/oauth/authorize' + QUERY)
    const user = userEvent.setup()
    const read = await screen.findByRole('checkbox', { name: /Read your applications/ })
    const write = screen.getByRole('checkbox', { name: /Add and update/ })
    await user.click(write)
    await user.click(read)
    expect(write).not.toBeChecked()
    await user.click(write)
    expect(read).toBeChecked()
  })

  it('says of sharing exactly what was approved', async () => {
    mockApi(BASE)
    renderAt('/oauth/authorize' + QUERY)
    // The wording approved on 2026-12-29. A new number a day doesn't change it.
    expect(await screen.findByText('Posts under your handle, with the same checks and the same daily limit as you have here.')).toBeInTheDocument()
  })

  it('sends the write permissions a person ticks, by keyboard', async () => {
    const calls = mockApi(BASE)
    renderAt('/oauth/authorize' + QUERY)
    const user = userEvent.setup()
    const write = await screen.findByRole('checkbox', { name: /Add and update/ })
    const share = screen.getByRole('checkbox', { name: /Share roles/ })
    screen.getByRole('checkbox', { name: /Read your applications/ }).focus()
    await user.tab()
    expect(write).toHaveFocus()
    await user.keyboard(' ')
    await user.tab()
    expect(share).toHaveFocus()
    await user.keyboard(' ')
    const allow = screen.getByRole('button', { name: 'Allow' })
    await waitFor(() => expect(allow).toHaveAttribute('aria-disabled', 'false'), { timeout: 2000 })
    allow.focus()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(leaveTo).toHaveBeenCalled())
    expect(calls.find((c) => c.path === '/api/oauth/decision')?.body).toMatchObject({
      scopes: ['tracker:read', 'tracker:write', 'board:write'],
    })
  })

  it.each([['tracker:write'], ['board:write']])('starts with nothing ticked for an app asking only for %s', async (scope) => {
    const calls = mockApi({ ...BASE, 'POST /api/oauth/request': { ...INFO, scopes: [scope] } })
    renderAt('/oauth/authorize' + QUERY)
    const user = userEvent.setup()
    const box = await screen.findByRole('checkbox')
    const allow = screen.getByRole('button', { name: 'Allow' })
    expect(box).not.toBeChecked()
    // Said to everyone, and tied to the button that doesn't work yet.
    expect(screen.getByRole('status')).toHaveTextContent('Tick at least one permission')
    expect(allow).toHaveAccessibleDescription(/Tick at least one permission/)
    await new Promise((r) => setTimeout(r, 900))
    await user.click(allow)
    expect(calls.some((c) => c.path === '/api/oauth/decision')).toBe(false)
    await user.click(box)
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
    await user.click(allow)
    await waitFor(() => expect(leaveTo).toHaveBeenCalled())
    expect(calls.find((c) => c.path === '/api/oauth/decision')?.body).toMatchObject({ scopes: [scope] })
  })

  it('can refuse straight away', async () => {
    const calls = mockApi(BASE)
    renderAt('/oauth/authorize' + QUERY)
    await userEvent.click(await screen.findByRole('button', { name: "Don't allow" }))
    await waitFor(() => expect(leaveTo).toHaveBeenCalled())
    expect(calls.find((c) => c.path === '/api/oauth/decision')?.body).toMatchObject({ approve: false, scopes: [] })
  })

  it('needs at least one permission', async () => {
    mockApi({ ...BASE, 'POST /api/oauth/request': { ...INFO, scopes: ['tracker:read'] } })
    renderAt('/oauth/authorize' + QUERY)
    await userEvent.click(await screen.findByRole('checkbox'))
    await new Promise((r) => setTimeout(r, 900))
    const allow = screen.getByRole('button', { name: 'Allow' })
    expect(allow).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(allow)
    expect(leaveTo).not.toHaveBeenCalled()
  })

  it('warns about programs on this computer', async () => {
    mockApi({ ...BASE, 'POST /api/oauth/request': { ...INFO, redirect_host: 'localhost', loopback: true } })
    renderAt('/oauth/authorize' + QUERY)
    expect(await screen.findByText(/program running on this computer/)).toBeInTheDocument()
  })

  it('never redirects by itself when the request is bad', async () => {
    mockApi({
      ...BASE,
      'POST /api/oauth/request': () => ({
        status: 400,
        body: { detail: { message: 'PKCE is required.', return_to: 'https://app.example/cb?error=x' } },
      }),
    })
    renderAt('/oauth/authorize' + QUERY)
    expect(await screen.findByRole('alert')).toHaveTextContent('PKCE is required.')
    expect(leaveTo).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Go back to the app' }))
    expect(leaveTo).toHaveBeenCalledWith('https://app.example/cb?error=x')
  })

  it('offers no way back to an address that did not match', async () => {
    mockApi({
      ...BASE,
      'POST /api/oauth/request': () => ({ status: 400, body: { detail: { message: 'Stopped.', return_to: null } } }),
    })
    renderAt('/oauth/authorize' + QUERY)
    expect(await screen.findByRole('alert')).toHaveTextContent('Stopped.')
    expect(screen.queryByRole('button', { name: 'Go back to the app' })).toBeNull()
  })

  it('refuses a request with a repeated parameter, without asking the server', async () => {
    const calls = mockApi(BASE)
    renderAt('/oauth/authorize' + QUERY + '&client_id=c2')
    expect(await screen.findByRole('alert')).toHaveTextContent('could not read')
    expect(calls.some((c) => c.path.startsWith('/api/oauth'))).toBe(false)
  })

  it('says so when the connector is off', async () => {
    const { 'POST /api/oauth/request': _, ...off } = BASE
    mockApi({ ...off, 'GET /api/meta': META })
    renderAt('/oauth/authorize' + QUERY)
    expect(await screen.findByRole('alert')).toHaveTextContent("isn't switched on")
  })

  it('brings people back here after they sign in', async () => {
    let signedIn = false
    mockApi({
      ...BASE,
      'GET /api/auth/me': () => (signedIn ? { body: ME } : { status: 401, body: { detail: 'Please sign in.' } }),
      'POST /api/auth/login': () => {
        signedIn = true
        return { body: { detail: 'ok' } }
      },
    })
    renderAt('/oauth/authorize' + QUERY)
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'wanjiru@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct horse battery')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Assistant')).toBeInTheDocument()
  })

  it('only ever comes back to addresses inside the app', () => {
    expect(comeBackTo({ from: '/oauth/authorize?x=1' })).toBe('/oauth/authorize?x=1')
    for (const from of ['//evil.example', '/\\evil.example', 'https://evil.example', 'javascript:alert(1)', '', 7, null]) {
      expect(comeBackTo({ from })).toBe('/')
    }
    expect(comeBackTo(null)).toBe('/')
  })
})

describe('Dira permissions', () => {
  const DIRA = { ...META, features: { dira: true, connector: true } }
  const scopes = [...INFO.scopes, 'compass:read', 'compass:write']

  it('start unticked, say what they share, and are granted only when ticked', async () => {
    const calls = mockApi({ ...BASE, 'GET /api/meta': DIRA, 'POST /api/oauth/request': { ...INFO, scopes } })
    renderAt('/oauth/authorize' + QUERY)
    const read = await screen.findByRole('checkbox', { name: /Read your Dira check-ins/ })
    const add = screen.getByRole('checkbox', { name: /Add Dira entries and suggest map items/ })
    expect(read).not.toBeChecked()
    expect(add).not.toBeChecked()
    expect(read).toHaveAccessibleName(/most private things here/)
    expect(screen.getByText(/only if you tick that/)).toBeInTheDocument()
    const user = userEvent.setup()
    // Adding needs no reading: an app may note a win without seeing the rest.
    await user.click(add)
    expect(read).not.toBeChecked()
    const allow = screen.getByRole('button', { name: 'Allow' })
    await waitFor(() => expect(allow).toHaveAttribute('aria-disabled', 'false'), { timeout: 2000 })
    await user.click(allow)
    await waitFor(() => expect(leaveTo).toHaveBeenCalled())
    expect(calls.find((c) => c.path === '/api/oauth/decision')?.body).toMatchObject({
      scopes: ['tracker:read', 'compass:write'],
    })
  })

  it('warn while sharing to the board and reading Dira are both ticked', async () => {
    mockApi({ ...BASE, 'GET /api/meta': DIRA, 'POST /api/oauth/request': { ...INFO, scopes } })
    renderAt('/oauth/authorize' + QUERY)
    const read = await screen.findByRole('checkbox', { name: /Read your Dira check-ins/ })
    const share = screen.getByRole('checkbox', { name: /Share roles on the public board/ })
    const warning = /trick it into posting your check-ins/
    const user = userEvent.setup()
    await user.click(share)
    expect(screen.queryByText(warning)).toBeNull()
    await user.click(read)
    expect(screen.getByRole('status')).toHaveTextContent(warning)
    expect(screen.getByRole('status')).toHaveClass('notice')
    await user.click(share)
    expect(screen.queryByText(warning)).toBeNull()
  })

  it.each([[true], [false]])('are said to be out of reach only where there is a Dira (%s)', async (dira) => {
    mockApi({ ...BASE, 'GET /api/meta': { ...META, features: { dira, connector: true } } })
    renderAt('/oauth/authorize' + QUERY)
    await screen.findByText(/It can never apply for you/)
    await waitFor(() => expect(screen.queryAllByText(/can't see your Dira check-ins/)).toHaveLength(dira ? 1 : 0))
  })

  it.each([[true], [false]])('the guide and the privacy notice match the switch (%s)', async (dira) => {
    mockApi({ ...BASE, 'GET /api/meta': { ...META, features: { dira, connector: true } } })
    const { unmount } = renderAt('/connect')
    await screen.findByRole('heading', { name: 'Claude' })
    expect(screen.getByRole('main').textContent?.includes('separate boxes')).toBe(dira)
    unmount()
    renderAt('/privacy')
    await screen.findByText(/If you connect an AI app/)
    const text = screen.getByRole('main').textContent ?? ''
    expect(text.includes('start unticked too')).toBe(dira)
    // Nobody is told about a part of the site they can't see.
    expect(text.includes('Dira')).toBe(dira)
  })
})

describe('leaveTo', () => {
  it('only follows web addresses', async () => {
    const { leaveTo: real } = await vi.importActual<typeof import('./leave')>('./leave')
    const assign = vi.fn()
    vi.stubGlobal('location', { assign })
    for (const bad of ['javascript:alert(1)', 'data:text/html,x', 'not a url', '']) real(bad)
    expect(assign).not.toHaveBeenCalled()
    real('https://app.example/cb?code=1')
    expect(assign).toHaveBeenCalledWith('https://app.example/cb?code=1')
  })
})

describe('connected apps', () => {
  const APP = {
    id: 'g1',
    client_name: 'Assistant',
    redirect_hosts: ['app.example'],
    scopes: ['tracker:read', 'board:write'],
    created_at: '2026-11-30T06:00:00Z',
    last_used_at: null,
    expires_at: '2026-12-30T06:00:00Z',
  }

  it('lists apps and what they may do, and disconnects one', async () => {
    const calls = mockApi({
      'GET /api/meta': ON,
      'GET /api/auth/me': ME,
      'GET /api/connections': [APP],
      'DELETE /api/connections/g1': () => ({ status: 204 }),
    })
    renderAt('/connected-apps')
    expect(await screen.findByRole('heading', { name: 'Assistant' })).toBeInTheDocument()
    expect(screen.getByText(/read your applications; share roles/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Disconnect Assistant/ }))
    await answer('Disconnect')
    expect(await screen.findByRole('status')).toHaveTextContent('Assistant is disconnected.')
    expect(screen.queryByRole('heading', { name: 'Assistant' })).toBeNull()
    expect(screen.getByRole('heading', { name: 'Connected apps' })).toHaveFocus()
    expect(calls.some((c) => c.method === 'DELETE')).toBe(true)
  })

  it('says the connector is off while it is', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME, 'GET /api/connections': [] })
    renderAt('/connected-apps')
    expect(await screen.findByText(/isn't switched on yet/)).toBeInTheDocument()
  })
})

describe('docs page', () => {
  it('never says the connector works while it is off', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME })
    renderAt('/connect')
    expect(await screen.findByText(/built but not switched on/)).toBeInTheDocument()
    const main = screen.getByRole('main')
    expect(main).not.toHaveTextContent('/mcp')
    expect(main).not.toHaveTextContent('custom connector')
    expect(main).not.toHaveTextContent('The connector lets your assistant')
    expect(screen.getByRole('button', { name: 'Copy context pack' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Download the rules/ })).toHaveAttribute('href', '/api/rules')
  })

  it('gives the server address, the steps, the plans and when they were checked once it is on', async () => {
    mockApi({ 'GET /api/meta': ON, 'GET /api/auth/me': ME })
    renderAt('/connect')
    expect(await screen.findByText(`${window.location.origin}/mcp`)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Claude' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'ChatGPT' })).toBeInTheDocument()
expect(screen.getByRole('heading', { name: 'Claude Code' })).toBeInTheDocument()
    expect(screen.getAllByText(/checked\s+28 December 2026/)).toHaveLength(3)
    // The one kind of registration we take: Claude's other choice would fail.
    expect(screen.getByText('Automatic registration (DCR)')).toBeInTheDocument()
    expect(screen.getByText(/start unticked/)).toBeInTheDocument()
  })

  it('tells Ask and Connect apart, once both are on', async () => {
    mockApi({ 'GET /api/meta': { ...META, features: { ...ON.features, assistant: true } }, 'GET /api/auth/me': ME })
    renderAt('/connect')
    expect(await screen.findByText(/doesn't see your tracker/)).toBeInTheDocument()
    expect(screen.getByText(/work with your tracker\. You choose/)).toBeInTheDocument()
  })

  it('copies the address and each command, or selects it where copying is refused', async () => {
    mockApi({ 'GET /api/meta': ON, 'GET /api/auth/me': ME })
    const user = userEvent.setup()
    renderAt('/connect')
    const server = `${window.location.origin}/mcp`
    await user.click(await screen.findByRole('button', { name: 'Copy the server address' }))
    expect(await screen.findByText('Copied.')).toBeInTheDocument()
    expect(await navigator.clipboard.readText()).toBe(server)
    await user.click(screen.getByRole('button', { name: 'Copy the command that adds it' }))
    expect(await navigator.clipboard.readText()).toBe(`claude mcp add --transport http kazi-hakika ${server}`)
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('refused'))
    await user.click(screen.getByRole('button', { name: 'Copy the command that signs in' }))
    expect(await screen.findByText(/It is selected/)).toBeInTheDocument()
    expect(getSelection()?.toString()).toBe('claude mcp login kazi-hakika')
  })

  it('works for visitors', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': () => ({ status: 401, body: { detail: 'Please sign in.' } }) })
    renderAt('/connect')
    expect(await screen.findByRole('heading', { name: 'Use your own AI' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Copy context pack' })).toBeNull()
  })
})

describe('landing page', () => {
  const visitor = () => ({ status: 401, body: { detail: 'Please sign in.' } })

  it('offers the context pack, and lists the connector as coming only while it is off', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': visitor })
    renderAt('/')
    expect(await screen.findByText('Can I use my own AI?')).toBeInTheDocument()
    expect(screen.getByText(/Your own AI assistant, connected/)).toBeInTheDocument()
  })

  it('drops what is switched on from what is coming next', async () => {
    mockApi({ 'GET /api/meta': { ...META, features: { dira: true, connector: true } }, 'GET /api/auth/me': visitor })
    renderAt('/')
    expect(await screen.findByText(/Connect Claude or ChatGPT, or copy/)).toBeInTheDocument()
    expect(screen.queryByText('What is coming next?')).toBeNull()
  })
})
