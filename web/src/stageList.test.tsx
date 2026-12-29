import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { app, ME, META, mockApi } from './test/mockApi'

const ROLES = [
  app({ id: 'a1', role_title: 'Data Analyst', stage: 'saved', deadline: '2030-01-05' }),
  app({ id: 'a2', role_title: 'QA Engineer', stage: 'applied' }),
  app({ id: 'a3', role_title: 'Office Assistant', stage: 'rejected' }),
]
const group = (name: RegExp) => within(screen.getByRole('region', { name }))
const show = () => within(screen.getByRole('group', { name: 'Show' }))

function start(path = '/applications', more: Parameters<typeof mockApi>[0] = {}) {
  const roles = { items: ROLES, total: ROLES.length, next_offset: null }
  const calls = mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME, 'GET /api/applications': roles, ...more })
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
  return calls
}

describe('the list by stage', () => {
  beforeEach(() => localStorage.setItem('kazi.view', 'list'))
  afterEach(() => localStorage.clear())

  it('puts every role under its stage, with counts, and the closed ones folded', async () => {
    start()
    expect(await screen.findByRole('heading', { name: 'Saved 1' })).toBeInTheDocument()
    expect(group(/^Saved/).getByRole('link', { name: 'Data Analyst' })).toBeVisible()
    expect(group(/^Applied/).getByRole('link', { name: 'QA Engineer' })).toBeVisible()
    // An empty stage has its place, and nothing to unfold.
    expect(screen.getByRole('heading', { name: 'Offer 0' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Offer 0', expanded: true })).toBeNull()

    expect(screen.queryByRole('link', { name: 'Office Assistant' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Rejected 1', expanded: false }))
    expect(screen.getByRole('link', { name: 'Office Assistant' })).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'Applied 1', expanded: true }))
    expect(screen.queryByRole('link', { name: 'QA Engineer' })).toBeNull()
  })

  it('moves a role from its row, unfolds where it went, and keeps the focus on it', async () => {
    const calls = start('/applications', { 'PATCH /api/applications/a2': { ...ROLES[1], stage: 'rejected', events: [] } })
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Move QA Engineer to' }), 'rejected')
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ stage: 'rejected' })
    expect(await group(/^Rejected/).findByRole('link', { name: 'QA Engineer' })).toBeVisible()
    expect(screen.getByRole('combobox', { name: 'Move QA Engineer to' })).toHaveFocus()
    expect(await screen.findByText('Moved QA Engineer to Rejected.')).toBeInTheDocument()
  })

  it('shows one stage alone and all of them again', async () => {
    start()
    await userEvent.click((await screen.findByRole('group', { name: 'Show' })).querySelector('button:nth-child(3)')!)
    expect(show().getByRole('button', { name: 'Applied 1' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('link', { name: 'QA Engineer' })).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Saved 1' })).toBeNull()

    await userEvent.click(show().getByRole('button', { name: 'Offer 0' }))
    expect(screen.getByText('Nothing here right now.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Show all' }))
    expect(screen.getByRole('button', { name: /^All/ })).toHaveFocus()
    expect(show().getByRole('button', { name: 'All 3' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('heading', { name: 'Saved 1' })).toBeInTheDocument()
  })

  it('has the focus on the chosen stage when a role leaves it', async () => {
    start('/applications?stage=applied', { 'PATCH /api/applications/a2': { ...ROLES[1], stage: 'interview', events: [] } })
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Move QA Engineer to' }), 'interview')
    expect(await screen.findByText('Nothing here right now.')).toBeInTheDocument()
    expect(show().getByRole('button', { name: 'Applied 0' })).toHaveFocus()
  })
})

describe('a link to one stage', () => {
  afterEach(() => localStorage.clear())

  it('opens the list on it, whatever the usual view, and Board leaves it', async () => {
    start('/applications?stage=rejected')
    // Closed, but asked for.
    expect(await screen.findByRole('link', { name: 'Office Assistant' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'List' })).toHaveAttribute('aria-pressed', 'true')
    // Only a press on Board or List is remembered.
    expect(localStorage.getItem('kazi.view')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Board' }))
    expect(screen.getByRole('group', { name: 'Applications by stage' })).toBeInTheDocument()
    expect(localStorage.getItem('kazi.view')).toBe('board')
  })

  it('stays in the list when it goes back to all', async () => {
    start('/applications?stage=applied')
    await userEvent.click(await screen.findByRole('button', { name: 'All 3' }))
    expect(screen.getByRole('button', { name: 'List' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('takes a made-up stage as none', async () => {
    start('/applications?stage=constructor')
    expect(await screen.findByRole('group', { name: 'Applications by stage' })).toBeInTheDocument()
  })
})
