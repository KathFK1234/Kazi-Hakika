import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { AppRoutes } from './App'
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

it('shows a deleted account as signed out, even if the server hiccups after', async () => {
  let deleted = false
  mockApi({
    'GET /api/meta': META,
    'GET /api/auth/me': () => (deleted ? { status: 502 } : { body: ME }),
    'GET /api/account/digest-preview': { will_send: false, reasons: [], items: [] },
    'DELETE /api/account': () => {
      deleted = true
      return { status: 204 }
    },
  })
  renderAt('/settings')
  await userEvent.type(await screen.findByLabelText(/Type your handle/), 'wanjiru')
  await userEvent.click(screen.getByRole('button', { name: 'Delete my account for good' }))
  expect(await screen.findByRole('heading', { name: 'Your account is deleted' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Sign out' })).not.toBeInTheDocument()
})
