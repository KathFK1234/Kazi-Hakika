import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { answer } from './test/answer'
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

const signedOut = () => ({ status: 401, body: { detail: 'Please sign in.' } })

afterEach(() => {
  localStorage.clear()
  delete document.documentElement.dataset.theme
})

describe('sign-up', () => {
  it('shows "check your email" after signing up', async () => {
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': signedOut,
      'POST /api/auth/signup': () => ({ status: 202, body: { detail: 'Check your email to finish signing up.' } }),
    })
    renderAt('/signup')
    await userEvent.type(await screen.findByLabelText('Email'), 'amina@example.com')
    // The handle is chosen after confirming the email, never at sign-up.
    expect(screen.queryByLabelText('Handle')).not.toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Password'), 'correct horse battery')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByRole('heading', { name: 'Check your email' })).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/api/auth/signup')?.body).toEqual({
      email: 'amina@example.com',
      password: 'correct horse battery',
    })
  })

  it('shows the API validation message', async () => {
    mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': signedOut,
      'POST /api/auth/signup': () => ({
        status: 422,
        body: { detail: [{ loc: ['body', 'password'], msg: "Value error, Password can't be only spaces." }] },
      }),
    })
    renderAt('/signup')
    await userEvent.type(await screen.findByLabelText('Email'), 'a@example.com')
    await userEvent.type(screen.getByLabelText('Password'), '            ')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    // Shown under the password field, which is marked invalid and focused.
    const password = screen.getByLabelText('Password')
    await waitFor(() => expect(password).toHaveAttribute('aria-invalid', 'true'))
    expect(password).toHaveAccessibleDescription(/Password can't be only spaces\./)
    expect(password).toHaveFocus()
    expect(screen.queryByText(/password:/)).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})

describe('password reset', () => {
  it('requests a reset link', async () => {
    mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': signedOut,
      'POST /api/auth/password-reset/request': () => ({
        status: 202,
        body: { detail: 'If that email has an account, a reset link is on its way.' },
      }),
    })
    renderAt('/forgot-password')
    await userEvent.type(await screen.findByLabelText('Email'), 'a@example.com')
    await userEvent.click(screen.getByRole('button', { name: 'Send reset link' }))
    expect(await screen.findByRole('status')).toHaveTextContent('a reset link is on its way')
  })

  it('sets a new password with the token from the fragment, then signs in', async () => {
    window.history.replaceState(null, '', '/reset-password#token=resettokenresettokenresettoken')
    let signedIn = false
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': () => (signedIn ? { body: ME } : signedOut()),
      'POST /api/auth/password-reset/confirm': () => {
        signedIn = true
        return { body: { detail: 'Password changed.' } }
      },
      'GET /api/applications': { items: [], total: 0, next_offset: null },
    })
    renderAt('/reset-password')
    await userEvent.type(await screen.findByLabelText('New password'), 'a brand new passphrase')
    await userEvent.click(screen.getByRole('button', { name: 'Save password' }))
    expect(await screen.findByRole('heading', { name: /^Good (morning|afternoon|evening)/ })).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/api/auth/password-reset/confirm')?.body).toEqual({
      token: 'resettokenresettokenresettoken',
      password: 'a brand new passphrase',
    })
    await waitFor(() => expect(window.location.hash).toBe(''))
  })

  it('explains a link without a token', async () => {
    window.history.replaceState(null, '', '/reset-password')
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': signedOut })
    renderAt('/reset-password')
    expect(await screen.findByRole('alert')).toHaveTextContent('This link is incomplete')
  })
})

describe('editing an application', () => {
  const detail = {
    ...app({ id: 'a1', role_title: 'Data Analyst', stage: 'applied', notes: 'Met them at a meetup' }),
    events: [
      { from_stage: null, to_stage: 'saved', at: '2026-11-01T08:00:00Z' },
      { from_stage: 'saved', to_stage: 'applied', at: '2026-11-03T08:00:00Z' },
    ],
  }

  it('loads details and history, and saves changes', async () => {
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': ME,
      'GET /api/applications/a1': detail,
      'PATCH /api/applications/a1': detail,
      'GET /api/applications': { items: [], total: 0, next_offset: null },
    })
    renderAt('/applications/a1')
    expect(await screen.findByDisplayValue('Data Analyst')).toBeInTheDocument()
    const history = screen.getByRole('region', { name: 'Stage history' })
    expect(within(history).getByText(/Saved → Applied/)).toBeInTheDocument()
    await userEvent.clear(screen.getByLabelText('Notes'))
    await userEvent.type(screen.getByLabelText('Notes'), 'Interview on Friday')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await screen.findByRole('heading', { name: 'My applications' })
    expect(calls.find((c) => c.method === 'PATCH')?.body).toMatchObject({ notes: 'Interview on Friday' })
  })

  it('asks before deleting and does nothing if cancelled', async () => {
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': ME,
      'GET /api/applications/a1': detail,
      'DELETE /api/applications/a1': () => ({ status: 204 }),
      'GET /api/applications': { items: [], total: 0, next_offset: null },
    })
    renderAt('/applications/a1')
    await userEvent.click(await screen.findByRole('button', { name: 'Delete' }))
    await answer('Cancel')
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
    await answer('Delete')
    await screen.findByRole('heading', { name: 'My applications' })
    expect(calls.some((c) => c.method === 'DELETE')).toBe(true)
    expect(screen.queryByRole('alertdialog')).toBeNull()
  })

  it('shows not found for a missing application', async () => {
    mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': ME,
      'GET /api/applications/zz': () => ({ status: 404, body: { detail: 'Application not found.' } }),
    })
    renderAt('/applications/zz')
    expect(await screen.findByRole('alert')).toHaveTextContent('Application not found.')
  })
})

async function saveHandle(handle: string) {
  const field = screen.getByLabelText('Choose your handle')
  await userEvent.clear(field)
  await userEvent.type(field, handle)
  await userEvent.click(screen.getByRole('button', { name: 'Save handle' }))
  await userEvent.click(await screen.findByRole('button', { name: 'Yes, save it' }))
}

describe('account', () => {
  it('chooses the handle once the email is confirmed', async () => {
    let me = { ...ME, handle: 'new-0123456789', handle_chosen: false }
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': () => ({ body: me }),
      'GET /api/account/digest-preview': { will_send: false, reasons: [], items: [] },
      'PUT /api/account/handle': (init) => {
        const { handle } = JSON.parse(String(init?.body))
        if (handle === 'taken') return { status: 409, body: { detail: 'That handle is taken.' } }
        me = { ...me, handle, handle_chosen: true }
        return { body: { handle } }
      },
    })
    renderAt('/settings')
    expect(await screen.findByText('Not chosen yet')).toBeInTheDocument()
    expect(screen.queryByText('new-0123456789')).not.toBeInTheDocument()
    const field = screen.getByLabelText('Choose your handle')
    // Read out with the field, before anything is saved.
    expect(field).toHaveAccessibleDescription(/is permanent.*Everyone sees it.*bad record.*full name.*3 to 30 letters/)
    await saveHandle('taken')
    expect(await screen.findByRole('alert')).toHaveTextContent('That handle is taken.')
    await saveHandle('amina')
    // On the page, and as the name of the way to the profile.
    expect(await screen.findAllByText('amina')).toHaveLength(2)
    expect(screen.queryByLabelText('Choose your handle')).not.toBeInTheDocument()
    // Said where focus lands, as the form it was in has gone.
    await waitFor(() => expect(screen.getByText('Your handle is amina.')).toHaveFocus())
    expect(calls.filter((c) => c.method === 'PUT').map((c) => c.body)).toEqual([{ handle: 'taken' }, { handle: 'amina' }])
  })

  it('shows the saved handle even when reloading the account hiccups', async () => {
    let saved = false
    mockApi({
      'GET /api/meta': META,
      // Once the handle is saved, the reload fails (no signal, a restart).
      'GET /api/auth/me': () => (saved ? { status: 502 } : { body: { ...ME, handle: 'new-0123456789', handle_chosen: false } }),
      'GET /api/account/digest-preview': { will_send: false, reasons: [], items: [] },
      'PUT /api/account/handle': () => {
        saved = true
        return { body: { handle: 'amina' } }
      },
    })
    renderAt('/settings')
    await screen.findByLabelText('Choose your handle')
    await saveHandle('amina')
    await waitFor(() => expect(screen.getByText('Your handle is amina.')).toHaveFocus())
    expect(screen.queryByLabelText('Choose your handle')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Saving…' })).not.toBeInTheDocument()
    expect(screen.getByText('amina')).toBeInTheDocument()
    // The delete form asks for the new handle, which is what the server checks.
    await userEvent.click(screen.getByRole('link', { name: 'Apps and data' }))
    expect(screen.getByLabelText('Type your handle (amina) to confirm')).toBeInTheDocument()
    expect(screen.queryByText('Your handle is amina.')).not.toBeInTheDocument()
  })

  it('shows the exact handle once more, and saves nothing until it is confirmed', async () => {
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': { ...ME, handle: 'new-0123456789', handle_chosen: false },
      'GET /api/account/digest-preview': { will_send: false, reasons: [], items: [] },
      'PUT /api/account/handle': { handle: 'amina_k' },
    })
    renderAt('/settings')
    await userEvent.type(await screen.findByLabelText('Choose your handle'), 'a b{Enter}')
    expect(await screen.findByText('Handle: 3 to 30 letters, numbers, - or _.')).toBeInTheDocument()

    await userEvent.clear(screen.getByLabelText('Choose your handle'))
    await userEvent.type(screen.getByLabelText('Choose your handle'), ' Amina_J{Enter}')
    // As it will be kept: small letters, no spaces around it.
    const question = await screen.findByText(/for good\?/)
    expect(question).toHaveTextContent('Save amina_j as your handle for good?')
    expect(question).toHaveFocus()
    await userEvent.click(screen.getByRole('button', { name: 'Go back' }))
    const field = screen.getByLabelText('Choose your handle')
    expect(field).toHaveFocus()
    expect(field).toHaveValue(' Amina_J')
    expect(calls.filter((c) => c.method === 'PUT')).toEqual([])

    await saveHandle('Amina_K')
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT').map((c) => c.body)).toEqual([{ handle: 'amina_k' }]))
  })

  it('offers no handle form before the email is confirmed', async () => {
    mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': { ...ME, handle: 'new-0123456789', handle_chosen: false, email_verified: false },
      'GET /api/account/digest-preview': { will_send: false, reasons: [], items: [] },
    })
    renderAt('/settings')
    expect(await screen.findByText(/once your email is confirmed/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Choose your handle')).not.toBeInTheDocument()
  })

  it('turns reminders off', async () => {
    let optIn = true
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': () => ({ body: { ...ME, reminder_opt_in: optIn } }),
      'GET /api/account/digest-preview': { will_send: false, reasons: ['Reminders are turned off in Settings.'], items: [] },
      'PATCH /api/account/settings': (init) => {
        optIn = JSON.parse(String(init?.body)).reminder_opt_in
        return { body: { reminder_opt_in: optIn } }
      },
    })
    renderAt('/settings/reminders')
    const box = await screen.findByRole('checkbox', { name: /Email me one digest/ })
    expect(box).toBeChecked()
    await userEvent.click(box)
    await waitFor(() => expect(box).not.toBeChecked())
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ reminder_opt_in: false })
  })

  it('shows the unconfirmed banner and resends the link', async () => {
    mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': { ...ME, email_verified: false },
      'GET /api/account/digest-preview': { will_send: false, reasons: [], items: [] },
      'POST /api/auth/resend-verification': () => ({ status: 202, body: { detail: 'Check your email.' } }),
    })
    renderAt('/settings')
    expect(await screen.findByText(/Confirm your email to get deadline reminders/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Send a new confirmation link' }))
    expect(await screen.findByText('Check your email.')).toBeInTheDocument()
  })

  it('signs out', async () => {
    let signedIn = true
    const calls = mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': () => (signedIn ? { body: ME } : signedOut()),
      'GET /api/applications': { items: [], total: 0, next_offset: null },
      'POST /api/auth/logout': () => {
        signedIn = false
        return { status: 204 }
      },
    })
    renderAt('/profile')
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/api/auth/logout')?.headers['X-CSRF-Token']).toBe('csrf-123')
  })

  it.each([
    [null, /Resend, a service based in the United States/],
    ['resend', /Resend, a service based in the United States/],
    ['brevo', /Brevo, a service based in France \(EU\)/],
    ['brevo', /Brevo also keeps copies of the emails\. It counts how often.*not to link those counts to you/],
  ])('names the email provider in use on the privacy notice (%s)', async (email, said) => {
    mockApi({ 'GET /api/meta': { ...META, features: { dira: false, connector: false, email } }, 'GET /api/auth/me': signedOut })
    renderAt('/privacy')
    expect(await screen.findByText(said)).toBeInTheDocument()
    if (email === 'brevo') expect(screen.queryByText(/Resend/)).toBeNull()
  })

  it('has a privacy notice linked from the footer, open to everyone', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': signedOut })
    renderAt('/signup')
    expect(await screen.findByRole('link', { name: 'What we store' })).toHaveAttribute('href', '/privacy')
    await userEvent.click(screen.getByRole('link', { name: 'Your data' }))
    expect(await screen.findByRole('heading', { name: 'Your data, in plain words' })).toBeInTheDocument()
    expect(screen.getByText(/Brevo, a service based in France \(EU\), sends our emails/)).toBeInTheDocument()
    expect(screen.getByText(/run by Katheu Kilonzo/)).toBeInTheDocument()
    expect(screen.getByText(/Amsterdam, the Netherlands/)).toBeInTheDocument()
    expect(screen.getByText(/outside Kenya/)).toBeInTheDocument()
    expect(screen.getByText(/one cookie that keeps you signed in/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'fkatheukilonzo@gmail.com' })).toHaveAttribute(
      'href',
      'mailto:fkatheukilonzo@gmail.com',
    )
  })

  it('shows signed-out visitors what Kazi Hakika is, with ways in', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': signedOut })
    renderAt('/')
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Track every role. Spot the fakes.' }),
    ).toBeInTheDocument()
    // Set by an effect, which may run just after the heading appears.
    await waitFor(() => expect(document.title).toBe('Job application tracker · Kazi Hakika'))
    for (const link of screen.getAllByRole('link', { name: 'Create a free account' })) {
      expect(link).toHaveAttribute('href', '/signup')
    }
    const account = screen.getByRole('navigation', { name: 'Main' })
    expect(within(account).getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/login')
    expect(within(account).getByRole('link', { name: 'Check a job' })).toHaveAttribute('href', '/check')
    expect(within(account).getByRole('link', { name: 'Board' })).toHaveAttribute('href', '/board')
    expect(within(account).queryByRole('link', { name: 'Applications' })).not.toBeInTheDocument()
    // What a visitor needs before trusting us with anything, on the first screen.
    const opening = within(screen.getByRole('region', { name: /Track every role/ }))
    expect(opening.getByText(/No CV. No phone number. We never apply for you./)).toBeInTheDocument()
    expect(opening.getByText(/A free job tracker/)).toBeInTheDocument()
    expect(opening.getByRole('link', { name: 'How we handle your data' })).toHaveAttribute('href', '/privacy')
    expect(opening.getByRole('link', { name: 'Check a job ad' })).toHaveAttribute('href', '/check')
    expect(screen.getByText('What is coming next?')).toBeInTheDocument()
    expect(screen.getByText('Being built now; not available yet.')).toBeInTheDocument()

    await userEvent.click(within(account).getByRole('link', { name: 'Create account' }))
    expect(await screen.findByRole('heading', { name: 'Create your account' })).toBeInTheDocument()
  })

  it('lets password managers save the email, not the handle, as the login', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': signedOut })
    renderAt('/signup')
    expect(await screen.findByLabelText('Email')).toHaveAttribute('autocomplete', 'username')
    expect(screen.queryByLabelText(/Handle/)).not.toBeInTheDocument()
    expect(screen.getByLabelText(/Password/)).toHaveAttribute('autocomplete', 'new-password')
    await userEvent.click(within(screen.getByRole('main')).getByRole('link', { name: 'Sign in' }))
    expect(await screen.findByLabelText('Email')).toHaveAttribute('autocomplete', 'username')
    expect(screen.getByLabelText('Password')).toHaveAttribute('autocomplete', 'current-password')
  })

  it('offers a light/dark choice in the header, signed in or not', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': signedOut })
    renderAt('/login')
    // Nothing is kept until someone presses it.
    const theme = await screen.findByRole('button', { name: 'Switch to dark' })
    expect(localStorage.getItem('kh-theme')).toBeNull()
    await userEvent.click(theme)
    expect(document.documentElement.dataset.theme).toBe('dark')
    expect(localStorage.getItem('kh-theme')).toBe('dark')
    await userEvent.click(screen.getByRole('button', { name: 'Switch to light' }))
    expect(document.documentElement.dataset.theme).toBe('light')
    expect(theme).toHaveFocus()
  })

  it('goes back to following the device in Settings', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME })
    renderAt('/settings')
    const colours = within(await screen.findByRole('group', { name: 'Colours' }))
    expect(colours.getByRole('button', { name: 'Follow this device' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByRole('button', { name: 'Switch to dark' }))
    expect(colours.getByRole('button', { name: 'Dark' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(colours.getByRole('button', { name: 'Follow this device' }))
    expect(document.documentElement.dataset.theme).toBeUndefined()
    expect(localStorage.getItem('kh-theme')).toBeNull()
  })

  it('titles each page and moves focus to the new page on navigation', async () => {
    mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': ME,
      'GET /api/applications': { items: [], total: 0, next_offset: null },
      'GET /api/account/digest-preview': { will_send: false, reasons: [], items: [] },
    })
    renderAt('/profile')
    await screen.findByRole('heading', { name: ME.handle })
    // The title is set just after the page is drawn.
    await waitFor(() => expect(document.title).toBe('Profile · Kazi Hakika'))
    expect(screen.getByRole('link', { name: 'Skip to content' })).toHaveAttribute('href', '#main')
    await userEvent.click(screen.getByRole('link', { name: 'Settings' }))
    await screen.findByRole('heading', { name: 'Settings' })
    await waitFor(() => expect(document.title).toBe('Settings · Kazi Hakika'))
    await waitFor(() => expect(screen.getByRole('main')).toHaveFocus())
  })

  it('shows a not-found page for unknown routes', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME })
    renderAt('/no/such/page')
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
    expect(await screen.findByRole('link', { name: 'Go to the home page' })).toHaveAttribute('href', '/')
  })

  it('points signed-out visitors on a not-found page to the home page', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': signedOut })
    renderAt('/no/such/page')
    expect(await screen.findByRole('link', { name: 'Go to the home page' })).toHaveAttribute('href', '/')
  })
})
