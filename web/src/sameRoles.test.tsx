import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { vi } from 'vitest'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { ME, META, mockApi } from './test/mockApi'

it('lists two roles with one title and one deadline, without a clash', async () => {
  const said = vi.spyOn(console, 'error').mockImplementation(() => {})
  const item = { role_title: 'Analyst', stage: 'saved', deadline: '2026-12-03' }
  mockApi({
    'GET /api/meta': META,
    'GET /api/auth/me': ME,
    'GET /api/account/digest-preview': {
      will_send: true,
      reasons: [],
      items: [{ ...item, company_name: 'Acme' }, { ...item, company_name: 'Tausi' }, { ...item, company_name: 'Tausi' }],
      more: false,
    },
  })
  render(
    <MemoryRouter initialEntries={['/settings/reminders']}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
  expect(await screen.findAllByText(/Analyst at/)).toHaveLength(3)
  expect(said.mock.calls.filter((c) => String(c[0]).includes('same key'))).toEqual([])
})
