/// <reference types="vite/client" />
// The browser tests' files run side by side, and each test empties the tracker
// of the person it signs in as. Two files with one person wipe each other's roles.
const files = import.meta.glob<string>('../../e2e/*.e2e.ts', { query: '?raw', import: 'default', eager: true })

it('gives every file of browser tests its own people', () => {
  const owner = new Map<string, string>()
  const shared: string[] = []
  for (const [file, text] of Object.entries(files)) {
    for (const [, name] of text.matchAll(/(?:\bas: |signIn\w*\([\w.]+, )'([a-z]+)'/g)) {
      if ((owner.get(name) ?? file) !== file) shared.push(`${name}: ${owner.get(name)} and ${file}`)
      owner.set(name, file)
    }
  }
  expect(owner.size).toBeGreaterThan(10)
  expect(shared).toEqual([])
})
