type Question = {
  title: string
  /** What follows from yes, when the title doesn't say it all. */
  text?: string
  yes: string
  no?: string
}

/** Asks before something that can't be undone. In the middle of the window,
 *  over everything; Escape, a press beside it and "no" all leave things as they
 *  are. The browser gives the focus back to where it was. */
export function askFirst({ title, text, yes, no = 'Cancel' }: Question): Promise<boolean> {
  const dialog = document.createElement('dialog')
  dialog.className = 'ask'
  dialog.setAttribute('role', 'alertdialog')
  const box = document.createElement('div')
  const heading = document.createElement('h2')
  heading.id = 'ask-title'
  heading.textContent = title
  dialog.setAttribute('aria-labelledby', heading.id)
  box.append(heading)
  if (text) {
    const more = document.createElement('p')
    more.id = 'ask-text'
    more.textContent = text
    dialog.setAttribute('aria-describedby', more.id)
    box.append(more)
  }
  const buttons = document.createElement('div')
  buttons.className = 'form-actions'
  for (const [label, value] of [[no, ''], [yes, 'yes']]) {
    const button = document.createElement('button')
    button.type = 'button'
    button.textContent = label
    if (value) button.className = 'danger'
    button.addEventListener('click', () => dialog.close(value))
    buttons.append(button)
  }
  box.append(buttons)
  dialog.append(box)
  document.body.append(dialog)
  return new Promise((resolve) => {
    // Going back leaves the page the question is about.
    const left = () => dialog.close('')
    window.addEventListener('popstate', left)
    dialog.addEventListener('click', (event) => {
      if (event.target === dialog) dialog.close('')
    })
    // Escape closes it too, with nothing said.
    dialog.addEventListener('close', () => {
      window.removeEventListener('popstate', left)
      dialog.remove()
      resolve(dialog.returnValue === 'yes')
    })
    dialog.showModal()
  })
}
