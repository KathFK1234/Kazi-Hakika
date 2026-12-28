import { render, screen } from '@testing-library/react'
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

const NONE = { items: [], total: 0, next_offset: null }

describe('signing out', () => {
  it('never says signed out while the session is still there', async () => {
    let up = false
    mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': ME,
      'GET /api/applications': NONE,
      'POST /api/auth/logout': () => ({ status: up ? 204 : 502 }),
    })
    renderAt('/profile')
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('still signed in')
    expect(screen.getByRole('button', { name: 'Sign out' })).toBeInTheDocument()
    up = true
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(screen.queryByText(/still signed in/)).not.toBeInTheDocument()
  })

  it('counts a session that had already ended as signed out', async () => {
    mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': ME,
      'GET /api/applications': NONE,
      'POST /api/auth/logout': () => ({ status: 401 }),
    })
    renderAt('/profile')
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
  })
})
