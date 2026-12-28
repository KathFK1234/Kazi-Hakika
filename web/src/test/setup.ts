import '@testing-library/jest-dom/vitest'
import { cleanup, configure } from '@testing-library/react'
import { afterEach } from 'vitest'

afterEach(() => cleanup())

// find* and waitFor give up after 1 s by default: too soon on a busy machine.
configure({ asyncUtilTimeout: 8000 })

// jsdom lays nothing out, so nothing ever changes size.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
}

// jsdom has <dialog> but not what opens and closes it.
HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
  this.setAttribute('open', '')
  this.querySelector('button')?.focus()
}
HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement, value?: string) {
  if (value !== undefined) this.returnValue = value
  this.removeAttribute('open')
  this.dispatchEvent(new Event('close'))
}
