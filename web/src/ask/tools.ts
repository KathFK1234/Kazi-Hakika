import { toolError, type ToolSource } from '@tensorpass/aiconnect'
import type { LinkBook } from './linkBook'

export const ENDPOINT = '/api/assistant/public/mcp'
export const TRACKER_ENDPOINT = '/api/assistant/mcp'

export const NOT_THEIR_LINK =
  "That address wasn't typed by the person or found on the board, so it wasn't opened. Check the ad's text " +
  'without it, or ask them to paste the link themselves.'

export const boardTools = () => ready(siteTools(ENDPOINT))

/** The tracker's too, for the person whose sign-in has this token. `refused`
 *  hears that the server no longer takes it. */
export const trackerTools = (token: string, refused: () => void) =>
  siteTools(TRACKER_ENDPOINT, asPerson(token, refused))

type Send = (url: string | URL, init?: RequestInit) => Promise<Response>
// After a lost connection, in ms. By then a phone is often back on the network.
const TRY_AGAIN_AFTER = [400, 1500]

/**
 * Sends as the site's own pages do, but always with the token of the sign-in
 * the chat began in: if someone else has signed in since, the server refuses it.
 *
 * AI Connect puts a key in each call, and the server makes a change once per
 * key. So asking again here, when the answer was lost, changes nothing twice,
 * and the person hears what became of it instead of "unknown".
 */
export function asPerson(token: string, refused: () => void): Send {
  return async (url, init = {}) => {
    const headers = new Headers(init.headers)
    headers.set('X-CSRF-Token', token)
    const attempt = async () => {
      const response = await fetch(url, { ...init, headers, credentials: 'same-origin' })
      // Read here, so an answer cut off half-way is asked for again too.
      const text = await response.text()
      return new Response(text || null, response)
    }
    for (const wait of TRY_AGAIN_AFTER) {
      try {
        return heard(await attempt())
      } catch (error) {
        if (init.signal?.aborted) throw error
        await new Promise((done) => setTimeout(done, wait))
        init.signal?.throwIfAborted()
      }
    }
    return heard(await attempt())
  }

  function heard(response: Response): Response {
    if (response.status === 401 || response.status === 403) refused()
    return response
  }
}

/** The MCP client loads when the tools are first wanted, not with the page. */
function siteTools(endpoint: string, send?: Send): ToolSource {
  let source: Promise<ToolSource> | null = null
  const connected = () =>
    (source ??= import('@tensorpass/aiconnect/mcp').then(
      // announce: false keeps this address from TensorPass's own connector.
      ({ McpToolSource }) =>
        new McpToolSource(endpoint, 'kazi-hakika-ask', { announce: false, ...(send && { fetch: send }) }),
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

/** `warmUp` gets the tools ready before the first question. */
export type SiteTools = ToolSource & { warmUp?: () => void }

/**
 * The same tools, whose list is read once for the page's life, if wanted ahead
 * of any question. Loading the MCP client and the list would otherwise hold up
 * the first question by over a second, and the list each one after it. After
 * any failure the list is asked for again: the server may have changed.
 */
function ready(tools: ToolSource): SiteTools {
  let list: ReturnType<ToolSource['listTools']> | null = null
  let warmed = false
  // True until a question waits for the list.
  let warming = false

  // Without the signal of the question that asked: stopping one must not take
  // the list from the next. AI Connect itself stops waiting for it at once.
  function listed() {
    if (list) return list
    const asked = tools.listTools()
    list = asked
    asked.catch(() => {
      if (list === asked) list = null
    })
    return asked
  }

  return {
    warmUp() {
      if (warmed) return
      warmed = warming = true
      const done = () => {
        warming = false
      }
      listed().then(done, done) // if it failed, the first question asks again
    },
    async listTools() {
      const early = warming
      warming = false
      try {
        return await listed()
      } catch (error) {
        if (!early) throw error
        return listed()
      }
    },
    async callTool(name, args, options) {
      try {
        return await tools.callTool(name, args, options)
      } catch (error) {
        list = null
        throw error
      }
    },
  }
}

/** The same tools, where a check opens only the links in `book`. */
export function guarded(tools: ToolSource, book: LinkBook): ToolSource {
  return {
    listTools: (options) => tools.listTools(options),
    async callTool(name, args, options) {
      let sent = args
      if (name === 'check_job' && args.url !== undefined && args.url !== null && args.url !== '') {
        const url = typeof args.url === 'string' ? book.known(args.url) : null
        if (url === null) return toolError(NOT_THEIR_LINK)
        sent = { ...args, url }
      }
      const result = await tools.callTool(name, sent, options)
      if (typeof result === 'string') book.readResult(name, sent, result)
      return result
    },
  }
}
