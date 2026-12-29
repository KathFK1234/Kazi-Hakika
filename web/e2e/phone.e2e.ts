// What a phone needs of every page: fields an iPhone doesn't zoom in on, links a
// thumb can hit, room for very large text, and nothing under the notch.
import { chromium, type Browser, type BrowserContext, type Page } from 'playwright-core'
import { emptyTracker, PHONE, SITE, signIn } from './visit.ts'

type Person = 'visitor' | 'new' | 'with roles'
// Each kind of person on their own: a slow machine has time for ten pages.
const PAGES: [string, Person, string[]][] = [
  ['a visitor', 'visitor', ['/', '/signup', '/login', '/forgot-password', '/reset-password?token=x', '/board', '/check', '/ask', '/privacy', '/connect']],
  [
    'someone with roles',
    'with roles',
    ['/', '/applications', '/applications?stage=saved', '/applications/new', '/applications/:id', '/board', '/board/new', '/check', '/ask'],
  ],
  // Nothing of their own yet, so what they see is the invitations to start.
  [
    'someone new',
    'new',
    ['/', '/applications', '/applications?stage=saved', '/board?q=nothing-like-it', '/board/mine', '/profile', '/settings', '/settings/data'],
  ],
]
const SMALLEST = { ...PHONE, viewport: { width: 320, height: 568 } }

let browser: Browser | undefined
beforeAll(async () => {
  browser = await chromium.launch({ channel: 'chrome', timeout: 90_000 })
}, 100_000)
afterAll(() => browser?.close())

/** One that is over, and one due tomorrow with its ad: gives the id of that one. */
async function twoRoles(request: Page['request']) {
  const { csrf_token } = (await (await request.get(`${SITE}/api/auth/me`)).json()) as { csrf_token: string }
  const role = { role_title: 'Nurse', company_name: 'Afya', job_url: 'https://jobs.afya.example/1' }
  const deadline = new Date(Date.now() + 86_400_000).toISOString().slice(0, 10)
  let id = ''
  for (const more of [{ stage: 'rejected' }, { stage: 'saved', deadline }]) {
    const answer = await request.post(`${SITE}/api/applications`, {
      data: { ...role, ...more },
      headers: { origin: SITE, 'x-csrf-token': csrf_token },
    })
    expect(answer.ok()).toBe(true)
    id = ((await answer.json()) as { id: string }).id
  }
  return id
}

/** Opens each page on the smallest phone and gathers what `faults` finds there. */
async function onEach(paths: string[], person: Person, faults: (page: Page) => Promise<string[]>, before?: (tab: BrowserContext) => Promise<void>) {
  const tab = await browser!.newContext(SMALLEST)
  const found: string[] = []
  try {
    await tab.route((url) => url.origin !== SITE, (route) => route.abort())
    if (person !== 'visitor') {
      await signIn(tab.request, 'yusuf')
      await emptyTracker(tab.request)
    }
    const id = person === 'with roles' ? await twoRoles(tab.request) : ''
    await before?.(tab)
    const page = await tab.newPage()
    for (const path of paths) {
      await page.goto(`${SITE}${path.replace(':id', id)}`)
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
    const inSentence = (e: Element) =>
      getComputedStyle(e).display === 'inline' &&
      [...e.parentElement!.childNodes].some((n) => n.nodeType === Node.TEXT_NODE && n.textContent!.trim())
    // What a tap really reaches: a box can be tall enough and still lie under the next line.
    const reached = (e: Element) => {
      e.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' })
      const { left, top, width, height } = e.getBoundingClientRect()
      return [[0, 0], [0, -21], [0, 21], [-21, 0], [21, 0]].every(([x, y]) => {
        const at = document.elementFromPoint(left + width / 2 + x, top + height / 2 + y)
        return at !== null && (e.contains(at) || at.closest('label')?.control === e)
      })
    }
    return [
      ...fields
        .filter((e) => seen(e) && parseFloat(getComputedStyle(e).fontSize) < 16)
        .map((e) => `an iPhone zooms in on ${e.id || e.tagName}`),
      ...[...document.querySelectorAll('a[href]:not(.skip-link), button:enabled, summary, select')]
        .filter((e) => seen(e) && !inSentence(e) && !reached(e))
        .map((e) => `too small for a thumb: ${e.textContent}`),
      // Beside a title, a button without an edge looks like loose text.
      ...[...document.querySelectorAll('.toolbar .button')]
        .filter((e) => seen(e) && getComputedStyle(e).borderTopColor === 'rgba(0, 0, 0, 0)')
        .map((e) => `no edge around ${e.textContent}`),
    ]
  })

const crowded = (page: Page) =>
  page.evaluate(() => {
    document.documentElement.style.fontSize = '200%'
    const { scrollWidth, clientWidth } = document.documentElement
    // Eight letters or so have to be in sight while they are typed.
    const typedIn = [...document.querySelectorAll('input:not([type=checkbox], [type=radio], [type=file]), textarea')]
    return [
      ...(scrollWidth > clientWidth ? [`${scrollWidth - clientWidth}px too wide`] : []),
      ...typedIn
        .filter((e) => e.checkVisibility() && e.clientWidth < 4 * parseFloat(getComputedStyle(e).fontSize))
        .map((e) => `no room to type in ${e.id}`),
    ]
  })

/** What people wrote, as one word longer than a line. */
async function longWords(tab: BrowserContext) {
  const written = /"(title|role_title|company_name|location|posted_by)":"[^"]*"/g
  await tab.route(/\/api\/(board|applications)/, async (route) => {
    const answer = await route.fetch()
    await route.fulfill({ response: answer, body: (await answer.text()).replace(written, `"$1":"${'Verwaltung'.repeat(6)}"`) })
  })
}

describe.each(PAGES)('every page of %s', (_, person, paths) => {
  it('has fields and links of a size for phones', async () => {
    expect(await onEach(paths, person, smallThings)).toEqual([])
  })

  it('has room for long words and text twice as large', async () => {
    expect(await onEach(paths, person, crowded, longWords)).toEqual([])
  })
})

// Only a real browser drops the focus from a button that gets disabled.
it('keeps the focus on a button while it waits, and after a refusal', async () => {
  const tab = await browser!.newContext(SMALLEST)
  try {
    const page = await tab.newPage()
    let answer = () => {}
    const asked = new Promise<void>((tell) => {
      void page.route('**/api/auth/login', async (route) => {
        tell()
        await new Promise<void>((go) => (answer = go))
        await route.fulfill({ status: 401, json: { detail: 'Wrong email or password.' } })
      })
    })
    await page.goto(`${SITE}/login`)
    await page.getByLabel('Email').fill('yusuf@example.com')
    await page.getByLabel('Password', { exact: true }).fill('not this one') // pragma: allowlist secret
    const focused = () => page.evaluate(() => document.activeElement?.textContent)
    await page.getByRole('button', { name: 'Sign in' }).focus()
    await page.keyboard.press('Enter')
    await asked
    await page.getByRole('button', { name: 'Signing in…', disabled: true }).waitFor()
    expect(await focused()).toBe('Signing in…')
    answer()
    await page.getByText('Wrong email or password.').waitFor()
    expect(await focused()).toBe('Sign in')
  } finally {
    await tab.close()
  }
})

it('stays where it is when a post far down is deleted', async () => {
  const tab = await browser!.newContext(SMALLEST)
  try {
    await signIn(tab.request, 'yusuf')
    const page = await tab.newPage()
    const checks = [{ id: 'link', label: 'Link', result: 'pass', detail: 'It works.' }]
    const items = Array.from({ length: 9 }, (_, i) => ({ id: `p${i}`, title: `Post ${i}`, company_name: 'Acme', status: 'verified', checks, mine: true }))
    await page.route('**/api/board/mine*', (route) => route.fulfill({ json: { items, total: 9, next_offset: null } }))
    await page.route('**/api/board/p7', (route) => route.fulfill({ status: 204 }))
    await page.goto(`${SITE}/board/mine`)
    const post = page.getByRole('article', { name: 'Post 7' })
    await post.getByRole('button', { name: 'Delete post' }).tap()
    const before = await page.evaluate(() => scrollY)
    await page.getByRole('alertdialog').getByRole('button', { name: 'Delete' }).tap()
    await post.waitFor({ state: 'detached' })
    await page.waitForFunction(() => document.activeElement?.textContent === 'My posts')
    expect(before).toBeGreaterThan(600)
    // No further than the page itself got shorter.
    expect(before - (await page.evaluate(() => scrollY))).toBeLessThan(300)
  } finally {
    await tab.close()
  }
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

const HOME_BAR = { insets: { top: 47, bottom: 34, left: 0, right: 0 } }

it('never leaves what has the focus under the bar at the bottom', async () => {
  const tab = await browser!.newContext(SMALLEST)
  try {
    const page = await tab.newPage()
    await (await tab.newCDPSession(page)).send('Emulation.setSafeAreaInsetsOverride', HOME_BAR)
    await page.goto(`${SITE}/board`)
    await page.locator('.role-card').first().waitFor()
    const [looked, under] = await page.evaluate(() => {
      document.documentElement.style.scrollBehavior = 'auto'
      const controls = [...document.querySelectorAll<HTMLElement>('main :is(a, button, summary, input)')].filter((e) => e.checkVisibility())
      const bar = document.querySelector('nav.places')!.getBoundingClientRect().top
      return [
        controls.length,
        controls
          .filter((e) => {
            e.focus()
            return e.getBoundingClientRect().bottom > bar
          })
          .map((e) => e.textContent),
      ] as const
    })
    expect(looked).toBeGreaterThan(8)
    expect(under).toEqual([])
  } finally {
    await tab.close()
  }
})

it('keeps a question clear of the notch and the home bar with text twice as large', async () => {
  const tab = await browser!.newContext(SMALLEST)
  try {
    await signIn(tab.request, 'yusuf')
    await emptyTracker(tab.request)
    const page = await tab.newPage()
    await (await tab.newCDPSession(page)).send('Emulation.setSafeAreaInsetsOverride', HOME_BAR)
    await page.goto(`${SITE}/applications/${await twoRoles(tab.request)}`)
    await page.getByRole('button', { name: 'Delete', exact: true }).tap()
    await page.evaluate(() => (document.documentElement.style.fontSize = '200%'))
    const dialog = page.getByRole('alertdialog')
    // Where it settles, not where it comes in from.
    await dialog.evaluate((e) => Promise.all(e.getAnimations({ subtree: true }).map((a) => a.finished)))
    const { y, height } = (await dialog.boundingBox())!
    expect(height).toBeGreaterThan(300)
    expect(y).toBeGreaterThanOrEqual(HOME_BAR.insets.top)
    expect(y + height).toBeLessThanOrEqual(SMALLEST.viewport.height - HOME_BAR.insets.bottom)
  } finally {
    await tab.close()
  }
})

it.each([undefined, 'yusuf'])('never breaks a word in the bottom bar with text twice as large (%s)', async (who) => {
  const tab = await browser!.newContext(SMALLEST)
  try {
    if (who) await signIn(tab.request, who)
    const page = await tab.newPage()
    await page.goto(`${SITE}/board`)
    await page.locator('.places a').first().waitFor()
    await page.evaluate(() => (document.documentElement.style.fontSize = '200%'))
    const broken = await page.locator('.places').evaluate((bar) => {
      const found: string[] = []
      const texts = document.createTreeWalker(bar, NodeFilter.SHOW_TEXT)
      for (let text = texts.nextNode(); text; text = texts.nextNode())
        for (const word of (text.textContent ?? '').matchAll(/\S+/g)) {
          const range = document.createRange()
          range.setStart(text, word.index)
          range.setEnd(text, word.index + word[0].length)
          if (range.getClientRects().length > 1) found.push(word[0])
        }
      return found
    })
    expect(broken).toEqual([])
  } finally {
    await tab.close()
  }
})
