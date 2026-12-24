import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { vi } from 'vitest'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { app, ME, META, mockApi } from './test/mockApi'

// A slow, older reply never replaces a newer one, wherever a page loads
// something again after a change.

type Answer = { status?: number; body?: unknown }

/** Holds back the answer to request number `slow` (1 is the first) until
 * `late` is called; the others are answered at once with `now()`. */
function heldBack(slow: number, now: () => unknown) {
  let asked = 0
  let release: (a: Answer) => void = () => {}
  return {
    route: () => (++asked === slow ? new Promise<Answer>((resolve) => (release = resolve)) : { body: now() }),
    asked: () => asked,
    late: (body: unknown) => act(async () => release({ body })),
  }
}

const DIRA = {
  settings: { checkin_interval_weeks: null, next_checkin_on: null, weekly_target: null },
  due: false,
  week: { target: null, applied_this_week: 0 },
  checkins: [] as object[],
}
const entry = (id: string, text: string) => ({ id, kind: 'win', text, happened_on: '2026-12-01', application_id: null, done_at: null })
const checkin = (id: string, ideal_role: string) => ({
  id, on_date: '2026-11-01', ideal_role, excited: null, energised: null, drained: null, changed: null,
})

function open(path: string, routes: Record<string, object>) {
  mockApi({ 'GET /api/meta': { ...META, features: { dira: true, connector: false } }, 'GET /api/auth/me': ME, ...routes })
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
}

it.each([
  ['/dira', 'What happened, or what you want next'],
  ['/applications/a1', 'Note it down'],
])('an entry added before the list arrives stays (%s)', async (path, field) => {
  const list = heldBack(1, () => [entry('e1', 'Shipped it')])
  open(path, {
    'GET /api/dira': DIRA,
    'GET /api/applications/a1': { ...app({ id: 'a1' }), events: [] },
    'GET /api/dira/entries': list.route,
    'POST /api/dira/entries': () => ({ status: 201, body: entry('e1', 'Shipped it') }),
  })
  fireEvent.change(await screen.findByLabelText(field), { target: { value: 'Shipped it' } })
  fireEvent.click(screen.getByRole('button', { name: 'Add' }))
  await screen.findByText(/Shipped it/, { selector: 'li' })
  await list.late([])
  expect(screen.getByText(/Shipped it/, { selector: 'li' })).toBeInTheDocument()
})

it('two taps on "Show older entries" show them once', async () => {
  const page = Array.from({ length: 100 }, (_, i) => entry(`n${i}`, `New ${i}`))
  open('/dira', {
    'GET /api/dira': DIRA,
    'GET /api/dira/entries': (_: unknown, url: URL) => ({ body: url.searchParams.has('offset') ? [entry('old', 'Long ago')] : page }),
  })
  const older = await screen.findByRole('button', { name: 'Show older entries' })
  fireEvent.click(older)
  fireEvent.click(older)
  await screen.findByText(/Long ago/, { selector: 'li' })
  await act(async () => {})
  expect(screen.getAllByText(/Long ago/, { selector: 'li' })).toHaveLength(1)
})

it('a deleted check-in does not come back', async () => {
  let left = [checkin('c1', 'SRE'), checkin('c2', 'Data engineer')]
  // The second load follows the first delete; the third, the second delete.
  const overview = heldBack(2, () => ({ ...DIRA, checkins: left }))
  const drop = (id: string) => () => {
    left = left.filter((c) => c.id !== id)
    return { status: 204 }
  }
  open('/dira', {
    'GET /api/dira': overview.route,
    'GET /api/dira/entries': () => ({ body: [] }),
    'DELETE /api/dira/checkins/c1': drop('c1'),
    'DELETE /api/dira/checkins/c2': drop('c2'),
  })
  vi.stubGlobal('confirm', () => true)
  const [first, second] = await screen.findAllByRole('button', { name: 'Delete this check-in', hidden: true })
  fireEvent.click(first)
  await waitFor(() => expect(overview.asked()).toBe(2))
  fireEvent.click(second)
  await screen.findByText(/No check-ins yet/)
  await overview.late({ ...DIRA, checkins: [checkin('c2', 'Data engineer')] })
  expect(screen.getByText(/No check-ins yet/)).toBeInTheDocument()
})

describe('the admin page', () => {
  const admin = {
    'GET /api/auth/me': { ...ME, is_admin: true },
    'GET /api/admin/queue': { pending: [], hidden: [], flagged: [] },
    'GET /api/admin/nea': { total: 0, synced_at: null },
    'GET /api/admin/invites': { items: [], places_left: 50, max_places: 50 },
    'GET /api/admin/counts': () => ({ body: [] }),
  }

  it('keeps the places left after making a code', async () => {
    const invites = heldBack(1, () => ({ items: [], places_left: 49, max_places: 50 }))
    open('/admin', { ...admin, 'GET /api/admin/invites': invites.route, 'POST /api/admin/invites': { code: 'ABCDE-FGHJK' } })
    await userEvent.click(await screen.findByRole('button', { name: 'Make a code' }))
    await screen.findByText(/49 of 50 places/)
    await invites.late({ items: [], places_left: 50, max_places: 50 })
    expect(screen.getByText(/49 of 50 places/)).toBeInTheDocument()
  })

  it('keeps the size of an uploaded NEA list', async () => {
    const nea = heldBack(1, () => ({ total: 4000, synced_at: null }))
    open('/admin', { ...admin, 'GET /api/admin/nea': nea.route, 'POST /api/admin/nea': { total: 4000, synced_at: null } })
    await userEvent.upload(await screen.findByLabelText('Upload the CSV'), new File(['name\nAcme\n'], 'nea.csv', { type: 'text/csv' }))
    await screen.findByText(/Loaded the NEA list: 4000/)
    const shown = () => document.querySelector('main')?.textContent
    const before = shown()
    await nea.late({ total: 0, synced_at: null })
    expect(shown()).toBe(before)
  })

  it('keeps an approved post out of the queue', async () => {
    const post = (id: string) => ({
      id, title: `Role ${id}`, company_name: 'Acme', job_url: null, status: 'unverified', pending_review: true, checks: [], reports: [],
      created_at: '2026-12-01T00:00:00Z',
    })
    let left = [post('p1'), post('p2')]
    const queue = heldBack(2, () => ({ pending: left, hidden: [], flagged: [] }))
    const approve = (id: string) => () => {
      left = left.filter((p) => p.id !== id)
      return { body: post(id) }
    }
    open('/admin', {
      ...admin,
      'GET /api/admin/queue': queue.route,
      'POST /api/admin/board/p1/approve': approve('p1'),
      'POST /api/admin/board/p2/approve': approve('p2'),
    })
    const [first, second] = await screen.findAllByRole('button', { name: /^Approve/ })
    fireEvent.click(first)
    await waitFor(() => expect(queue.asked()).toBe(2))
    fireEvent.click(second)
    await waitFor(() => expect(screen.queryByRole('button', { name: /^Approve/ })).toBeNull())
    await queue.late({ pending: [post('p2')], hidden: [], flagged: [] })
    expect(screen.queryByRole('button', { name: /^Approve/ })).toBeNull()
  })
})

it('the check-in settings wait for the saved ones', async () => {
  const dira = heldBack(1, () => DIRA)
  open('/settings', { 'GET /api/dira': dira.route })
  const often = await screen.findByLabelText('Check-ins')
  expect(often).toBeDisabled()
  await dira.late({ ...DIRA, settings: { checkin_interval_weeks: 6, next_checkin_on: '2027-01-10', weekly_target: null } })
  expect(often).toBeEnabled()
  expect(often).toHaveValue('6')
})
