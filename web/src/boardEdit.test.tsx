import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { ME, META, mockApi } from './test/mockApi'

const FIELDS = {
  title: 'Data Analyst',
  company_name: 'Tausi Analytics',
  job_url: 'https://tausi.co.ke/jobs/1',
  location: 'Nairobi',
  remote: false,
  deadline: null,
}
const ROLE = {
  ...FIELDS,
  id: 'r1',
  status: 'verified',
  checks: [{ id: 'link_present', label: 'Link to the job', result: 'pass', detail: 'A link was given.' }],
  posted_by: 'amina',
  created_at: '2026-11-27T06:00:00Z',
  checked_at: '2026-11-27T06:00:00Z',
  mine: false,
  pending_review: false,
  withdrawn: false,
}
const admin = { 'GET /api/meta': META, 'GET /api/auth/me': { ...ME, is_admin: true } }

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
}

describe('editing a role on the board', () => {
  it('is on the page about your data, in the approved words', async () => {
    mockApi(admin)
    renderAt('/privacy')
    const line = await screen.findByText(/^If you are a moderator/)
    expect(line).toHaveTextContent(
      /^If you are a moderator and edit or confirm a role on the board: that it was you, and when, seen only by moderators\. The reason you give for confirming a role is public, without your name\.$/,
    )
  })

  it('is offered to a moderator only', async () => {
    const board = { 'GET /api/board': { items: [ROLE], total: 1, next_offset: null } }
    mockApi({ ...admin, ...board })
    renderAt('/board')
    expect(await screen.findByRole('link', { name: 'Edit Data Analyst' })).toHaveAttribute('href', '/board/r1/edit')
    document.body.replaceChildren()
    mockApi({ ...admin, ...board, 'GET /api/auth/me': ME })
    renderAt('/board')
    await screen.findByRole('article', { name: 'Data Analyst' })
    expect(screen.queryByRole('link', { name: /^Edit/ })).not.toBeInTheDocument()
  })

  it('sends what was changed with what was seen, and shows what the checks say now', async () => {
    const calls = mockApi({
      ...admin,
      'GET /api/board/r1': ROLE,
      'PATCH /api/admin/board/r1': {
        role: { ...ROLE, title: 'Senior Analyst', status: 'unverified', report_count: 0, reports: [], approved: true, edited: null },
        message: 'Saved. Its label is now Unverified.',
      },
    })
    renderAt('/board/r1/edit')
    const title = await screen.findByLabelText('Role title')
    expect(title).toHaveValue('Data Analyst')
    await userEvent.clear(title)
    await userEvent.type(title, 'Senior Analyst')
    await userEvent.click(screen.getByLabelText('Remote role'))
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('Saved. Its label is now Unverified.')).toBeInTheDocument()
    expect(within(screen.getByRole('main')).getByText('Unverified')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({
      ...FIELDS,
      title: 'Senior Analyst',
      remote: true,
      ad_text: '',
      agency_name: null,
      before: FIELDS,
    })
  })

  it('keeps what was typed when someone was first, and can start again from the newest', async () => {
    let shown = ROLE
    mockApi({
      ...admin,
      'GET /api/board/r1': () => ({ body: shown }),
      'PATCH /api/admin/board/r1': () => ({ status: 409, body: { detail: 'Someone changed this role after you opened it.' } }),
    })
    renderAt('/board/r1/edit')
    const company = await screen.findByLabelText('Company')
    await userEvent.type(company, ' Ltd')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Someone changed this role')
    expect(company).toHaveValue('Tausi Analytics Ltd')
    shown = { ...ROLE, company_name: 'Tausi Group' }
    await userEvent.click(screen.getByRole('button', { name: /Start again/ }))
    await waitFor(() => expect(screen.getByLabelText('Company')).toHaveValue('Tausi Group'))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent("The fields show what's on the board now.")
    expect(screen.getByRole('heading', { name: 'Edit a role' })).toHaveFocus()
  })

  it('says so when starting again fails, and keeps what was typed', async () => {
    let up = true
    mockApi({ ...admin, 'GET /api/board/r1': () => (up ? { body: ROLE } : { status: 503, body: { detail: 'Please try again.' } }) })
    renderAt('/board/r1/edit')
    await userEvent.type(await screen.findByLabelText('Company'), ' Ltd')
    up = false
    await userEvent.click(screen.getByRole('button', { name: /Start again/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Please try again.')
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Company')).toHaveValue('Tausi Analytics Ltd')
    up = true
    await userEvent.click(screen.getByRole('button', { name: /Start again/ }))
    expect(await screen.findByRole('status')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it("sends the ad's text for the checks", async () => {
    const calls = mockApi({ ...admin, 'GET /api/board/r1': ROLE, 'PATCH /api/admin/board/r1': () => ({ status: 409, body: { detail: 'x' } }) })
    renderAt('/board/r1/edit')
    await userEvent.type(await screen.findByLabelText("The ad's text (optional)"), 'Apply on our site.')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'PATCH')?.body).toMatchObject({ ad_text: 'Apply on our site.', before: FIELDS }))
  })

  it.each(['/board/r1/edit', '/board/new'])('does not send a date that is only half typed (%s)', async (path) => {
    const calls = mockApi({ ...admin, 'GET /api/board/r1': ROLE })
    renderAt(path)
    const date = await screen.findByLabelText('Deadline (optional)')
    // jsdom has no half-typed dates: the browser test site was used for the real thing.
    Object.defineProperty(date, 'validity', { value: { badInput: true } })
    await userEvent.click(screen.getByRole('button', { name: /^(Save changes|Check and share)$/ }))
    expect(await screen.findByText('Finish the date or clear it.')).toBeInTheDocument()
    expect(date).toHaveFocus()
    expect(calls.some((c) => c.method !== 'GET')).toBe(false)
  })

  it('sends everyone else away', async () => {
    const calls = mockApi({ ...admin, 'GET /api/auth/me': ME })
    renderAt('/board/r1/edit')
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Edit a role' })).not.toBeInTheDocument())
    expect(calls.some((c) => c.path.startsWith('/api/board/r1'))).toBe(false)
  })
})

/** A browser's own dialog, as far as jsdom needs it. */
function answerWith(name: string) {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true
    queueMicrotask(() => within(this).getByRole('button', { name, hidden: true }).click())
  }
}

describe('withdrawing a role', () => {
  const other = { ...ROLE, id: 'r2', title: 'Clerk' }
  const board = { 'GET /api/board': { items: [ROLE, other], total: 2, next_offset: null } }

  it('asks first, then takes it off the page and keeps the place', async () => {
    const calls = mockApi({ ...admin, ...board, 'POST /api/admin/board/r1/hide': { ...ROLE, status: 'hidden' } })
    renderAt('/board')
    const button = await screen.findByRole('button', { name: 'Withdraw Data Analyst' })
    answerWith('Cancel')
    await userEvent.click(button)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    answerWith('Withdraw')
    await userEvent.click(button)
    await waitFor(() => expect(screen.queryByRole('article', { name: 'Data Analyst' })).not.toBeInTheDocument())
    expect(screen.getByText('Withdrawn: Data Analyst.')).toBeInTheDocument()
    expect(screen.getByText('1 role')).toBeInTheDocument()
    expect(screen.getByRole('article', { name: 'Clerk' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Board' })).toHaveFocus()
  })

  it('leaves the role there and says so when it fails', async () => {
    mockApi({ ...admin, ...board, 'POST /api/admin/board/r1/hide': () => ({ status: 409, body: { detail: 'That role is already archived.' } }) })
    answerWith('Withdraw')
    renderAt('/board')
    await userEvent.click(await screen.findByRole('button', { name: 'Withdraw Data Analyst' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('already archived')
    expect(screen.getByRole('article', { name: 'Data Analyst' })).toBeInTheDocument()
  })

  it('is not offered to anyone else', async () => {
    mockApi({ ...admin, ...board, 'GET /api/auth/me': ME })
    renderAt('/board')
    await screen.findByRole('article', { name: 'Clerk' })
    expect(screen.queryByRole('button', { name: /^Withdraw/ })).not.toBeInTheDocument()
  })

  it('can be undone on the Moderation page', async () => {
    const gone = { ...ROLE, status: 'hidden', withdrawn: true, report_count: 0, reports: [], approved: true, edited: null }
    const calls = mockApi({
      ...admin,
      'GET /api/admin/queue': { pending: [], reported: [], companies: [], hidden: [], withdrawn: [gone], flagged: [] },
      'GET /api/admin/nea': { total: 0, synced_at: null },
      'POST /api/admin/board/r1/restore': { ...gone, status: 'verified', withdrawn: false },
    })
    renderAt('/admin')
    const list = await screen.findByRole('region', { name: /Withdrawn by a moderator/ })
    await userEvent.click(within(list).getByRole('button', { name: 'Put back Data Analyst' }))
    expect(await screen.findByText('Data Analyst: put back.')).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/api/admin/board/r1/restore')).toBe(true)
  })

  it('tells the person who shared it who took it down', async () => {
    const mine = { ...ROLE, mine: true, status: 'hidden' }
    mockApi({
      ...admin,
      'GET /api/auth/me': ME,
      'GET /api/board/mine': { items: [{ ...mine, withdrawn: true }, { ...mine, id: 'r2', title: 'Clerk' }], total: 2, next_offset: null },
    })
    renderAt('/board/mine')
    expect(within(await screen.findByRole('article', { name: 'Data Analyst' })).getByText(/A moderator withdrew this post/)).toBeInTheDocument()
    expect(within(screen.getByRole('article', { name: 'Clerk' })).getByText(/Reported by several people/)).toBeInTheDocument()
  })
})
