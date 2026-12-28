import { LOCAL_CONNECT_SOURCES } from '@tensorpass/aiconnect/local-connection'
import middleware from '../../../app/middleware.py?raw'

// Every service the package's own code calls from the page.
const code = import.meta.glob<string>('../../node_modules/@tensorpass/aiconnect/dist/webAccounts/*Account.js', {
  query: '?raw',
  import: 'default',
  eager: true,
})

const listed = /ASSISTANT_SOURCES = \(([\s\S]*?)\n\)/.exec(middleware)?.[1] ?? ''

describe("the page policy's list of services (ASSISTANT_SOURCES in app/middleware.py)", () => {
  it('has every service the package calls, and no other', () => {
    const called = Object.values(code).flatMap((text) =>
      [...text.matchAll(/^(?:export )?const \w+ = '(https:\/\/[^/']+)/gm)].map((m) => m[1]),
    )
    const ours = [...listed.matchAll(/"(https:\/\/[^"]+)"/g)].map((m) => m[1])
    expect(new Set(ours)).toEqual(new Set(called))
    expect(ours).toHaveLength(2)
  })

  it("has the ports of the visitor's own phone the package uses, one by one", () => {
    const [from, to] = (/range\((\d+), (\d+)\)/.exec(listed) ?? []).slice(1).map(Number)
    const ours = Array.from({ length: to - from }, (_, i) => `ws://127.0.0.1:${from + i}`)
    expect(ours).toEqual([...LOCAL_CONNECT_SOURCES])
  })
})
