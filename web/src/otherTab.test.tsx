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

it('signs out a session that was started again in another tab', async () => {
  let token = 'csrf-123'
  const calls = mockApi({
    'GET /api/meta': META,
    'GET /api/auth/me': () => ({ body: { ...ME, csrf_token: token } }),
    'GET /api/applications': { items: [], total: 0, next_offset: null },
    'POST /api/auth/logout': (init) =>
      new Headers(init?.headers).get('X-CSRF-Token') === token
        ? { status: 204 }
        : { status: 403, body: { detail: 'CSRF check failed.' } },
  })
  renderAt('/profile')
  const out = await screen.findByRole('button', { name: 'Sign out' })
  token = 'csrf-456'
  await userEvent.click(out)
  expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
  expect(calls.filter((c) => c.path === '/api/auth/logout')).toHaveLength(2)
})
