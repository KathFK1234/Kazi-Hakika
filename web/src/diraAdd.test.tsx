import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { DiraPage } from './pages/DiraPage'
import { mockApi } from './test/mockApi'

const entry = (id: string, text: string) => ({
  id, kind: 'win', text, happened_on: '2026-11-01', application_id: null, done_at: null,
})

it('keeps older entries on the page when one is added', async () => {
  const all = Array.from({ length: 101 }, (_, i) => entry(`e${i}`, `Win ${i}`))
  mockApi({
    'GET /api/dira': {
      settings: { checkin_interval_weeks: null, next_checkin_on: null, weekly_target: null },
      due: false,
      week: { target: null, applied_this_week: 0 },
      checkins: [],
    },
    'GET /api/dira/entries': (_: unknown, url: URL) => {
      const from = Number(url.searchParams.get('offset') ?? 0)
      return { body: all.slice(from, from + 100) }
    },
    'POST /api/dira/entries': entry('new', 'Brand new'),
  })
  render(
    <MemoryRouter>
      <DiraPage />
    </MemoryRouter>,
  )
  await userEvent.click(await screen.findByRole('button', { name: 'Show older entries' }))
  await screen.findByText(/Win 100/)
  await userEvent.type(screen.getByLabelText(/What happened/), 'Brand new')
  await userEvent.click(screen.getByRole('button', { name: 'Add' }))
  expect(await screen.findByText(/Brand new/)).toBeInTheDocument()
  expect(screen.getByText(/Win 100/)).toBeInTheDocument()
}, 20_000)

it('shows the earlier ones too when they failed to load before one was added', async () => {
  let tries = 0
  mockApi({
    'GET /api/dira': {
      settings: { checkin_interval_weeks: null, next_checkin_on: null, weekly_target: null },
      due: false,
      week: { target: null, applied_this_week: 0 },
      checkins: [],
    },
    'GET /api/dira/entries': () =>
      tries++ ? { body: [entry('new', 'Brand new'), entry('old', 'Older win')] } : { status: 500, body: { detail: 'Try again.' } },
    'POST /api/dira/entries': entry('new', 'Brand new'),
  })
  render(
    <MemoryRouter>
      <DiraPage />
    </MemoryRouter>,
  )
  await screen.findByText('Try again.')
  await userEvent.type(screen.getByLabelText(/What happened/), 'Brand new')
  await userEvent.click(screen.getByRole('button', { name: 'Add' }))
  expect(await screen.findByText(/Older win/)).toBeInTheDocument()
  expect(screen.getAllByText(/Brand new/)).toHaveLength(1)
})
