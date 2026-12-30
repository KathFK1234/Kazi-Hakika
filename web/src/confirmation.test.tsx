import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { answer } from './test/answer'
import { ME, META, mockApi } from './test/mockApi'

const FEE = { id: 'no_fees', label: 'No fees asked', result: 'flag', detail: 'The ad asks for a fee.' }
const ROLE = {
  id: 'r1', title: 'Data Analyst', company_name: 'Tausi', job_url: 'https://tausi.co.ke/jobs/1',
  location: 'Nairobi', remote: false, deadline: null, status: 'unverified',
  checks: [
    { id: 'link_present', label: 'Link to the job', result: 'pass', detail: 'A link was given.' },
    { id: 'domain_match', label: 'Matches the company', result: 'warn', detail: 'Open it to check.' },
  ],
  confirmed_by_moderator: null as { reason: string } | null,
  posted_by: 'amina', created_at: '2026-11-27T06:00:00Z', checked_at: '2026-11-27T06:00:00Z',
  mine: false, pending_review: false, withdrawn: false,
}
const EXTRA = { report_count: 0, reports: [], approved: true, edited: null, confirmed: { by: 'kazimod', at: '2026-12-29T13:00:00Z' } }
const REASON = 'I called their HR office.'
const DONE = { ...ROLE, ...EXTRA, status: 'verified', confirmed_by_moderator: { reason: REASON } }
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

describe('a moderator confirms a role', () => {
  it('asks for the tick and a reason, then shows both label and confirmation', async () => {
    const calls = mockApi({ ...admin, 'GET /api/board/r1': ROLE, 'POST /api/admin/board/r1/confirm': DONE })
    renderAt('/board/r1/edit')
    const part = await screen.findByRole('region', { name: 'Confirm this role yourself' })
    expect(within(part).getByRole('list', { name: "What didn't pass" })).toHaveTextContent('Open it to check.')
    expect(within(part).queryByText('A link was given.')).not.toBeInTheDocument()
    const confirm = within(part).getByRole('button', { name: 'Confirm Data Analyst' })
    await userEvent.click(confirm)
    expect(within(part).getByText(/Tick "I checked/)).toBeInTheDocument()
    await userEvent.click(within(part).getByLabelText('I checked this role myself'))
    await userEvent.type(within(part).getByLabelText("Why it's real"), 'short')
    await userEvent.click(confirm)
    expect(within(part).getByText(/at least 10 characters/)).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await userEvent.clear(within(part).getByLabelText("Why it's real"))
    await userEvent.type(within(part).getByLabelText("Why it's real"), REASON)
    await userEvent.click(confirm)
    expect(await screen.findByText(/on the board as Verified, with your reason/)).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
      reason: REASON, job_url: ROLE.job_url, company_name: 'Tausi', flags: [], warnings: ['domain_match'],
    })
    expect(within(part).getByText(/Confirmed by kazimod/)).toBeInTheDocument()
    const open = within(part).getByRole('list', { name: "Couldn't be verified automatically" })
    expect(open).toHaveTextContent('Open it to check.')
    expect(within(part).getByRole('list', { name: 'Passed automatically' })).toHaveTextContent('A link was given.')
  })

  it('is ticked again when the role is no longer the one that was looked at', async () => {
    const dead = { id: 'link_resolves', label: 'The link opens', result: 'warn', detail: "The page wasn't found." }
    let role: object = ROLE
    const calls = mockApi({
      ...admin,
      'GET /api/board/r1': () => ({ status: 200, body: role }),
      'POST /api/admin/board/r1/confirm': { status: 409, body: { detail: 'This role changed after you opened it. Look at it again.' } },
    })
    renderAt('/board/r1/edit')
    const part = await screen.findByRole('region', { name: 'Confirm this role yourself' })
    const tick = () => within(part).getByLabelText('I checked this role myself')
    const again = () => userEvent.click(screen.getByRole('button', { name: /Start again/ }))
    await userEvent.click(tick())
    await userEvent.type(within(part).getByLabelText("Why it's real"), REASON)
    await again()
    expect(tick()).toBeChecked()

    role = { ...ROLE, checks: [...ROLE.checks, dead] }
    await again()
    expect(await within(part).findByText("The page wasn't found.")).toBeInTheDocument()
    expect(tick()).not.toBeChecked()
    expect(within(part).getByLabelText("Why it's real")).toHaveValue(REASON)
    await userEvent.click(within(part).getByRole('button', { name: 'Confirm Data Analyst' }))
    expect(within(part).getByText(/Tick "I checked/)).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('asks again, naming what was found, for a role flagged as a likely scam', async () => {
    const flagged = { ...ROLE, ...EXTRA, confirmed: null, status: 'flagged', checks: [...ROLE.checks, FEE] }
    const calls = mockApi({
      ...admin,
      'GET /api/admin/queue': { pending: [], reported: [], companies: [], hidden: [], withdrawn: [], flagged: [flagged] },
      'GET /api/admin/nea': { total: 0, synced_at: null },
      'POST /api/admin/board/r1/confirm': { ...flagged, status: 'unverified', confirmed_by_moderator: { reason: REASON } },
    })
    renderAt('/admin')
    const card = await screen.findByRole('article', { name: 'Data Analyst' })
    await userEvent.click(within(card).getByLabelText('Confirm this role yourself: Data Analyst'))
    await userEvent.click(within(card).getByLabelText('I checked this role myself'))
    await userEvent.type(within(card).getByLabelText("Why it's real"), REASON)
    await userEvent.click(within(card).getByRole('button', { name: 'Confirm Data Analyst' }))
    expect(await screen.findByRole('alertdialog')).toHaveTextContent(/The checks found: The ad asks for a fee\./)
    await answer('Cancel')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await userEvent.click(within(card).getByRole('button', { name: 'Confirm Data Analyst' }))
    await answer('Confirm it anyway')
    expect(await screen.findByText(/Data Analyst: confirmed\. It's on the board as Unverified, with the red flag and your reason/)).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')?.body).toMatchObject({ flags: ['no_fees'] })
  })

  it('is taken back after asking', async () => {
    const calls = mockApi({ ...admin, 'GET /api/board/r1': DONE, 'DELETE /api/admin/board/r1/confirm': { ...ROLE, ...EXTRA, confirmed: null } })
    renderAt('/board/r1/edit')
    await userEvent.click(await screen.findByRole('button', { name: 'Take back the confirmation of Data Analyst' }))
    await answer('Take it back')
    expect(await screen.findByText('Data Analyst: confirmation taken back.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'DELETE')).toBe(true)
    expect(screen.getByRole('button', { name: 'Confirm Data Analyst' })).toBeInTheDocument()
  })

  it('is shown as Verified, with what could not be verified apart from what passed', async () => {
    const shown = { ...ROLE, status: 'verified', confirmed_by_moderator: { reason: REASON } }
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME, 'GET /api/board': { items: [shown], total: 1, next_offset: null } })
    renderAt('/board')
    const card = await screen.findByRole('article', { name: 'Data Analyst' })
    expect(within(card).getByText('Verified')).toBeInTheDocument()
    expect(within(card).getByText('Checks: confirmed by a moderator, 1 not verified automatically')).toBeInTheDocument()
    const inOrder = ["Couldn't be verified automatically", 'Open it to check.', 'A moderator checked and confirmed this role.', REASON, 'Passed automatically', 'A link was given.']
    const text = card.textContent ?? ''
    const places = inOrder.map((words) => text.indexOf(words))
    expect(places).not.toContain(-1)
    expect(places).toEqual([...places].sort((a, b) => a - b))
  })

  it('is shown to everyone with the label and the red flag, and without who', async () => {
    const shown = { ...ROLE, checks: [...ROLE.checks, FEE], confirmed_by_moderator: { reason: REASON } }
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME, 'GET /api/board': { items: [shown], total: 1, next_offset: null } })
    renderAt('/board')
    const card = await screen.findByRole('article', { name: 'Data Analyst' })
    expect(within(card).getByText('Unverified')).toBeInTheDocument()
    expect(within(card).getByText(/A moderator checked and confirmed this role/).parentElement).toHaveTextContent(REASON)
    expect(within(card).getByText(/The automatic checks found a red flag/).parentElement).toHaveTextContent('The ad asks for a fee.')
    expect(within(card).queryByRole('button', { name: /confirm/i })).not.toBeInTheDocument()
  })
})
