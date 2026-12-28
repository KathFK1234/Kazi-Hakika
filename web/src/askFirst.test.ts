import { fireEvent, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import { askFirst } from './askFirst'

const ask = () => askFirst({ title: 'Delete this post?', text: 'It goes from the board.', yes: 'Delete' })
const dialog = () => screen.getByRole('alertdialog', { name: 'Delete this post?', description: 'It goes from the board.' })

it('says yes only when yes is pressed', async () => {
  const asked = ask()
  dialog()
  await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
  expect(await asked).toBe(true)
  expect(screen.queryByRole('alertdialog')).toBeNull()
})

it.each([
  ['Cancel', () => userEvent.click(screen.getByRole('button', { name: 'Cancel' }))],
  ['a press beside it', () => fireEvent.click(dialog())],
  ['going back', () => fireEvent.popState(window)],
  // What the browser does on Escape.
  ['Escape', () => (dialog() as HTMLDialogElement).close()],
])('takes %s as no, and is gone', async (_, act) => {
  const asked = ask()
  await act()
  expect(await asked).toBe(false)
  expect(screen.queryByRole('alertdialog')).toBeNull()
})

it('stays open on a press inside it, and shows names as text', async () => {
  const asked = askFirst({ title: 'Disconnect <b>App</b>?', yes: 'Disconnect' })
  const heading = screen.getByRole('heading', { name: 'Disconnect <b>App</b>?' })
  await userEvent.click(heading)
  expect(heading).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Disconnect' }))
  expect(await asked).toBe(true)
})
