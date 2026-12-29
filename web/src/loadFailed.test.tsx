import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { app, ME, META, mockApi } from './test/mockApi'

const page = (items: unknown[]) => ({ items, total: items.length, next_offset: null })
const detail = { ...app({ id: 'a1', role_title: 'SRE' }), events: [], stage_events: [] }
const role = {
  id: 'r1', title: 'Analyst', company_name: 'Tausi', job_url: 'https://t.example', location: null, remote: false,
  deadline: null, status: 'verified', checks: [], posted_by: 'x', created_at: '2026-12-01T00:00:00Z',
  checked_at: '2026-12-01T00:00:00Z', mine: true, pending_review: false,
}

function open(path: string, answers: Parameters<typeof mockApi>[0]) {
  mockApi({
    'GET /api/meta': { ...META, features: { ...META.features, connector: true } },
    'GET /api/auth/me': { ...ME, is_admin: true },
    'GET /api/admin/nea': { total: 0, synced_at: null },
    'GET /api/admin/invites': { items: [], places_left: 0, max_places: 0 },
    'GET /api/admin/counts': [],
    ...answers,
  })
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
}

it.each([
  ['/applications', '/api/applications', page([app({ role_title: 'SRE' })]), 'SRE'],
  ['/applications/a1', '/api/applications/a1', detail, 'SRE'],
  ['/board/mine', '/api/board/mine', page([role]), 'Analyst'],
  ['/connected-apps', '/api/connections', [], 'No apps are connected.'],
  ['/admin', '/api/admin/queue', { pending: [], reported: [], companies: [], hidden: [], withdrawn: [], flagged: [] }, 'Waiting for review'],
])('%s can be asked for again when it did not load', async (path, from, body, then) => {
  let up = false
  open(path, { [`GET ${from}`]: () => (up ? { body } : { status: 502 }) })
  const again = await screen.findByRole('button', { name: 'Try again' })
  // Still down: the button is where it was, with the focus.
  await userEvent.click(again)
  expect(again).toHaveFocus()
  up = true
  await userEvent.click(again)
  expect((await screen.findAllByText(then, { exact: false })).length).toBeGreaterThan(0)
  expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.getByRole('main')).toHaveFocus()
})

it('does not offer to try again for a role that is gone', async () => {
  open('/applications/a1', { 'GET /api/applications/a1': () => ({ status: 404, body: { detail: 'Application not found.' } }) })
  expect(await screen.findByText('Application not found.')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
})
