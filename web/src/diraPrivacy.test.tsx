import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { ME, META, mockApi } from './test/mockApi'

it.each([[true], [false]])('says who can see a check-in (connector %s)', async (connector) => {
  mockApi({
    'GET /api/meta': { ...META, features: { dira: true, connector } },
    'GET /api/auth/me': ME,
    'GET /api/dira/checkin': { last_checkin_on: null, checked_in_today: false, roles_since: [{ id: 'a', role_title: 'SRE' }] },
  })
  render(
    <MemoryRouter initialEntries={['/dira/checkin']}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
  const lead = await screen.findByText(/Only you can see this/)
  expect(lead.textContent?.includes('any AI app you have allowed')).toBe(connector)
  expect(screen.getByRole('region', { name: 'Roles in your tracker' })).toHaveTextContent('SRE')
})
