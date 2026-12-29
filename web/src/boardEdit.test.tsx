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
      /^If you are a moderator and edit a role on the board: that it was you, and when, seen only by moderators\.$/,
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
  })

  it('sends everyone else away', async () => {
    const calls = mockApi({ ...admin, 'GET /api/auth/me': ME })
    renderAt('/board/r1/edit')
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Edit a role' })).not.toBeInTheDocument())
    expect(calls.some((c) => c.path.startsWith('/api/board/r1'))).toBe(false)
  })
})
