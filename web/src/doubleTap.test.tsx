import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { app, ME, META, mockApi } from './test/mockApi'

const ENTRY = { id: 'e1', kind: 'win', text: 'Shipped it', happened_on: '2026-12-01', application_id: null, done_at: null }

it.each([
  ['/dira', 'What happened, or what you want next'],
  ['/applications/a1', 'Note it down'],
])('a double tap adds one entry (%s)', async (path, field) => {
  // Kept as the server would: the page may load the list again after adding.
  const saved: object[] = []
  const calls = mockApi({
    'GET /api/meta': { ...META, features: { dira: true, connector: false } },
    'GET /api/auth/me': ME,
    'GET /api/dira': {
      settings: { checkin_interval_weeks: null, next_checkin_on: null, weekly_target: null },
      due: false,
      week: { target: null, applied_this_week: 0 },
      checkins: [],
    },
    'GET /api/applications/a1': { ...app({ id: 'a1' }), events: [] },
    'GET /api/dira/entries': () => ({ body: [...saved] }),
    'POST /api/dira/entries': () => {
      const entry = { ...ENTRY, id: `e${saved.length + 1}` }
      saved.unshift(entry)
      return { status: 201, body: entry }
    },
  })
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
  const box = await screen.findByLabelText(field)
  fireEvent.change(box, { target: { value: 'Shipped it' } })
  const add = screen.getByRole('button', { name: 'Add' })
  fireEvent.click(add)
  fireEvent.click(add)
  expect(await screen.findByText(/Shipped it/, { selector: 'li' })).toBeInTheDocument()
  expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  // And the next one can be added.
  fireEvent.change(box, { target: { value: 'Again' } })
  fireEvent.click(add)
  await waitFor(() => expect(calls.filter((c) => c.method === 'POST')).toHaveLength(2))
})
