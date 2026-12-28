import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { answer } from './test/answer'
import { ME, META, mockApi } from './test/mockApi'

it('clears the error once deleting a check-in works', async () => {
  let tries = 0
  const checkin = { id: 'c1', on_date: '2026-11-01', ideal_role: 'SRE', excited: null, energised: null, drained: null, changed: null }
  mockApi({
    'GET /api/meta': { ...META, features: { dira: true, connector: false } },
    'GET /api/auth/me': ME,
    'GET /api/dira': {
      settings: { checkin_interval_weeks: null, next_checkin_on: null, weekly_target: null },
      due: false,
      week: { target: null, applied_this_week: 0 },
      checkins: [checkin],
    },
    'GET /api/dira/entries': () => ({ body: [] }),
    'DELETE /api/dira/checkins/c1': () => (tries++ ? { status: 204 } : { status: 500, body: { detail: 'Try again.' } }),
  })
  render(
    <MemoryRouter initialEntries={['/dira']}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
  const remove = await screen.findByRole('button', { name: 'Delete this check-in', hidden: true })
  await userEvent.click(remove)
  await answer('Delete')
  expect(await screen.findByText('Try again.')).toBeInTheDocument()
  await userEvent.click(remove)
  await answer('Delete')
  await waitFor(() => expect(screen.queryByText('Try again.')).toBeNull())
})
