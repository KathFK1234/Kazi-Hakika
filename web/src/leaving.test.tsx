import { act, render, screen, waitFor } from '@testing-library/react'
import type { AiConnect } from '@tensorpass/aiconnect'
import { MemoryRouter } from 'react-router'
import { AppRoutes } from './App'
import { held, letGo } from './ask/liveAi'
import { AuthProvider } from './auth'
import { app, ME, META, mockApi } from './test/mockApi'

const BRIAN = { ...ME, id: 'u2', handle: 'brian', csrf_token: 'csrf-brian' }
const other = new BroadcastChannel('kazi-session')
afterAll(() => other.close())
afterEach(() => {
  sessionStorage.clear()
  localStorage.clear()
})

function open(on: boolean, at = '/applications') {
  let me: typeof ME | null = ME
  mockApi({
    'GET /api/meta': { ...META, features: { ...META.features, assistant: true, assistant_tracker: on } },
    'GET /api/auth/me': () => (me ? { body: me } : { status: 401, body: { detail: 'Please sign in.' } }),
    'GET /api/applications': () => ({
      body: { items: me === ME ? [app({ role_title: "Asha's role" })] : [], total: 1, next_offset: null },
    }),
  })
  render(
    <MemoryRouter initialEntries={[at]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
  return (next: typeof ME | null) => (me = next)
}

// First, as in a tab just opened: after a sign-out the page sweeps for 2 s more.
it('drops what someone else said in a tab the browser opened again, and nothing else', async () => {
  const said = (visitor?: string) => JSON.stringify({ turns: [], visitor })
  sessionStorage.setItem('aiconnect:chat:inline:theirs', said('u2'))
  sessionStorage.setItem('aiconnect:chat:inline:mine', said(ME.id))
  sessionStorage.setItem('aiconnect:chat:inline:before', said())
  open(true)
  await screen.findByText("Asha's role")
  await waitFor(() => expect(sessionStorage.getItem('aiconnect:chat:inline:theirs')).toBeNull())
  expect(Object.keys(sessionStorage).sort()).toEqual(['aiconnect:chat:inline:before', 'aiconnect:chat:inline:mine'])
})

it('shows nothing of the person before when another tab signs out', async () => {
  const now = open(false)
  await screen.findByText("Asha's role")
  now(null)
  act(() => other.postMessage('ended'))
  await screen.findByRole('heading', { name: /sign in/i })
  expect(screen.queryByText("Asha's role")).not.toBeInTheDocument()
})

it("shows the new person's own pages when another tab signs someone else in", async () => {
  const now = open(false)
  await screen.findByText("Asha's role")
  now(BRIAN)
  act(() => other.postMessage('changed'))
  await screen.findByText(/No roles yet/)
  expect(screen.queryByText("Asha's role")).not.toBeInTheDocument()
})

it.each([[true, 1, 0], [false, 0, 1]])(
  'signing out ends the AI account and the chats only while a chat reads the tracker (%s)',
  async (on, ended, kept) => {
    const disconnect = vi.fn(async () => {})
    const client = held({ disconnect } as unknown as AiConnect)
    const now = open(on)
    await screen.findByText("Asha's role")
    sessionStorage.setItem('aiconnect:chat:inline:abc', 'what Asha said')
    sessionStorage.setItem('something-else', 'stays')
    now(null)
    act(() => other.postMessage('ended'))
    await screen.findByRole('heading', { name: /sign in/i })
    await waitFor(() => expect(disconnect).toHaveBeenCalledTimes(ended))
    expect(Object.keys(sessionStorage).filter((k) => k.startsWith('aiconnect:'))).toHaveLength(kept)
    expect(sessionStorage.getItem('something-else')).toBe('stays')
    letGo(client)
  },
)

it('drops a question that was typed but not yet sent', async () => {
  const now = open(true)
  await screen.findByText("Asha's role")
  // As AI Connect keeps them for someone who is off installing the wallet, or in the TensorPass app.
  sessionStorage.setItem('aiconnect-draft', 'my salary')
  sessionStorage.setItem('tensorpass.localConnection.draft', '{"text":"my salary","at":1}')
  localStorage.setItem('tensorpass.localConnection.handed', '{"a":{"draft":"my salary"}}')
  // Not hers: it lets the app know this site again, whoever uses it.
  localStorage.setItem('tensorpass.localConnection.binding', 'stays')
  now(null)
  act(() => other.postMessage('ended'))
  await waitFor(() => expect(Object.keys(sessionStorage)).toEqual([]))
  expect(Object.keys(localStorage)).toEqual(['tensorpass.localConnection.binding'])
})

it('leaves alone what someone says who signs out and straight in again', async () => {
  const now = open(true)
  await screen.findByText("Asha's role")
  now(null)
  act(() => other.postMessage('ended'))
  await screen.findByRole('heading', { name: /sign in/i })
  now(ME)
  act(() => other.postMessage('changed'))
  await waitFor(() => expect(screen.queryByRole('heading', { name: /sign in/i })).not.toBeInTheDocument())
  sessionStorage.setItem('aiconnect:chat:inline:new', JSON.stringify({ visitor: ME.id }))
  await new Promise((done) => setTimeout(done, 2200))
  expect(Object.keys(sessionStorage)).toEqual(['aiconnect:chat:inline:new'])
})

it('brings nobody back with an answer that was on its way when they left', async () => {
  const now = open(true)
  await screen.findByText("Asha's role")
  const real = vi.mocked(fetch).getMockImplementation()!
  let arrive: (() => void) | undefined
  vi.mocked(fetch).mockImplementation(async (...asked) => {
    const answer = await real(...asked)
    if (String(asked[0]).includes('/auth/me')) await new Promise<void>((done) => (arrive = done))
    return answer
  })
  act(() => other.postMessage('changed'))
  await waitFor(() => expect(arrive).toBeDefined())
  now(null)
  act(() => other.postMessage('ended'))
  await screen.findByRole('heading', { name: /sign in/i })
  await act(async () => arrive?.())
  expect(screen.queryByText("Asha's role")).not.toBeInTheDocument()
  expect(screen.getByRole('heading', { name: /sign in/i })).toBeInTheDocument()
})
