import { createHash } from 'node:crypto'
import type { BrowserContext } from 'playwright-core'

const GATEWAY = 'https://plan.tensorpass.app/_plan/free/'
const cors = {
  'access-control-allow-origin': '*',
  'access-control-allow-headers': '*',
  'access-control-expose-headers': 'x-tensorpass-free-left',
}

/** A stand-in for TensorPass's free answers. Nothing here reaches TensorPass:
 *  every request to it is answered by this function. AI Connect offers a driven
 *  browser no free answers, so this one doesn't say it is driven. With `search`,
 *  the AI looks on the board first, and the answer itself waits for `search`. */
export async function freeAnswers(tab: BrowserContext, { left = 2, search }: { left?: number; search?: Promise<void> } = {}) {
  await tab.addInitScript(() => {
    Object.defineProperty(navigator, 'webdriver', { value: false })
    Object.defineProperty(navigator, 'userAgent', { value: navigator.userAgent.replace('Headless', '') })
    Object.defineProperty(navigator, 'userAgentData', { value: undefined })
  })
  await tab.route(`${GATEWAY}**`, async (route) => {
    const request = route.request()
    if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    if (request.url().endsWith('/challenge')) {
      const challenge = createHash('sha256').update('salt3').digest('hex')
      return route.fulfill({ json: { algorithm: 'SHA-256', salt: 'salt', challenge, maxNumber: 10, signature: 's', left: left + 1 }, headers: cors })
    }
    if (request.url().endsWith('/pass')) {
      return route.fulfill({ json: { pass: 'pass-1', expiresAt: Date.now() + 900_000, left: left + 1 }, headers: cors })
    }
    const { messages } = request.postDataJSON() as { messages: { role: string }[] }
    const looks = search !== undefined && messages.at(-1)?.role !== 'tool'
    if (search && !looks) await search
    const call = { index: 0, id: 'call-1', type: 'function', function: { name: 'search_board', arguments: '{}' } }
    const chunk = JSON.stringify({
      choices: [looks ? { index: 0, delta: { tool_calls: [call] }, finish_reason: 'tool_calls' } : { index: 0, delta: { content: 'A free answer.' }, finish_reason: 'stop' }],
    })
    return route.fulfill({
      body: `data: ${chunk}\n\ndata: [DONE]\n\n`,
      headers: { ...cors, 'content-type': 'text/event-stream', 'x-tensorpass-free-left': String(left) },
    })
  })
}
