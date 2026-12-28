import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

/** Presses a button of the question that is asked before something for good. */
export async function answer(button: string) {
  await userEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: button }))
}
