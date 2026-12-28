import { SITE, visit } from './visit.ts'

const WIDE = { viewport: { width: 1280, height: 800 } }
/** What moves by itself, not with the scrolling. */
const moving = () =>
  document.getAnimations().filter((a) => a.timeline instanceof DocumentTimeline && a.playState === 'running').length

it('keeps still for people who ask for less motion', async () => {
  await visit({ ...WIDE, reducedMotion: 'reduce', as: 'gakii', ai: false }, async ({ page }) => {
    for (const path of ['/', '/applications', '/board']) {
      await page.goto(SITE + path)
      await page.getByRole('heading', { level: 1 }).waitFor()
      expect(await page.evaluate(() => document.getAnimations().length)).toBe(0)
      await page.getByRole('button', { name: 'Side menu' }).click()
      await page.getByRole('button', { name: /^Switch to / }).click()
      expect(await page.evaluate(() => document.getAnimations().length)).toBe(0)
    }
  })
})

it('comes to rest: nothing on the front page moves for long by itself', async () => {
  await visit({ ...WIDE, ai: false }, async ({ page }) => {
    await page.goto(SITE)
    await page.getByRole('heading', { level: 1 }).waitFor()
    await page.waitForTimeout(1200)
    expect(await page.evaluate(moving)).toBe(0)
    // What is further down is there without being scrolled to.
    expect(await page.getByRole('heading', { name: 'Only you see it' }).evaluate((h) => getComputedStyle(h).opacity)).toBe('1')
  })
})

it('shows that it is loading only after a moment, and then in the same place', async () => {
  let answer = () => {}
  const held = new Promise<void>((done) => (answer = done))
  await visit({ ...WIDE, ai: false }, async ({ page }) => {
    await page.route('**/api/board?**', async (route) => {
      await held
      await route.continue()
    })
    // Looked at in the page as it appears: from here, a busy computer is too late.
    await page.addInitScript(() => {
      new MutationObserver((_, watch) => {
        const waiting = document.querySelector('.waiting')
        if (!waiting) return
        watch.disconnect()
        document.documentElement.dataset.atFirst = getComputedStyle(waiting).opacity
      }).observe(document, { childList: true, subtree: true })
    })
    await page.goto(`${SITE}/board`)
    const waiting = page.locator('.waiting')
    await waiting.waitFor({ state: 'attached' })
    expect(await page.evaluate(() => document.documentElement.dataset.atFirst)).toBe('0')
    await page.waitForFunction(() => getComputedStyle(document.querySelector('.waiting')!).opacity === '1')
    answer()
    await page.getByRole('heading', { name: 'Data Analyst' }).waitFor()
    expect(await waiting.count()).toBe(0)
  })
})

it('waits a moment before the loading mark too', async () => {
  let answer = () => {}
  const held = new Promise<void>((done) => (answer = done))
  await visit({ ...WIDE, as: 'gakii', ai: false }, async ({ page }) => {
    await page.route('**/api/meta', async (route) => {
      await held
      await route.continue()
    })
    // An address that may belong to a part not yet known to be on.
    await page.goto(`${SITE}/somewhere`)
    const mark = page.locator('main > .loading')
    await mark.waitFor({ state: 'attached' })
    expect(await mark.evaluate((e) => getComputedStyle(e).animationDelay)).toBe('0.3s')
    answer()
    await page.getByRole('heading', { name: 'Page not found' }).waitFor()
  })
})

it('slides the page long enough to be seen when the side menu folds', async () => {
  await visit({ ...WIDE, as: 'gakii', ai: false }, async ({ page }) => {
    await page.goto(`${SITE}/applications`)
    await page.getByRole('heading', { level: 1 }).waitFor()
    const durations = await page.evaluate(() => {
      document.querySelector<HTMLElement>('.pane-fold')?.click()
      return new Promise((done) =>
        requestAnimationFrame(() =>
          done([
            document.getElementById('main')?.getAnimations().map((a) => a.effect?.getTiming().duration),
            getComputedStyle(document.documentElement).overflowX,
          ]),
        ),
      )
    })
    // Clipped only meanwhile: no scrollbar comes and goes.
    expect(durations).toEqual([[220], 'clip'])
    await page.waitForTimeout(400)
    expect(await page.evaluate(() => getComputedStyle(document.documentElement).overflowX)).toBe('visible')
  })
})
