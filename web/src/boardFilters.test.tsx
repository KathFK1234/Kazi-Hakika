import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useEffect } from 'react'
import { MemoryRouter, useNavigate } from 'react-router'
import { vi } from 'vitest'
import { AuthProvider } from './auth'
import { BoardPage } from './pages/BoardPage'

const nav: { go: (to: string) => void } = { go: () => {} }

function Grab() {
  const navigate = useNavigate()
  useEffect(() => {
    nav.go = (to) => void navigate(to)
  }, [navigate])
  return null
}

const role = (id: string) => ({
  id, title: `Role ${id}`, company_name: 'Tausi', job_url: 'https://tausi.co.ke/1', location: null, remote: false,
  deadline: null, status: 'verified', checks: [], posted_by: 'amina', created_at: '2026-11-27T06:00:00Z',
  checked_at: '2026-11-27T06:00:00Z', mine: false, pending_review: false,
})

type Answer = { items: unknown[]; total: number; next_offset: number | null } | 'fails'

function renderBoard(answer: (query: URLSearchParams) => Answer | Promise<Answer>) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string) => {
      const url = new URL(input, 'http://localhost')
      if (url.pathname !== '/api/board') return new Response('{}', { status: 401 })
      const body = await answer(url.searchParams)
      if (body === 'fails') return new Response(JSON.stringify({ detail: 'Try again.' }), { status: 500 })
      return new Response(JSON.stringify(body))
    }),
  )
  render(
    <MemoryRouter initialEntries={['/board?q=first']}>
      <AuthProvider>
        <Grab />
        <BoardPage />
      </AuthProvider>
    </MemoryRouter>,
  )
}

it('shows the filters that are in use after going elsewhere on the board', async () => {
  renderBoard(() => ({ items: [], total: 0, next_offset: null }))
  const search = await screen.findByLabelText('Search')
  expect(search).toHaveValue('first')
  act(() => nav.go('/board?location=Nairobi&remote=true'))
  await waitFor(() => expect(search).toHaveValue(''))
  expect(screen.getByLabelText('Location')).toHaveValue('Nairobi')
  expect(screen.getByLabelText('Remote only')).toBeChecked()
  act(() => nav.go('/board'))
  await waitFor(() => expect(screen.getByLabelText('Remote only')).not.toBeChecked())
  expect(screen.getByLabelText('Location')).toHaveValue('')
})

it('never adds an old search\'s roles to a new one', async () => {
  let late: (a: Answer) => void = () => {}
  renderBoard((query) => {
    if (query.get('q') === 'second') return { items: [role('new')], total: 1, next_offset: null }
    if (query.get('offset') === '0') return { items: [role('old')], total: 2, next_offset: 1 }
    return new Promise((resolve) => (late = resolve))
  })
  await userEvent.click(await screen.findByRole('button', { name: 'Show more roles' }))
  act(() => nav.go('/board?q=second'))
  expect(await screen.findByText('Role new')).toBeInTheDocument()
  await act(async () => late({ items: [role('stray')], total: 2, next_offset: 2 }))
  expect(screen.queryByText('Role stray')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Show more roles' })).not.toBeInTheDocument()
})

it('after a failed search, shows no older roles and can search again', async () => {
  let tries = 0
  renderBoard((query) => {
    if (query.get('q') === 'first') return { items: [role('old')], total: 30, next_offset: 20 }
    return tries++ ? { items: [role('new')], total: 1, next_offset: null } : 'fails'
  })
  await screen.findByText('Role old')
  const search = screen.getByLabelText('Search')
  await userEvent.clear(search)
  await userEvent.type(search, 'second')
  await userEvent.click(screen.getByRole('button', { name: 'Show roles' }))
  expect(await screen.findByText('Try again.')).toBeInTheDocument()
  expect(screen.queryByText('Role old')).not.toBeInTheDocument()
  expect(screen.queryByText('30 roles')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Show more roles' })).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Show roles' }))
  expect(await screen.findByText('Role new')).toBeInTheDocument()
  expect(screen.queryByText('Try again.')).not.toBeInTheDocument()
  expect(screen.getByText('1 role')).toBeInTheDocument()
})

it('a slow, older search never replaces a newer one', async () => {
  let late: (a: Answer) => void = () => {}
  renderBoard((query) => {
    if (query.get('q') === 'second') return { items: [role('new')], total: 1, next_offset: null }
    return new Promise((resolve) => (late = resolve))
  })
  await screen.findByLabelText('Search')
  act(() => nav.go('/board?q=second'))
  expect(await screen.findByText('Role new')).toBeInTheDocument()
  await act(async () => late({ items: [role('old')], total: 30, next_offset: 20 }))
  expect(screen.getByText('Role new')).toBeInTheDocument()
  expect(screen.queryByText('Role old')).not.toBeInTheDocument()
})

it('asks for nothing when the search has not changed', async () => {
  let asked = 0
  renderBoard(() => {
    asked += 1
    return { items: [role('a')], total: 1, next_offset: null }
  })
  await screen.findByText('Role a')
  const before = asked
  await userEvent.click(screen.getByRole('button', { name: 'Show roles' }))
  expect(asked).toBe(before)
  expect(screen.getByText('Role a')).toBeInTheDocument()
})
