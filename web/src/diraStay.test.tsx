import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { DiraPage } from './pages/DiraPage'
import { answer } from './test/answer'
import { mockApi } from './test/mockApi'

const entry = (i: number) => ({
  id: `e${i}`, kind: 'goal', text: `Goal ${i}`, happened_on: '2026-11-01', application_id: null, done_at: null,
})
const checkin = (id: string, on_date: string) => ({
  id, on_date, ideal_role: `Role ${id}`, excited: null, energised: null, drained: null, changed: null,
  confidence_planning: null, confidence_control: null, confidence_curiosity: null, confidence_action: null,
})
const SETTINGS = { checkin_interval_weeks: null, next_checkin_on: null, weekly_target: null }

function renderPage(checkins: unknown[], entries: unknown[]) {
  let list = checkins
  mockApi({
    'GET /api/dira': () => ({ body: { settings: SETTINGS, due: false, week: { target: null, applied_this_week: 0 }, checkins: list } }),
    'GET /api/dira/entries': (_: unknown, url: URL) => {
      const from = Number(url.searchParams.get('offset') ?? 0)
      return { body: entries.slice(from, from + 100) }
    },
    'PATCH /api/dira/entries/e104': { ...entry(104), done_at: '2026-11-30T08:00:00Z' },
    'DELETE /api/dira/entries/e103': () => ({ status: 204 }),
    'DELETE /api/dira/checkins/c1': () => {
      list = list.filter((c) => (c as { id: string }).id !== 'c1')
      return { status: 204 }
    },
  })
  render(
    <MemoryRouter>
      <DiraPage />
    </MemoryRouter>,
  )
}

it('keeps older entries on the page when one of them changes', async () => {
  renderPage([], Array.from({ length: 105 }, (_, i) => entry(i)))
  await userEvent.click(await screen.findByRole('button', { name: 'Show older entries' }))
  const last = (await screen.findByText(/Goal 104/)).closest('li') as HTMLElement
  await userEvent.click(last.querySelector('button') as HTMLElement)
  expect(await screen.findByRole('button', { name: 'Not done yet' })).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Delete: Goal 103' }))
  await waitFor(() => expect(screen.queryByText(/Goal 103/)).not.toBeInTheDocument())
  expect(screen.getByRole('heading', { name: 'Wins, learnings and goals' })).toHaveFocus()
  expect(screen.getByText(/Goal 104/)).toBeInTheDocument()
}, 20_000)

it('still compares two check-ins after one of them is deleted', async () => {
  renderPage([checkin('c3', '2026-11-01'), checkin('c2', '2026-09-01'), checkin('c1', '2026-07-01')], [])
  const region = () => screen.queryByRole('region', { name: 'Two check-ins side by side' })
  await waitFor(() => expect(region()).toHaveTextContent('Role c1'))
  const remove = screen.getAllByText('Delete this check-in')
  await userEvent.click(remove[remove.length - 1])
  await answer('Delete')
  await waitFor(() => expect(screen.getAllByText('Delete this check-in')).toHaveLength(2))
  expect(region()).toHaveTextContent('Role c2')
  expect(screen.getByRole('heading', { name: 'Your direction over time' })).toHaveFocus()
})
