import { boardTools, ENDPOINT, TRACKER_ENDPOINT, trackerTools } from './tools'

const made = vi.hoisted(() => [] as unknown[][])
vi.mock('@tensorpass/aiconnect/mcp', () => ({
  McpToolSource: class {
    constructor(...args: unknown[]) {
      made.push(args)
    }
    listTools = async () => []
  },
}))

it("tells TensorPass's connector about neither chat's address", async () => {
  await boardTools().listTools()
  await trackerTools('t', () => {}).listTools()
  expect(made).toEqual([
    [ENDPOINT, 'kazi-hakika-ask', { announce: false }],
    [TRACKER_ENDPOINT, 'kazi-hakika-ask', { announce: false, fetch: expect.any(Function) }],
  ])
})
