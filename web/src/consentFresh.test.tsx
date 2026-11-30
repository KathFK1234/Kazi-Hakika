import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useEffect } from 'react'
import { MemoryRouter, useNavigate } from 'react-router'
import { AuthProvider } from './auth'
import { ConsentPage } from './pages/ConsentPage'
import { ME, mockApi } from './test/mockApi'

const nav: { go: (to: string) => void } = { go: () => {} }

function Grab() {
  const navigate = useNavigate()
  useEffect(() => {
    nav.go = (to) => void navigate(to)
  }, [navigate])
  return null
}

it("never carries one app's name or ticks over to another's request", async () => {
  const scopes = ['tracker:read', 'tracker:write', 'board:write']
  mockApi({
    'GET /api/auth/me': ME,
    'POST /api/oauth/request': (init) => {
      const { client_id } = JSON.parse(String(init?.body)) as { client_id: string }
      return { body: { client_name: `App ${client_id}`, redirect_host: 'x.example', loopback: false, scopes } }
    },
  })
  render(
    <MemoryRouter initialEntries={['/oauth/authorize?client_id=one']}>
      <AuthProvider>
        <Grab />
        <ConsentPage />
      </AuthProvider>
    </MemoryRouter>,
  )
  await screen.findByText('App one')
  await userEvent.click(screen.getByRole('checkbox', { name: /Add and update/ }))
  act(() => nav.go('/oauth/authorize?client_id=two'))
  expect(screen.queryByText('App one')).not.toBeInTheDocument()
  await screen.findByText('App two')
  expect(screen.getByRole('checkbox', { name: /Add and update/ })).not.toBeChecked()
})
