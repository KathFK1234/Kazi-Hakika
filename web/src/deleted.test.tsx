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
  renderAt('/settings/data')
  await userEvent.type(await screen.findByLabelText(/Type your handle/), 'wanjiru')
  await userEvent.click(screen.getByRole('button', { name: 'Delete my account for good' }))
  expect(await screen.findByRole('heading', { name: 'Your account is deleted' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Sign out' })).not.toBeInTheDocument()
})

it('asks someone with no handle yet for the temporary name the page shows', async () => {
  let sent: unknown = null
  mockApi({
    'GET /api/meta': META,
    'GET /api/auth/me': { ...ME, handle: 'new-0a1b2c3d4e', handle_chosen: false, email_verified: false },
    'GET /api/account/digest-preview': { will_send: false, reasons: [], items: [] },
    'DELETE /api/account': (init?: RequestInit) => {
      sent = JSON.parse(String(init?.body))
      return { status: 204 }
    },
  })
  renderAt('/settings/data')
  const confirm = await screen.findByLabelText("Type your account's temporary name (new-0a1b2c3d4e) to confirm")
  expect(screen.queryByLabelText(/Type your handle/)).not.toBeInTheDocument()
  await userEvent.type(confirm, 'new-0a1b2c3d4e')
  await userEvent.click(screen.getByRole('button', { name: 'Delete my account for good' }))
  expect(await screen.findByRole('heading', { name: 'Your account is deleted' })).toBeInTheDocument()
  expect(sent).toMatchObject({ confirm_handle: 'new-0a1b2c3d4e' })
})

it('says before deleting, and on the privacy page, that the handle stays blocked and what is kept for it', async () => {
  mockApi({
    'GET /api/meta': META,
    'GET /api/auth/me': ME,
    'GET /api/account/digest-preview': { will_send: false, reasons: [], items: [] },
  })
  const settings = renderAt('/settings/data')
  const section = await screen.findByRole('region', { name: 'Delete account' })
  expect(section).toHaveTextContent(/nobody can choose your handle for 12 months, you included/)
  expect(section).toHaveTextContent(/keep only a scrambled code of the handle and the day it ends/)
  settings.unmount()
  renderAt('/privacy')
  expect(await screen.findByText(/keep your handle from being chosen again for 12 months/)).toHaveTextContent(
    /no email and nothing that links it to your posts/,
  )
})
