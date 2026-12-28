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
