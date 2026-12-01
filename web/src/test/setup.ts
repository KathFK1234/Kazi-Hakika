import '@testing-library/jest-dom/vitest'
import { cleanup, configure } from '@testing-library/react'
import { afterEach } from 'vitest'

afterEach(() => cleanup())

// find* and waitFor give up after 1 s by default: too soon on a busy machine.
configure({ asyncUtilTimeout: 8000 })
