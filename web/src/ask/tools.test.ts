import type { ToolDefinition } from '@tensorpass/aiconnect'
import { boardTools, ENDPOINT, TRACKER_ENDPOINT, trackerTools } from './tools'

const TOOLS = [{ name: 'search_board' }] as ToolDefinition[]
const server = vi.hoisted(() => ({
  made: [] as unknown[][],
  list: vi.fn<(asked: unknown[]) => Promise<unknown>>(),
  call: vi.fn<() => Promise<string>>(),
}))
vi.mock('@tensorpass/aiconnect/mcp', () => ({
  McpToolSource: class {
    constructor(...args: unknown[]) {
      server.made.push(args)
    }
    listTools = (...asked: unknown[]) => server.list(asked)
    callTool = () => server.call()
  },
}))

beforeEach(() => {
  server.made.length = 0
  server.list.mockReset().mockResolvedValue(TOOLS)
  server.call.mockReset().mockResolvedValue('{}')
})

it("tells TensorPass's connector about neither chat's address", async () => {
  await boardTools().listTools()
  await trackerTools('t', () => {}).listTools()
  expect(server.made).toEqual([
    [ENDPOINT, 'kazi-hakika-ask', { announce: false }],
    [TRACKER_ENDPOINT, 'kazi-hakika-ask', { announce: false, fetch: expect.any(Function) }],
  ])
})

describe('the list of tools', () => {
  it('is read once, however often it is warmed up or asked for', async () => {
    const tools = boardTools()
    tools.warmUp?.()
    tools.warmUp?.()
    expect(await Promise.all([tools.listTools(), tools.listTools()])).toEqual([TOOLS, TOOLS])
    tools.warmUp?.()
    await tools.listTools()
    expect([server.list.mock.calls.length, server.made.length]).toEqual([1, 1])
  })

  it('is not taken from the next question when one is stopped', async () => {
    const stop = new AbortController()
    const tools = boardTools()
    const first = tools.listTools({ signal: stop.signal })
    stop.abort()
    await first
    await tools.listTools()
    expect(server.list).toHaveBeenCalledTimes(1)
    expect(server.list.mock.calls[0][0]).toEqual([undefined]) // no signal
  })

  it('is asked for again after a warm-up that failed, without a word', async () => {
    server.list.mockRejectedValueOnce(new Error('offline'))
    const tools = boardTools()
    tools.warmUp?.()
    await vi.waitFor(() => expect(server.list).toHaveBeenCalledTimes(1))
    await new Promise((done) => setTimeout(done))
    tools.warmUp?.() // once is enough: the question asks
    expect(server.list).toHaveBeenCalledTimes(1)
    expect(await tools.listTools()).toEqual(TOOLS)
  })

  it('is asked for again when the warm-up fails while a question waits for it', async () => {
    server.list.mockRejectedValueOnce(new Error('offline'))
    const tools = boardTools()
    tools.warmUp?.()
    expect(await tools.listTools()).toEqual(TOOLS)
    expect(server.list).toHaveBeenCalledTimes(2)
  })

  it("tells the question when it can't be read, and is asked for by the next", async () => {
    server.list.mockRejectedValueOnce(new Error('offline'))
    const tools = boardTools()
    await expect(tools.listTools()).rejects.toThrow('offline')
    expect(await tools.listTools()).toEqual(TOOLS)
  })

  it('is forgotten when a tool fails, as after a sign-in that was refused or a new version', async () => {
    const tools = boardTools()
    await tools.listTools()
    server.call.mockRejectedValueOnce(new Error('401'))
    await expect(tools.callTool('search_board', {})).rejects.toThrow('401')
    await tools.listTools()
    expect(server.list).toHaveBeenCalledTimes(2)
    expect(server.made).toHaveLength(1)
  })

  it("of the tracker is read for each question, as before", async () => {
    const tools = trackerTools('t', () => {})
    expect(tools).not.toHaveProperty('warmUp')
    await tools.listTools()
    await tools.listTools()
    expect(server.list).toHaveBeenCalledTimes(2)
  })
})
