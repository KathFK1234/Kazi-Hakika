import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AppRoutes } from './App'
import { MemoryRouter } from 'react-router'
import { AuthProvider } from './auth'
import { ME, META, mockApi } from './test/mockApi'

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
}

it('a server hiccup does not show the person as signed out', async () => {
  let asked = 0
  mockApi({
    'GET /api/meta': META,
    'GET /api/auth/me': () => (asked++ === 0 ? { body: ME } : { status: 502 }),
    'GET /api/account/digest-preview': { will_send: false, reasons: [], items: [] },
    'PATCH /api/account/settings': { reminder_opt_in: false },
  })
  renderAt('/settings/reminders')
  await userEvent.click(await screen.findByRole('checkbox', { name: /Email me one digest/ }))
  await waitFor(() => expect(asked).toBe(2))
  expect(screen.getByRole('heading', { name: 'Settings' })).toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: 'Sign in' })).not.toBeInTheDocument()
})

it('a late answer about reminders says nothing on another part of Settings', async () => {
  let fail = () => {}
  mockApi({
    'GET /api/meta': META,
    'GET /api/auth/me': ME,
    'GET /api/account/digest-preview': () => new Promise((done) => (fail = () => done({ status: 502 }))) as never,
  })
  renderAt('/settings/reminders')
  await userEvent.click(await screen.findByRole('link', { name: 'Apps and data' }))
  await screen.findByRole('region', { name: 'Delete account' })
  await act(async () => fail())
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})
