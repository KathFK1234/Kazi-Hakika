import { defineConfig } from 'vitest/config'

// The chat in a real Chrome, against the site tests/ask_site.py serves (see
// the README, "Ask Kazi Hakika"). `npm test` doesn't run these.
export default defineConfig({
  test: {
    include: ['e2e/**/*.e2e.ts'],
    environment: 'node',
    globals: true,
    testTimeout: 30_000,
    // One browser, a few pages at a time.
    maxConcurrency: 3,
  },
})
