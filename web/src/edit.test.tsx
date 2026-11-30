import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AppRoutes } from './App'
import { MemoryRouter } from 'react-router'
import { AuthProvider } from './auth'
import { app, ME, META, mockApi } from './test/mockApi'

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
}

it('saves only what was changed, so a change made elsewhere meanwhile stays', async () => {
  const calls = mockApi({
    'GET /api/meta': META,
    'GET /api/auth/me': ME,
    'GET /api/applications': { items: [], total: 0, next_offset: null },
    'GET /api/applications/a1': { ...app({ tags: ['backend'], notes: 'Old' }), events: [] },
    'PATCH /api/applications/a1': { ...app({ stage: 'applied' }), events: [] },
  })
  renderAt('/applications/a1')
  await userEvent.selectOptions(await screen.findByLabelText('Stage'), 'applied')
  await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
  await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
  // Not applied_on either: sending it would stop the server filling it in.
  expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ stage: 'applied' })
})
