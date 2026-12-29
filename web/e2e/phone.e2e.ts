// What a phone needs of every page: fields an iPhone doesn't zoom in on, links a
// thumb can hit, room for very large text, and nothing under the notch.
import { chromium, type Browser, type Page } from 'playwright-core'
import { PHONE, SITE, signIn } from './visit.ts'

const VISITOR = ['/', '/signup', '/login', '/forgot-password', '/reset-password?token=x', '/board', '/check', '/ask', '/privacy', '/connect']
const MEMBER = ['/', '/applications', '/applications/new', '/board/new', '/board/mine', '/check', '/ask', '/profile', '/settings', '/settings/data']
const SMALLEST = { ...PHONE, viewport: { width: 320, height: 568 } }

let browser: Browser | undefined
beforeAll(async () => {
  browser = await chromium.launch({ channel: 'chrome', timeout: 90_000 })
}, 100_000)
afterAll(() => browser?.close())

/** Opens each page on the smallest phone and gathers what `faults` finds there. */
async function onEach(paths: string[], as: string | undefined, faults: (page: Page) => Promise<string[]>) {
  const tab = await browser!.newContext(SMALLEST)
  const found: string[] = []
  try {
    await tab.route((url) => url.origin !== SITE, (route) => route.abort())
    if (as) {
      await signIn(tab.request, as)
      const { csrf_token } = (await (await tab.request.get(`${SITE}/api/auth/me`)).json()) as { csrf_token: string }
      for (const stage of ['saved', 'rejected']) {
        const answer = await tab.request.post(`${SITE}/api/applications`, {
          data: { role_title: 'Data Analyst', company_name: 'Twiga Foods', stage },
          headers: { origin: SITE, 'x-csrf-token': csrf_token },
        })
        expect(answer.ok()).toBe(true)
      }
    }
    const page = await tab.newPage()
    for (const path of paths) {
      await page.goto(`${SITE}${path}`)
      await page.getByRole('heading', { level: 1 }).first().waitFor()
      await page.locator('[aria-busy="true"]').first().waitFor({ state: 'detached' })
      for (const fault of await faults(page)) found.push(`${path}: ${fault}`)
    }
  } finally {
    await tab.close()
  }
  return found
}

const smallThings = (page: Page) =>
  page.evaluate(() => {
    const seen = (e: Element) => e.checkVisibility() && e.getBoundingClientRect().width > 1
    const fields = [...document.querySelectorAll('input:not([type=checkbox], [type=radio], [type=file]), select, textarea')]
    const alone = [...document.querySelectorAll<HTMLElement>(':is(p, dt) > a:only-child')].filter(
      (a) => a.innerText.trim() === a.parentElement!.innerText.trim(),
    )
    // And others with nothing but their own line to be hit on.
    const places = [...document.querySelectorAll('nav.places a, .hero-promise a, button.link')]
    return [
      ...fields
        .filter((e) => seen(e) && parseFloat(getComputedStyle(e).fontSize) < 16)
        .map((e) => `an iPhone zooms in on ${e.id || e.tagName}`),
      ...[...alone, ...places]
        .filter((e) => seen(e) && Math.min(e.getBoundingClientRect().width, e.getBoundingClientRect().height) < 43.5)
        .map((e) => `too small for a thumb: ${e.textContent}`),
    ]
  })

const tooWide = (page: Page) =>
  page.evaluate(() => {
    document.documentElement.style.fontSize = '200%'
    const { scrollWidth, clientWidth } = document.documentElement
    return scrollWidth > clientWidth ? [`${scrollWidth - clientWidth}px too wide`] : []
  })

// The pages of each kind of person on their own: a slow machine has time for ten.
describe.each([
  ['a visitor', VISITOR, undefined],
  ['a member', MEMBER, 'yusuf'],
])('every page of %s', (_, paths, as) => {
  it('has fields and links of a size for phones', async () => {
    expect(await onEach(paths, as, smallThings)).toEqual([])
  })

  it('never scrolls sideways with text twice as large', async () => {
    expect(await onEach(paths, as, tooWide)).toEqual([])
  })
})

it('keeps what was written without a connection, and saves it once there is one', async () => {
  const tab = await browser!.newContext(SMALLEST)
  try {
    await signIn(tab.request, 'yusuf')
    const page = await tab.newPage()
    await page.goto(`${SITE}/applications/new`)
    await page.getByLabel('Role title').fill('Written in a tunnel')
    await page.getByLabel('Company').fill('Tunnel Ltd')
    await tab.setOffline(true)
    const save = page.getByRole('button', { name: 'Add role' })
    await save.tap()
    await page.getByText("The server didn't answer. Check your connection, then try again.").waitFor()
    await tab.setOffline(false)
    await save.tap()
    await page.getByRole('link', { name: 'Written in a tunnel' }).first().waitFor()
  } finally {
    await tab.close()
  }
})

it.each([
  ['upright', { width: 390, height: 844 }, { top: 0, bottom: 34, left: 0, right: 0 }],
  ['sideways', { width: 844, height: 390 }, { top: 0, bottom: 21, left: 47, right: 47 }],
])('keeps clear of the notch and the home bar, held %s', async (_, viewport, insets) => {
  const tab = await browser!.newContext({ ...PHONE, viewport })
  try {
    const page = await tab.newPage()
    await page.goto(`${SITE}/check`)
    await page.getByRole('heading', { level: 1 }).waitFor()
    // Without this a phone never tells the page about its notch.
    expect(await page.locator('meta[name=viewport]').getAttribute('content')).toContain('viewport-fit=cover')
    await (await tab.newCDPSession(page)).send('Emulation.setSafeAreaInsetsOverride', { insets })
    await expect
      .poll(() =>
        page.evaluate(({ left, right, bottom }) => {
          const fixed = getComputedStyle(document.querySelector('nav.places')!).position === 'fixed'
          return [...document.querySelectorAll('.brand, h1, main button, main textarea, nav.places a')]
            .filter((e) => {
              const r = e.getBoundingClientRect()
              const under = fixed && e.closest('nav.places') && r.bottom > innerHeight - bottom
              return r.width > 1 && (r.left < left || r.right > innerWidth - right || under)
            })
            .map((e) => e.textContent)
        }, insets),
      )
      .toEqual([])
  } finally {
    await tab.close()
  }
})
