import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { app, ME, META, mockApi } from './test/mockApi'

const UNSURE = "We couldn't check whether you're signed in"

/** /api/auth/me answers these in turn, then keeps giving the last. */
function account(...answers: { status?: number; body?: unknown }[]) {
  let asked = 0
  return () => answers[Math.min(asked++, answers.length - 1)]
}
const DOWN = { status: 502 }
const NOBODY = { status: 401, body: { detail: 'Please sign in.' } }

function Where() {
  return <output data-testid="where">{useLocation().pathname}</output>
}

function show(path: string, routes: Parameters<typeof mockApi>[0]) {
  const calls = mockApi({
    'GET /api/meta': META,
    'GET /api/applications': { items: [], total: 0, next_offset: null },
    'GET /api/applications/a1': { ...app({ role_title: 'SRE' }), events: [] },
    'GET /api/board': { items: [], total: 0, next_offset: null },
    ...routes,
  })
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
        <Where />
      </AuthProvider>
    </MemoryRouter>,
  )
  return calls
}

const tryAgain = () => userEvent.click(screen.getByRole('button', { name: 'Try again' }))

it('opens the page asked for once the server answers, not the sign-in form', async () => {
  show('/applications/a1', { 'GET /api/auth/me': account(DOWN, DOWN, { body: ME }) })
  expect(await screen.findByRole('heading', { name: UNSURE })).toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: 'Sign in' })).toBeNull()
  await tryAgain()
  expect(await screen.findByRole('alert')).toHaveTextContent('Still no answer')
  await tryAgain()
  expect(await screen.findByDisplayValue('SRE')).toBeInTheDocument()
  expect(screen.getByRole('main')).toHaveFocus()
})

it('asks for a sign-in when the server says nobody is signed in', async () => {
  show('/applications/a1', { 'GET /api/auth/me': account(DOWN, NOBODY) })
  await screen.findByRole('heading', { name: UNSURE })
  await tryAgain()
  expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
})

it.each(['/', '/login', '/signup'])('says so on %s too', async (path) => {
  show(path, { 'GET /api/auth/me': account(DOWN, { body: ME }) })
  await screen.findByRole('heading', { name: UNSURE })
  await tryAgain()
  expect(await screen.findByRole('heading', { name: 'My applications' })).toBeInTheDocument()
})

it('a sign-in that worked never looks like one that failed', async () => {
  show('/login', {
    'GET /api/auth/me': account(NOBODY, DOWN, { body: ME }),
    'POST /api/auth/login': { detail: 'Signed in.' },
  })
  await userEvent.type(await screen.findByLabelText('Email'), ME.email)
  await userEvent.type(screen.getByLabelText('Password'), 'a long password')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(/^\/$/))
  await screen.findByRole('heading', { name: UNSURE })
  await tryAgain()
  expect(await screen.findByRole('heading', { name: 'My applications' })).toBeInTheDocument()
})

it('leaves public pages alone', async () => {
  const calls = show('/board', { 'GET /api/auth/me': account(DOWN) })
  expect(await screen.findByRole('heading', { name: 'Board' })).toBeInTheDocument()
  await waitFor(() => expect(calls.some((c) => c.path === '/api/auth/me')).toBe(true))
  expect(screen.queryByRole('heading', { name: UNSURE })).toBeNull()
})
