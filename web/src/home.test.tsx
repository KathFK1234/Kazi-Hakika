import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { todayIso } from './dates'
import { app, ME, META, mockApi } from './test/mockApi'

const day = (n: number) => todayIso(new Date(Date.now() + n * 86_400_000))
const page = (items: unknown[]) => ({ items, total: items.length, next_offset: null })

function open(path: string, more: Parameters<typeof mockApi>[0] = {}) {
  const calls = mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME, 'GET /api/applications': page([]), ...more })
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
  return calls
}

afterEach(() => vi.useRealTimers())

describe('Home', () => {
  it('says what is due next and how many roles are in each stage', async () => {
    open('/', {
      'GET /api/applications': page([
        app({ id: 'a1', role_title: 'Data Analyst', company_name: 'Acme', stage: 'saved', deadline: day(2) }),
        app({ id: 'a2', role_title: 'SRE', company_name: 'Bank', stage: 'interview', deadline: day(-3) }),
        // Closed: neither due nor among the open stages.
        app({ id: 'a3', role_title: 'Clerk', stage: 'rejected', deadline: day(1) }),
        app({ id: 'a4', role_title: 'Later', stage: 'saved', deadline: day(30) }),
      ]),
    })
    expect(await screen.findByRole('heading', { level: 1, name: new RegExp(`^Good .*, ${ME.handle}$`) })).toBeInTheDocument()
    const top = within(screen.getByRole('region', { name: /^Good/ }))
    expect(await top.findByRole('link', { name: 'SRE' })).toHaveAttribute('href', '/applications/a2')
    expect(top.getByText(/3 days overdue/)).toBeInTheDocument()

    const stages = within(screen.getByRole('region', { name: 'Where you stand' }))
    expect(stages.getByRole('link', { name: '2 Saved' })).toHaveAttribute('href', '/applications?stage=saved')
    expect(stages.getByRole('link', { name: '0 Offer' })).toHaveAttribute('href', '/applications?stage=offer')
    expect(stages.getByRole('link', { name: 'Rejected: 1' })).toHaveAttribute('href', '/applications?stage=rejected')
    expect(stages.queryByRole('link', { name: /Withdrawn/ })).toBeNull()

    const due = within(screen.getByRole('region', { name: 'Due in the next 7 days' }))
    expect(due.getAllByRole('listitem').map((li) => li.textContent)).toEqual(['SREBank3 days overdue', 'Data AnalystAcmeDue in 2 days'])
  })

  it('leads to one stage of the list', async () => {
    open('/', { 'GET /api/applications': page([app({ role_title: 'SRE', stage: 'applied' })]) })
    await userEvent.click(await screen.findByRole('link', { name: '1 Applied' }))
    expect(await screen.findByRole('heading', { name: 'My applications' })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Applied 1', pressed: true })).toBeInTheDocument()
  })

  it('has a first day with nothing tracked, and offers the chat only while it is on', async () => {
    open('/')
    expect(await screen.findByRole('heading', { name: 'A good first day' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Add your first role' })).toHaveAttribute('href', '/applications/new')
    expect(screen.queryByRole('heading', { name: 'Where you stand' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Ask a question' })).toBeNull()
  })

  it('offers the chat while it is on, and greets without a name until there is one', async () => {
    open('/', {
      'GET /api/meta': { ...META, features: { ...META.features, assistant: true } },
      'GET /api/auth/me': { ...ME, handle: 'new-0123456789', handle_chosen: false },
    })
    expect(await screen.findByRole('link', { name: 'Ask a question' })).toHaveAttribute('href', '/ask')
    expect(screen.getByRole('heading', { level: 1, name: /^Good (morning|afternoon|evening)$/ })).toBeInTheDocument()
    expect(screen.queryByText(/new-0123456789/)).toBeNull()
    expect(screen.getByRole('link', { name: 'Profile' })).toHaveAttribute('href', '/profile')
  })

  it('never calls it a first day when the roles could not be loaded', async () => {
    let up = false
    open('/', {
      'GET /api/applications': () => (up ? { body: page([app({ role_title: 'SRE' })]) } : { status: 502 }),
    })
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'A good first day' })).toBeNull()
    expect(screen.getByRole('link', { name: 'Add a role' })).toBeInTheDocument()
    // Still down: the button is where it was, with the focus.
    const again = screen.getByRole('button', { name: 'Try again' })
    await userEvent.click(again)
    expect(again).toHaveFocus()
    up = true
    await userEvent.click(again)
    expect(await screen.findByRole('heading', { name: 'Where you stand' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it.each([
    [5, 'morning'],
    [12, 'afternoon'],
    [17, 'evening'],
    [2, 'evening'],
  ])('at %i o’clock says good %s', async (hour, said) => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(2030, 0, 5, hour) })
    open('/')
    expect(await screen.findByRole('heading', { level: 1, name: new RegExp(`^Good ${said}`) })).toBeInTheDocument()
  })
})

describe('the profile page', () => {
  it('shows who they are here, and only what is there for them', async () => {
    open('/profile')
    expect(await screen.findByRole('heading', { level: 1, name: ME.handle })).toBeInTheDocument()
    const main = within(screen.getByRole('main'))
    expect(main.getByText(ME.email)).toBeInTheDocument()
    expect(main.getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['/board/mine', '/settings'])
  })

  it('has a handle chosen on it', async () => {
    let me = { ...ME, handle: 'new-0123456789', handle_chosen: false }
    open('/profile', {
      'GET /api/auth/me': () => ({ body: me }),
      'PUT /api/account/handle': () => {
        me = { ...me, handle: 'amina', handle_chosen: true }
        return { body: { handle: 'amina' } }
      },
    })
    expect(await screen.findByRole('heading', { level: 1, name: 'Your profile' })).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Choose your handle'), 'amina{Enter}')
    await userEvent.click(await screen.findByRole('button', { name: 'Yes, save it' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'amina' })).toBeInTheDocument()
    expect(await screen.findByRole('link', { name: 'Profile: amina' })).toBeInTheDocument()
    expect(screen.getByText('Your handle is amina.')).toHaveFocus()
  })
})
