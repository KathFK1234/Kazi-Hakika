import { toolError, type ToolSource } from '@tensorpass/aiconnect'
import type { LinkBook } from './linkBook'

export const ENDPOINT = '/api/assistant/public/mcp'

export const NOT_THEIR_LINK =
  "That address wasn't typed by the person or found on the board, so it wasn't opened. Check the ad's text " +
  'without it, or ask them to paste the link themselves.'

/** The site's tools. The MCP client loads with the first question, not with the page. */
export function boardTools(): ToolSource {
  let source: Promise<ToolSource> | null = null
  const connected = () =>
    (source ??= import('@tensorpass/aiconnect/mcp').then(
      // announce: false keeps this address from TensorPass's own connector.
      ({ McpToolSource }) => new McpToolSource(ENDPOINT, 'kazi-hakika-ask', { announce: false }),
      (error: unknown) => {
        source = null
        throw error
      },
    ))
  return {
    listTools: async (options) => (await connected()).listTools(options),
    callTool: async (name, args, options) => (await connected()).callTool(name, args, options),
  }
}

// The chat shows a question a moment before its tools run; this waits that moment out.
const WAITS = 20
const WAIT_MS = 50

async function knownAddress(book: LinkBook, address: string): Promise<string | null> {
  for (let i = 0; i < WAITS && book.known(address) === null; i += 1) {
    await new Promise((done) => setTimeout(done, WAIT_MS))
  }
  return book.known(address)
}

/** The same tools, where a check opens only the links in `book`. */
export function guarded(tools: ToolSource, book: LinkBook): ToolSource {
  return {
    listTools: (options) => tools.listTools(options),
    async callTool(name, args, options) {
      let sent = args
      if (name === 'check_job' && args.url !== undefined && args.url !== null && args.url !== '') {
        const url = typeof args.url === 'string' ? await knownAddress(book, args.url) : null
        if (url === null) return toolError(NOT_THEIR_LINK)
        sent = { ...args, url }
      }
      const result = await tools.callTool(name, sent, options)
      if (typeof result === 'string') book.readResult(name, sent, result)
      return result
    },
  }
}
