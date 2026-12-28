import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { app, ME, META, mockApi } from './test/mockApi'

const BASE = { 'GET /api/meta': { ...META, features: { dira: true, connector: false } }, 'GET /api/auth/me': ME }

/** Fails the first time it is asked, then answers. */
function secondTime(body: unknown) {
  let tries = 0
  return () => (tries++ ? { body } : { status: 500, body: { detail: 'Try again.' } })
}

function show(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
}

async function failsThenClears(act: () => Promise<void>) {
  await act()
  expect(await screen.findByText('Try again.')).toBeInTheDocument()
  await act()
  await waitFor(() => expect(screen.queryByText('Try again.')).toBeNull())
}

const role = {
  id: 'r1', title: 'Analyst', company_name: 'Tausi', job_url: 'https://t.example', location: null, remote: false,
  deadline: null, status: 'verified', checks: [], posted_by: 'x', created_at: '2026-12-01T00:00:00Z',
  checked_at: '2026-12-01T00:00:00Z', mine: true, pending_review: false,
}

it('moving a card', async () => {
  const a = app({ id: 'a1', role_title: 'SRE', stage: 'saved' })
  mockApi({
    ...BASE,
    'GET /api/applications': { items: [a], total: 1, next_offset: null },
    'PATCH /api/applications/a1': secondTime({ ...a, stage: 'applied' }),
  })
  show('/applications')
  await failsThenClears(async () => userEvent.selectOptions(await screen.findByLabelText('Move SRE to'), 'applied'))
})

it.each([['/board', 'Show more roles'], ['/board/mine', 'Show more posts']])('more on %s', async (path, button) => {
  const more = secondTime({ items: [{ ...role, id: 'r2' }], total: 2, next_offset: null })
  const list = (_: unknown, url: URL) =>
    (url.searchParams.get('offset') ?? '0') === '0' ? { body: { items: [role], total: 2, next_offset: 1 } } : more()
  mockApi({ ...BASE, 'GET /api/board': list, 'GET /api/board/mine': list })
  show(path)
  await failsThenClears(async () => userEvent.click(await screen.findByRole('button', { name: button })))
})

it('adding an entry about a role', async () => {
  mockApi({
    ...BASE,
    'GET /api/applications/a1': { ...app({ id: 'a1' }), events: [] },
    'GET /api/dira/entries': () => ({ body: [] }),
    'POST /api/dira/entries': secondTime({ id: 'e', kind: 'win', text: 'x', happened_on: '2026-12-01', application_id: 'a1', done_at: null }),
  })
  show('/applications/a1')
  await userEvent.type(await screen.findByLabelText('Note it down'), 'Learnt')
  await failsThenClears(async () => userEvent.click(screen.getByRole('button', { name: 'Add' })))
})

it('a role shows its earlier entries too when they failed to load before one was added', async () => {
  const entry = (id: string, text: string) => ({ id, kind: 'win', text, happened_on: '2026-12-01', application_id: 'a1', done_at: null })
  mockApi({
    ...BASE,
    'GET /api/applications/a1': { ...app({ id: 'a1' }), events: [] },
    'GET /api/dira/entries': secondTime([entry('new', 'Learnt'), entry('old', 'Older win')]),
    'POST /api/dira/entries': entry('new', 'Learnt'),
  })
  show('/applications/a1')
  await screen.findByText('Try again.')
  await userEvent.type(await screen.findByLabelText('Note it down'), 'Learnt')
  await userEvent.click(screen.getByRole('button', { name: 'Add' }))
  expect(await screen.findByText(/Older win/)).toBeInTheDocument()
  expect(screen.getByText(/Learnt/)).toBeInTheDocument()
})
