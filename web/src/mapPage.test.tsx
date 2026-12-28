import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { vi } from 'vitest'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { answer } from './test/answer'
import { ME, META, mockApi } from './test/mockApi'

vi.mock('./components/MapCanvas', () => ({
  default: ({ map, changes }: { map: { nodes: { id: string }[] }; changes?: Map<string, string> }) => (
    <div data-testid="canvas">{map.nodes.map((n) => `${n.id}:${changes?.get(n.id) ?? '-'}`).join(' ')}</div>
  ),
}))

const ON = { 'GET /api/meta': { ...META, features: { dira: true, connector: true } }, 'GET /api/auth/me': ME }
const NODES = [
  { id: 'c', label: 'Platform engineer', kind: 'center' },
  { id: 'a', label: 'Go', kind: 'skill' },
]
const MAP = { nodes: NODES, edges: [{ from: 'c', to: 'a' }], version: 4 }
const OVERVIEW = {
  map: MAP,
  roles: [{ id: 'r1', role_title: 'SRE', company_name: 'Acme' }],
  suggestions: [{ id: 's1', node: { label: 'Public speaking', kind: 'skill' }, reason: 'You won a talk slot.' }],
  snapshots: [
    { id: 'n2', taken_on: '2026-11-12', nodes: 2 },
    { id: 'n1', taken_on: '2026-10-01', nodes: 1 },
  ],
  max_snapshots: 24,
  max_nodes: 120,
  max_edges: 200,
}
const SNAPSHOTS = {
  'GET /api/dira/map/snapshots/n1': { nodes: [{ id: 'old', label: 'Design', kind: 'skill' }, NODES[0]], edges: [] },
  'GET /api/dira/map/snapshots/n2': { nodes: NODES, edges: [] },
}

function open(routes: Record<string, object>) {
  const calls = mockApi({ ...ON, 'GET /api/dira/map': OVERVIEW, ...SNAPSHOTS, ...routes })
  render(
    <MemoryRouter initialEntries={['/dira/map']}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
  return { calls, user: userEvent.setup() }
}

const puts = (calls: ReturnType<typeof mockApi>) => calls.filter((c) => c.method === 'PUT').map((c) => c.body as typeof MAP & { accepted: string[] })
const saved = () => ({ body: { nodes: NODES, edges: MAP.edges, version: 5 } })
const button = (name: string | RegExp) => screen.getByRole('button', { name })

/** Opens an item, as a tap on it does (jsdom doesn't send the toggle event in time). */
async function unfold(user: ReturnType<typeof userEvent.setup>, label: string) {
  const summary = screen.getByText(label, { selector: 'summary' })
  const details = summary.closest('details') as HTMLDetailsElement
  await user.click(summary)
  await within(details).findByLabelText('Name')
  return details
}

it('drafts a first map and saves nothing until asked', async () => {
  const { calls, user } = open({
    'GET /api/dira/map': { ...OVERVIEW, map: null, suggestions: [], snapshots: [] },
    'GET /api/dira/map/seed': { nodes: NODES, edges: MAP.edges },
    'PUT /api/dira/map': saved,
  })
  await user.click(await screen.findByRole('button', { name: 'Start my map' }))
  expect(await screen.findByText('Platform engineer', { selector: 'summary' })).toBeInTheDocument()
  expect(puts(calls)).toHaveLength(0)
  await user.click(button('Save map'))
  expect(await screen.findByText('Map saved.')).toBeInTheDocument()
  expect(puts(calls)[0]).toMatchObject({ version: 0, nodes: NODES, accepted: [] })
  // Focus stays on the button, and pressing it again sends nothing.
  expect(button('Saved')).toHaveFocus()
  await user.click(button('Saved'))
  expect(puts(calls)).toHaveLength(1)
  expect(button('Saved')).toHaveAttribute('aria-disabled', 'true')
})

it('adds, renames, links and removes, by label and by kind', async () => {
  const { calls, user } = open({ 'PUT /api/dira/map': saved })
  await user.selectOptions(await screen.findByLabelText('Kind'), 'Drains')
  await user.type(screen.getByLabelText('What to add'), '  Long  meetings {enter}')
  expect(screen.getByRole('heading', { name: /What drains you/ })).toBeInTheDocument()
  // One center is enough.
  expect(within(screen.getByLabelText('Kind')).queryByRole('option', { name: 'Center' })).toBeNull()
  const go = await unfold(user, 'Go')
  const name = within(go).getByLabelText('Name')
  await user.clear(name)
  await user.type(name, 'Golang{enter}')
  await user.click(within(go).getByRole('checkbox', { name: 'Long meetings' }))
  await user.click(within(go).getByRole('checkbox', { name: 'SRE at Acme' }))
  await user.click(within(go).getByRole('checkbox', { name: 'Platform engineer' }))
  await user.click(button('Save map'))
  await waitFor(() => expect(puts(calls)).toHaveLength(1))
  const [body] = puts(calls)
  expect(body.version).toBe(4)
  const added = body.nodes[2].id
  expect(body.nodes).toEqual([
    NODES[0],
    { id: 'a', label: 'Golang', kind: 'skill', application_ids: ['r1'] },
    { id: added, label: 'Long meetings', kind: 'drainer' },
  ])
  expect(body.edges).toEqual([
    { from: 'c', to: added },
    { from: 'a', to: added },
  ])
})

it('keeps focus on the page when an item goes', async () => {
  const { user } = open({})
  await screen.findByText('Platform engineer', { selector: 'summary' })
  // Closed items hold no controls: 120 of them would be 14,000 checkboxes.
  expect(screen.queryByRole('checkbox')).toBeNull()
  await unfold(user, 'Go')
  await user.click(button('Remove Go'))
  expect(screen.queryByText('Go', { selector: 'summary' })).toBeNull()
  expect(screen.getByLabelText('What to add')).toHaveFocus()
  expect(screen.getByText('Removed Go.')).toBeInTheDocument()
})

it('keeps the edit when saving is refused', async () => {
  const { user } = open({
    'PUT /api/dira/map': () => ({ status: 409, body: { detail: 'Your map was changed in another tab.' } }),
  })
  await user.type(await screen.findByLabelText('What to add'), 'Rust{enter}')
  await user.click(button('Save map'))
  expect(await screen.findByRole('alert')).toHaveTextContent('changed in another tab')
  expect(screen.getByText('Rust', { selector: 'summary' })).toBeInTheDocument()
  expect(button('Save map')).toHaveAttribute('aria-disabled', 'false')
})

it('puts an accepted suggestion on the map only with the save', async () => {
  const { calls, user } = open({ 'PUT /api/dira/map': saved })
  // An app wrote both: isolated, so neither can rearrange our words.
  expect((await screen.findByText('You won a talk slot.')).tagName).toBe('BDI')
  expect(screen.getByText('Public speaking').tagName).toBe('BDI')
  await user.click(button('Accept: Public speaking'))
  expect(screen.queryByText('You won a talk slot.')).toBeNull()
  expect(calls.some((c) => c.method !== 'GET')).toBe(false)
  await user.click(button('Save map'))
  await waitFor(() => expect(puts(calls)).toHaveLength(1))
  expect(puts(calls)[0].accepted).toEqual(['s1'])
  expect(puts(calls)[0].nodes[2]).toMatchObject({ label: 'Public speaking', kind: 'skill' })
})

it('dismisses a suggestion without touching the map', async () => {
  const { calls, user } = open({ 'POST /api/dira/map/suggestions/s1/dismiss': () => ({ status: 204 }) })
  await user.click(await screen.findByRole('button', { name: 'Dismiss: Public speaking' }))
  await waitFor(() => expect(screen.queryByText('You won a talk slot.')).toBeNull())
  expect(puts(calls)).toHaveLength(0)
  expect(button('Saved')).toHaveAttribute('aria-disabled', 'true')
})

it('marks new, removed and unchanged items between two copies', async () => {
  const { user } = open({})
  await user.selectOptions(await screen.findByLabelText('To'), 'n2')
  expect(await screen.findByText('1 new, 1 removed.')).toBeInTheDocument()
  const row = (text: string) => screen.getAllByText((_, el) => el?.tagName === 'LI' && el.className.startsWith('diff-') && (el.textContent ?? '').includes(text))[0]
  expect(row('Design')).toHaveClass('diff-removed')
  expect(row('Design')).toHaveTextContent('Removed')
  expect(row('Go')).toHaveClass('diff-added')
  expect(row('Platform engineer')).toHaveClass('diff-same')
  await user.click(button('Show as a picture'))
  expect(await screen.findByTestId('canvas')).toHaveTextContent('c:same a:added old:removed')
})

it('deletes a copy', async () => {
  const { user } = open({ 'DELETE /api/dira/map/snapshots/n1': () => ({ status: 204 }) })
  await user.click(await screen.findByRole('button', { name: /Delete the copy from .*Oct/, hidden: true }))
  await answer('Delete')
  await waitFor(() => expect(screen.queryByRole('button', { name: /Delete the copy from .*Oct/, hidden: true })).toBeNull())
  expect(screen.getByRole('heading', { name: 'How it has changed' })).toHaveFocus()
})

it('warns before the oldest copy goes, on the map and at the check-in', async () => {
  const snapshots = Array.from({ length: 24 }, (_, i) => ({ id: `n${i}`, taken_on: '2026-10-01', nodes: 1 }))
  const { user } = open({
    'GET /api/dira/map': { ...OVERVIEW, snapshots },
    'GET /api/dira/map/snapshots/n23': SNAPSHOTS['GET /api/dira/map/snapshots/n1'],
    'GET /api/dira': { settings: { checkin_interval_weeks: null, next_checkin_on: null, weekly_target: null }, due: false, week: { target: null, applied_this_week: 0 }, checkins: [] },
    'GET /api/dira/entries': () => ({ body: [] }),
    'GET /api/dira/checkin': { last_checkin_on: null, checked_in_today: false, drops_snapshot_from: '2026-10-01', roles_since: [] },
  })
  expect(await screen.findByText(/next check-in removes the oldest one/)).toBeInTheDocument()
  await user.click(screen.getByRole('link', { name: '← Dira' }))
  await user.click(await screen.findByRole('link', { name: 'Check in' }))
  expect(await screen.findByText(/removes the oldest, from/)).toBeInTheDocument()
})

it('shows the picture of the list, and stops at 120 items', async () => {
  const nodes = [NODES[0], ...Array.from({ length: 119 }, (_, i) => ({ id: `n${i}`, label: `N${i}`, kind: 'skill' }))]
  const { user } = open({ 'GET /api/dira/map': { ...OVERVIEW, map: { ...MAP, nodes, edges: [] }, snapshots: [] } })
  expect(await screen.findByText(/holds 120 items/)).toBeInTheDocument()
  expect(button('Add')).toBeDisabled()
  expect(button('Accept: Public speaking')).toBeDisabled()
  await user.click(button('Map'))
  expect(await screen.findByTestId('canvas')).toHaveTextContent('c:- n0:-')
})

it('deletes the map, keeping the copies', async () => {
  const { user } = open({ 'DELETE /api/dira/map': () => ({ status: 204 }) })
  await user.click(await screen.findByRole('button', { name: 'Delete map' }))
  await answer('Delete')
  expect(await screen.findByRole('button', { name: 'Start my map' })).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'How it has changed' })).toBeInTheDocument()
})

it('asks before a link would lose what is not saved, and only then', async () => {
  const { user } = open({
    'GET /api/board': { items: [], total: 0, next_offset: null },
    'PUT /api/dira/map': saved,
  })
  await user.type(await screen.findByLabelText('What to add'), 'Rust{enter}')
  await user.click(screen.getByRole('link', { name: 'Board' }))
  await answer('Stay')
  expect(screen.getByText('Rust', { selector: 'summary' })).toBeInTheDocument()
  await user.click(screen.getByRole('link', { name: 'Board' }))
  await answer('Leave')
  expect(await screen.findByRole('heading', { name: 'Board' })).toBeInTheDocument()
  await user.click(screen.getByRole('link', { name: 'Check a job' }))
  expect(await screen.findByRole('heading', { name: 'Is this job real?' })).toBeInTheDocument()
  expect(screen.queryByRole('alertdialog')).toBeNull()
})

it('clears a failed comparison when another copy is chosen', async () => {
  const { user } = open({ 'GET /api/dira/map/snapshots/n1': () => ({ status: 500, body: { detail: 'Try again.' } }) })
  expect(await screen.findByText('Try again.')).toBeInTheDocument()
  await user.selectOptions(screen.getByLabelText('From'), 'n2')
  expect(await screen.findByText('0 new, 0 removed.')).toBeInTheDocument()
  expect(screen.queryByText('Try again.')).toBeNull()
})

it('keeps what is changed while a save is on its way', async () => {
  const { calls, user } = open({ 'PUT /api/dira/map': saved })
  const real = globalThis.fetch
  let answer = () => {}
  const gate = new Promise<void>((r) => (answer = r))
  vi.stubGlobal('fetch', async (path: string, init?: RequestInit) => {
    if (init?.method === 'PUT') await gate
    return real(path, init)
  })
  await user.type(await screen.findByLabelText('What to add'), 'Rust{enter}')
  await user.click(button('Save map'))
  await user.type(screen.getByLabelText('What to add'), 'Meanwhile{enter}')
  answer()
  expect(await screen.findByText('Map saved, but not what you changed since.')).toBeInTheDocument()
  expect(screen.getByText('Meanwhile', { selector: 'summary' })).toBeInTheDocument()
  await user.click(button('Save map'))
  await waitFor(() => expect(puts(calls)).toHaveLength(2))
  expect(puts(calls)[1].version).toBe(5)
  expect(puts(calls)[1].nodes.map((n) => n.label)).toContain('Meanwhile')
})

it("says when a new item is left unlinked because the map's links are used up", async () => {
  const { calls, user } = open({
    'GET /api/dira/map': { ...OVERVIEW, suggestions: [], max_edges: 1 },
    'PUT /api/dira/map': saved,
  })
  await user.type(await screen.findByLabelText('What to add'), 'Rust')
  await user.click(button('Add'))
  expect(
    await screen.findByText("Added Rust. It isn't linked to the center: the map already has 1 links. Remove one to link it."),
  ).toBeInTheDocument()
  await user.click(button('Save map'))
  await screen.findByText('Map saved.')
  expect(puts(calls)[0].edges).toEqual(MAP.edges)
})

it('says nothing more when the new item is linked', async () => {
  const { user } = open({ 'GET /api/dira/map': { ...OVERVIEW, suggestions: [] } })
  await user.type(await screen.findByLabelText('What to add'), 'Rust')
  await user.click(button('Add'))
  expect(await screen.findByText('Added Rust.')).toBeInTheDocument()
})

it('asks before the tab closes only while something is not saved', async () => {
  const { user } = open({ 'PUT /api/dira/map': saved })
  const closing = () => {
    const event = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(event)
    return event.defaultPrevented
  }
  await screen.findByText('Go', { selector: 'summary' })
  expect(closing()).toBe(false)
  const details = await unfold(user, 'Go')
  await user.click(within(details).getByRole('button', { name: /Remove/ }))
  expect(closing()).toBe(true)
  await user.click(button('Save map'))
  await screen.findByText('Map saved.')
  expect(closing()).toBe(false)
})
