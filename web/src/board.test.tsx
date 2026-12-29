import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { chunkCsv } from './csv'
import { answer } from './test/answer'
import { app, ME, META, mockApi } from './test/mockApi'

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
}

const signedOut = () => ({ status: 401, body: { detail: 'Please sign in.' } })

const CHECKS = [
  { id: 'link_present', label: 'Link to the job', result: 'pass', detail: 'A link was given.' },
  { id: 'domain_age', label: 'Website age', result: 'warn', detail: 'Registered 12 days ago.' },
  { id: 'fee_language', label: 'Asks for money', result: 'pass', detail: 'No request for fees.' },
]

function role(overrides: Record<string, unknown> = {}) {
  return {
    id: 'r1',
    title: 'Data Analyst',
    company_name: 'Tausi Analytics',
    job_url: 'https://tausi.co.ke/jobs/1',
    location: 'Nairobi',
    remote: false,
    deadline: null,
    status: 'unverified',
    checks: CHECKS,
    posted_by: 'amina',
    created_at: '2026-11-27T06:00:00Z',
    checked_at: '2026-11-27T06:00:00Z',
    mine: false,
    pending_review: false,
    ...overrides,
  }
}

const page = (items: unknown[]) => ({ items, total: items.length, next_offset: null })

describe('board', () => {
  it('lists roles for visitors, with labels and the checks behind them', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': signedOut, 'GET /api/board': page([role()]) })
    renderAt('/board')
    const card = await screen.findByRole('article', { name: 'Data Analyst' })
    expect(within(card).getByText('Unverified')).toBeInTheDocument()
    expect(within(card).getByText('Shared by amina')).toBeInTheDocument()
    expect(within(card).getByText('Checks: 1 warning')).toBeInTheDocument()
    // Results are words, not just colours; warnings come before passes.
    const items = within(card).getAllByRole('listitem')
    expect(items[0]).toHaveTextContent('Warning')
    expect(items[0]).toHaveTextContent('Website age.')
    expect(within(card).getByRole('link', { name: 'Sign in to save' })).toHaveAttribute('href', '/login')
    expect(within(card).queryByRole('button', { name: 'Report' })).not.toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('1 role')
  })

  it('says what a role leaves out, without calling it a warning', async () => {
    const quiet = role({ location: null, checks: [CHECKS[0]], notes: ['Location not given', 'Apply by email'] })
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': signedOut, 'GET /api/board': page([quiet]) })
    renderAt('/board')
    const card = await screen.findByRole('article', { name: 'Data Analyst' })
    expect(within(card).getByText('Location not given · Apply by email')).toBeInTheDocument()
    expect(within(card).getByText('Checks: no warnings')).toBeInTheDocument()
    expect(within(card).getAllByRole('listitem').at(-1)).toHaveTextContent(/Note\s*Apply by email\./)
  })

  it('sends the filters and keeps them in the address', async () => {
    const calls = mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': signedOut, 'GET /api/board': page([]) })
    renderAt('/board')
    await screen.findByText('No roles on the board yet.')
    await userEvent.type(screen.getByLabelText('Search'), 'analyst')
    await userEvent.click(screen.getByText('More filters'))
    await userEvent.click(screen.getByLabelText('Remote only'))
    await userEvent.selectOptions(screen.getByLabelText('Deadline'), '7')
    await userEvent.click(screen.getByRole('button', { name: 'Show roles' }))
    await waitFor(() =>
      expect(calls.some((c) => c.path.includes('q=analyst') && c.path.includes('remote=true') && c.path.includes('due_within_days=7'))).toBe(true),
    )
    expect(await screen.findByText('No roles match your search.')).toBeInTheDocument()
  })

  it('saves a role to the tracker and reports another', async () => {
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': ME,
      'GET /api/board': page([role(), role({ id: 'r2', title: 'Clerk', mine: true })]),
      'POST /api/board/r1/save': () => ({ status: 201, body: { ...app({ id: 'a9', source: 'board' }), events: [] } }),
      'POST /api/board/r1/report': () => ({ status: 201, body: { detail: 'Thank you. Three reports take a role off.' } }),
    })
    renderAt('/board')
    const card = await screen.findByRole('article', { name: 'Data Analyst' })
    await userEvent.click(within(card).getByRole('button', { name: 'Save to my tracker' }))
    expect(await within(card).findByRole('link', { name: 'Open it' })).toHaveAttribute('href', '/applications/a9')
    expect(calls.find((c) => c.path === '/api/board/r1/save')?.headers['X-CSRF-Token']).toBe('csrf-123')

    // Your own post can't be reported.
    const mine = screen.getByRole('article', { name: 'Clerk' })
    expect(within(mine).queryByRole('button', { name: 'Report' })).not.toBeInTheDocument()

    // The focus never goes to the top of the page when what had it goes away.
    await userEvent.click(within(card).getByRole('button', { name: 'Report' }))
    expect(within(card).getByLabelText('What is it about?')).toHaveFocus()
    await userEvent.click(within(card).getByRole('button', { name: 'Cancel' }))
    expect(within(card).getByRole('button', { name: 'Report' })).toHaveFocus()
    await userEvent.click(within(card).getByRole('button', { name: 'Report' }))
    const form = within(card).getByRole('form', { name: 'Report this role or its company' })
    await userEvent.selectOptions(within(form).getByLabelText("What's wrong?"), 'fake')
    await userEvent.type(within(form).getByLabelText(/Anything a moderator/), 'No such company')
    await userEvent.click(within(form).getByRole('button', { name: 'Send report' }))
    expect(await within(card).findByText(/Three reports take a role off/)).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: 'Report' })).toHaveFocus()
    expect(calls.find((c) => c.path === '/api/board/r1/report')?.body).toEqual({ about: 'role', reason: 'fake', note: 'No such company' })

    await userEvent.click(within(card).getByRole('button', { name: 'Report' }))
    await userEvent.selectOptions(within(card).getByLabelText('What is it about?'), 'The company, Tausi Analytics')
    await userEvent.click(within(card).getByRole('button', { name: 'Send report' }))
    await waitFor(() => expect(calls.at(-1)?.body).toEqual({ about: 'company', reason: 'fee', note: null }))
  })
})

describe('sharing a role', () => {
  it('asks for a handle first when none is chosen', async () => {
    mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': { ...ME, handle: 'new-0123456789', handle_chosen: false },
    })
    renderAt('/board/new')
    expect(await screen.findByText(/choose one first in/)).toBeInTheDocument()
    expect(within(screen.getByRole('main')).getByRole('link', { name: 'Settings' })).toHaveAttribute('href', '/settings')
    expect(screen.queryByLabelText('Role title')).not.toBeInTheDocument()
  })

  it('posts the role and shows what the checks found', async () => {
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': ME,
      'POST /api/board': () => ({
        status: 201,
        body: { role: role({ pending_review: true, mine: true }), message: 'Thank you! A moderator will look at it.', lookups_paused: false },
      }),
    })
    renderAt('/board/new')
    await userEvent.type(await screen.findByLabelText('Role title'), 'Data Analyst')
    await userEvent.type(screen.getByLabelText('Company'), 'Tausi Analytics')
    await userEvent.type(screen.getByLabelText('Link to the job ad'), 'https://tausi.co.ke/jobs/1')
    await userEvent.type(screen.getByLabelText(/The ad's text/), 'Apply on our site.')
    await userEvent.click(screen.getByRole('button', { name: 'Check and share' }))
    expect(await screen.findByRole('heading', { name: 'Thank you for sharing' })).toBeInTheDocument()
    expect(screen.getByText('Waiting for review')).toBeInTheDocument()
    expect(screen.getByText(/A moderator will look at it/)).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST' && c.path === '/api/board')?.body).toMatchObject({
      title: 'Data Analyst',
      job_url: 'https://tausi.co.ke/jobs/1',
      ad_text: 'Apply on our site.',
      remote: false,
    })
  })

  it('says plainly when a post is flagged', async () => {
    mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': ME,
      'POST /api/board': () => ({
        status: 201,
        body: {
          role: role({ status: 'flagged', checks: [{ id: 'fee_language', label: 'Asks for money', result: 'flag', detail: 'Mentions a fee.' }] }),
          message: 'Not posted: the checks flagged this ad as a likely scam.',
          lookups_paused: false,
        },
      }),
    })
    renderAt('/board/new')
    await userEvent.type(await screen.findByLabelText('Role title'), 'x')
    await userEvent.type(screen.getByLabelText('Company'), 'y')
    await userEvent.type(screen.getByLabelText('Link to the job ad'), 'https://y.com/j')
    await userEvent.click(screen.getByRole('button', { name: 'Check and share' }))
    expect(await screen.findByRole('heading', { name: 'Not posted' })).toBeInTheDocument()
    expect(screen.getByText('Flagged: likely scam')).toBeInTheDocument()
    expect(screen.getByText(/Red flag/)).toBeInTheDocument()
  })

  it('shows a rejected link under the link field', async () => {
    mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': ME,
      'POST /api/board': () => ({
        status: 422,
        body: { detail: [{ loc: ['body', 'job_url'], msg: 'Value error, Add the link to the job ad, starting with https://' }] },
      }),
    })
    renderAt('/board/new')
    await userEvent.type(await screen.findByLabelText('Role title'), 'x')
    await userEvent.click(screen.getByRole('button', { name: 'Check and share' }))
    const link = screen.getByLabelText('Link to the job ad')
    await waitFor(() => expect(link).toHaveAttribute('aria-invalid', 'true'))
    expect(link).toHaveAccessibleDescription(/starting with https:\/\//)
  })

  it('lists my posts and deletes one', async () => {
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': ME,
      'GET /api/board/mine': page([role({ mine: true, status: 'flagged' })]),
      'DELETE /api/board/r1': () => ({ status: 204 }),
    })
    renderAt('/board/mine')
    const card = await screen.findByRole('article', { name: 'Data Analyst' })
    expect(within(card).getByText(/isn't on the board/)).toBeInTheDocument()
    await userEvent.click(within(card).getByRole('button', { name: 'Delete post' }))
    await answer('Delete')
    expect(await screen.findByText('Deleted "Data Analyst".')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'My posts' })).toHaveFocus()
    expect(calls.some((c) => c.method === 'DELETE' && c.path === '/api/board/r1')).toBe(true)
  })
})

describe('Is this job real?', () => {
  it('checks pasted text without an account and focuses the answer', async () => {
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': signedOut,
      'POST /api/check': {
        verdict: 'flagged',
        summary: "Be careful: this looks like a scam. Don't pay anything.",
        checks: [{ id: 'fee_language', label: 'Asks for money', result: 'flag', detail: 'Mentions a registration fee.' }],
        lookups_paused: false,
      },
    })
    renderAt('/check')
    await userEvent.type(await screen.findByLabelText("The ad's text"), 'Pay a registration fee')
    await userEvent.click(screen.getByRole('button', { name: 'Check this job' }))
    const heading = await screen.findByRole('heading', { name: 'Likely a scam' })
    await waitFor(() => expect(heading).toHaveFocus())
    expect(screen.getByText(/Mentions a registration fee/)).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/api/check')?.body).toEqual({
      url: null,
      text: 'Pay a registration fee',
      company: '',
      agency: null,
    })
  })
})

describe('moderation', () => {
  it('sends non-admins away', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME, 'GET /api/applications': page([]) })
    renderAt('/admin')
    expect(await screen.findByRole('heading', { level: 1, name: /^Good / })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Moderation' })).not.toBeInTheDocument()
  })

  it('lets an admin approve a waiting post', async () => {
    const pending = { ...role({ id: 'p1', title: 'Waiting role' }), report_count: 0, reports: [], approved: false }
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': { ...ME, is_admin: true },
      'GET /api/admin/queue': { pending: [pending], reported: [], companies: [], hidden: [], withdrawn: [], flagged: [] },
      'GET /api/admin/nea': { total: 0, synced_at: null },
      ...LAUNCH,
      'POST /api/admin/board/p1/approve': { ...pending, approved: true },
    })
    renderAt('/admin')
    expect(await screen.findByRole('link', { name: 'Moderation' })).toBeInTheDocument()
    const card = await screen.findByRole('article', { name: 'Waiting role' })
    await userEvent.click(within(card).getByRole('button', { name: 'Approve Waiting role' }))
    expect(await screen.findByText('Waiting role: approved.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Moderation' })).toHaveFocus()
    expect(calls.some((c) => c.method === 'POST' && c.path === '/api/admin/board/p1/approve')).toBe(true)
    expect(screen.getByText(/No list loaded yet/)).toBeInTheDocument()
  })
})

it('shows an admin the reported companies, their roles, and clears the reports seen', async () => {
  const live = { ...role({ id: 'l1', title: 'Live role' }), report_count: 0, reports: [], approved: true, edited: null, withdrawn: false }
  const filed = (at: string, note: string | null) => ({ reason: 'fake', note, created_at: at })
  const company = {
    company_key: 'tausianalytics',
    company_name: 'Tausi Analytics',
    reports: [filed('2026-12-29T09:00:00.000001Z', 'No office'), filed('2026-12-29T10:00:00.123456Z', null)],
    roles: [live],
  }
  const first = { ...live, id: 'l2', title: 'Reported once', report_count: 1, reports: [filed('2026-12-29T09:00:00Z', 'Odd')] }
  const calls = mockApi({
    'GET /api/meta': META,
    'GET /api/auth/me': { ...ME, is_admin: true },
    'GET /api/admin/queue': { pending: [], reported: [first], companies: [company], hidden: [], withdrawn: [], flagged: [] },
    'GET /api/admin/nea': { total: 0, synced_at: null },
    ...LAUNCH,
    'POST /api/admin/companies/done': () => ({ status: 204 }),
    'POST /api/admin/board/l1/hide': { ...live, status: 'hidden' },
  })
  renderAt('/admin')
  expect(await screen.findByRole('article', { name: 'Reported once' })).toHaveTextContent('Reported: fake: Odd')
  const card = screen.getByRole('article', { name: 'Tausi Analytics' })
  expect(card).toHaveTextContent('2 reports · 1 role on the board')
  expect(card).toHaveTextContent('Reported: fake: No office')
  await userEvent.click(within(card).getByRole('button', { name: 'Withdraw Live role' }))
  await answer('Withdraw')
  expect(await screen.findByText('Live role: withdrawn.')).toBeInTheDocument()
  expect(calls.some((c) => c.method === 'POST' && c.path === '/api/admin/board/l1/hide')).toBe(true)
  await userEvent.click(within(card).getByRole('button', { name: 'Done with the reports about Tausi Analytics' }))
  expect(await screen.findByText('Tausi Analytics: reports cleared.')).toBeInTheDocument()
  expect(calls.find((c) => c.path === '/api/admin/companies/done')?.body).toEqual({
    company_key: 'tausianalytics',
    seen_until: '2026-12-29T10:00:00.123456Z',
  })
})

// The admin page's invite and counts panels (Phase 4) load these too.
const LAUNCH = {
  'GET /api/admin/invites': { items: [], places_left: 50, max_places: 50 },
  'GET /api/admin/counts': () => ({ body: [] }),
}

describe('the NEA upload', () => {
  const admin = {
    'GET /api/meta': META,
    'GET /api/auth/me': { ...ME, is_admin: true },
    'GET /api/admin/queue': { pending: [], reported: [], companies: [], hidden: [], withdrawn: [], flagged: [] },
    'GET /api/admin/nea': { total: 3, synced_at: null },
    ...LAUNCH,
  }
  const big = 'Name\n' + 'Some Agency Limited\n'.repeat(4000)

  it('sends every part of one file under one name', async () => {
    const calls = mockApi({ ...admin, 'POST /api/admin/nea': { total: 4000, synced_at: null } })
    renderAt('/admin')
    await userEvent.upload(await screen.findByLabelText('Upload the CSV'), new File([big], 'nea.csv', { type: 'text/csv' }))
    expect(await screen.findByText('Loaded the NEA list: 4000 agencies.')).toBeInTheDocument()
    const sent = calls.filter((c) => c.method === 'POST').map((c) => c.body as Record<string, unknown>)
    expect(sent.map((b) => [b.part, b.parts])).toEqual([
      [0, 2],
      [1, 2],
    ])
    expect(new Set(sent.map((b) => b.upload)).size).toBe(1)
  })

  it('says when a part is refused, and not that it loaded', async () => {
    let n = 0
    mockApi({
      ...admin,
      'POST /api/admin/nea': () =>
        n++ ? { status: 409, body: { detail: 'The list is unchanged.' } } : { body: { total: 3, synced_at: null } },
    })
    renderAt('/admin')
    await userEvent.upload(await screen.findByLabelText('Upload the CSV'), new File([big], 'nea.csv', { type: 'text/csv' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The list is unchanged.')
    expect(screen.queryByText(/Loaded the NEA list/)).toBeNull()
  })
})

describe('chunkCsv', () => {
  it('splits on line ends and repeats the header', () => {
    const csv = 'Name,Status\r\n' + Array.from({ length: 10 }, (_, i) => `Agency ${i},Active`).join('\r\n') + '\r\n'
    const chunks = chunkCsv(csv, 60)
    expect(chunks.length).toBeGreaterThan(1)
    for (const chunk of chunks) {
      expect(chunk.startsWith('Name,Status\n')).toBe(true)
      expect(chunk.length).toBeLessThanOrEqual(60)
    }
    expect(chunks.flatMap((c) => c.split('\n').slice(1))).toHaveLength(10)
    expect(chunkCsv('Name\n')).toEqual(['Name'])
  })
})

it.each([
  ['limit', /You've run many checks this hour/],
  ['busy', /Many checks are running right now/],
])('says why the lookups were skipped: %s', async (paused_reason, says) => {
  mockApi({
    'GET /api/meta': META,
    'GET /api/auth/me': signedOut,
    'POST /api/check': { verdict: 'unverified', summary: 'x', checks: [], lookups_paused: true, paused_reason },
  })
  renderAt('/check')
  await userEvent.type(await screen.findByLabelText("The ad's text"), 'hello')
  await userEvent.click(screen.getByRole('button', { name: 'Check this job' }))
  expect(await screen.findByText(says)).toBeInTheDocument()
})

it('reaches every post of mine, also after deleting one', async () => {
  const calls = mockApi({
    'GET /api/meta': META,
    'GET /api/auth/me': ME,
    'GET /api/board/mine': (_init, url) =>
      url.searchParams.get('offset') === '0'
        ? { body: { items: [role({ mine: true }), role({ id: 'r2', title: 'Second' })], total: 3, next_offset: 2 } }
        : { body: page([role({ id: 'r3', title: 'Oldest post' })]) },
    'DELETE /api/board/r1': () => ({ status: 204 }),
  })
  renderAt('/board/mine')
  await userEvent.click((await screen.findAllByRole('button', { name: 'Delete post' }))[0])
  await answer('Delete')
  await screen.findByText(/Deleted/)
  await userEvent.click(screen.getByRole('button', { name: 'Show more posts' }))
  expect((await screen.findByRole('article', { name: 'Oldest post' })).parentElement).toHaveFocus()
  expect(calls.some((c) => c.path === '/api/board/mine?offset=1')).toBe(true)
  expect(screen.queryByRole('button', { name: 'Show more posts' })).toBeNull()
})
