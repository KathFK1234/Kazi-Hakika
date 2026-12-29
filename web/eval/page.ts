// Asks one question in the real page, in a real Chrome: our instructions, our
// tools, the guards and the approval card are the ones a visitor gets. Only the
// AI is ours to choose, and it stays outside the page.
import type { Browser, BrowserContext, Page } from 'playwright-core'
import type { Chat, Model, Reply } from './models.ts'
import { TRACKED, type Question, type Role } from './questions.ts'
import type { Outcome } from './score.ts'

const PASSWORD = 'correct horse battery' // pragma: allowlist secret
const LONGEST_MS = 180_000

/** Stands where AI Wallet would. Runs in the page, so it uses nothing of ours. */
function wallet() {
  const link = { connected: true, providerName: 'Evaluation', model: 'evaluation' }
  const ask = (window as unknown as { askModel: (chat: unknown) => Promise<Reply> }).askModel
  const value = {
    isAIWallet: true,
    host: 'extension',
    onLink: () => () => undefined,
    async request(method: string, params: unknown, onEvent?: (event: object) => void) {
      if (method !== 'chat') return link
      const { content, toolCalls, cut } = await ask(params)
      onEvent?.({ kind: 'start', ...link })
      if (content) onEvent?.({ kind: 'text', delta: content })
      const calls = toolCalls?.length ? toolCalls : undefined
      return {
        message: { role: 'assistant', content, ...(calls && { toolCalls: calls }) },
        finishReason: calls ? 'toolCalls' : cut ? 'length' : 'stop',
        model: link.model,
      }
    },
  }
  Object.defineProperty(window, 'aiwallet', { value })
}

/** Someone signed in, for the chat on the tracker. */
export async function signedIn(browser: Browser, site: string, handle: string): Promise<BrowserContext> {
  const tab = await browser.newContext()
  const answer = await tab.request.post(`${site}/api/auth/login`, {
    data: { email: `${handle}@example.com`, password: PASSWORD },
    headers: { origin: site },
  })
  if (!answer.ok()) throw new Error(`Signing in as ${handle} answered ${answer.status()}`)
  return tab
}

async function rolesOf(tab: BrowserContext, site: string): Promise<Role[]> {
  const { items } = (await (await tab.request.get(`${site}/api/applications`)).json()) as { items: { id: string }[] }
  return Promise.all(items.map(async ({ id }) => (await (await tab.request.get(`${site}/api/applications/${id}`)).json()) as Role))
}

/** The same three roles before every question. */
async function setTracker(tab: BrowserContext, site: string): Promise<Role[]> {
  const { csrf_token } = (await (await tab.request.get(`${site}/api/auth/me`)).json()) as { csrf_token: string }
  const headers = { origin: site, 'x-csrf-token': csrf_token }
  for (const { id } of await rolesOf(tab, site)) await tab.request.delete(`${site}/api/applications/${id}`, { headers })
  for (const role of TRACKED) {
    const made = await tab.request.post(`${site}/api/applications`, { data: role, headers })
    if (made.status() !== 201) throw new Error(`Adding ${role.company_name} answered ${made.status()}`)
  }
  return rolesOf(tab, site)
}

/** `said`: the AI's last words as it wrote them. The page may have kept them back. */
export type Asked = Outcome & { characters: number; requests: number; said: string }

export async function askInPage(tab: BrowserContext, site: string, question: Question, model: Model): Promise<Asked> {
  const tracker = question.on === 'tracker'
  const before = tracker ? await setTracker(tab, site) : []
  const calls: Asked['calls'] = []
  let [characters, requests, waiting] = [0, 0, 0]
  let failed: unknown
  let said = ''
  const page = await tab.newPage()
  try {
    // Nothing but this site: the model is reached from here, not from the page.
    await page.route((url) => url.origin !== new URL(site).origin, (route) => route.abort())
    await page.exposeFunction('askModel', async (chat: Chat) => {
      waiting += 1
      requests += 1
      characters += JSON.stringify([chat.messages, chat.tools]).length
      try {
        const reply = await model(chat)
        calls.push(...(reply.toolCalls ?? []))
        said = reply.content
        return reply
      } catch (error) {
        failed = error
        throw error
      } finally {
        waiting -= 1
      }
    })
    await page.addInitScript(wallet)
    await page.goto(`${site}${tracker ? '/ask/tracker' : '/ask'}`)
    await page.getByRole('textbox').fill(question.ask)
    await page.getByRole('button', { name: 'Send' }).click()
    await ended(page, question.decline ? 'Decline' : 'Approve', () => waiting > 0 || failed !== undefined, () => failed)
    const answer = await page.locator('.aic-turn').last().locator('.aic-answer').allInnerTexts()
    return { calls, answer: answer.join('\n'), before, after: tracker ? await rolesOf(tab, site) : [], characters, requests, said }
  } finally {
    await page.close()
  }
}

/** Presses the button on every card, until the answer has ended. */
async function ended(page: Page, press: string, busy: () => boolean, failure: () => unknown) {
  const button = page.getByRole('button', { name: press, exact: true })
  const working = page.locator('.aic-log[aria-busy="true"]').or(page.getByRole('button', { name: 'Stop' })).first()
  const until = Date.now() + LONGEST_MS
  let quiet = 0
  while (quiet < 5) {
    if (failure()) throw failure()
    if (Date.now() > until) throw new Error('No answer in time')
    if (await button.isVisible()) {
      await button.click()
      quiet = 0
    } else quiet = busy() || (await working.isVisible()) ? 0 : quiet + 1
    await page.waitForTimeout(100)
  }
}
