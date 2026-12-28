import { visit } from './visit.ts'

const WIDE = { viewport: { width: 1280, height: 800 } }
const PLACES = ['Applications', 'Board', 'Check a job', 'Settings']

it('folds the side menu to icons that keep their names, and stays folded', async () => {
  await visit({ ...WIDE, as: 'fatuma', ai: false }, async ({ page }) => {
    const fold = page.getByRole('button', { name: 'Side menu' })
    const width = () => page.locator('.pane').evaluate((pane) => pane.getBoundingClientRect().width)
    expect(await width()).toBeGreaterThan(200)
    await fold.click()
    await page.waitForFunction(() => document.querySelector('.pane')!.getBoundingClientRect().width < 90)

    // By role: what CSS hides from a screen reader isn't found this way.
    const check = async () => {
      expect(await fold.getAttribute('aria-expanded')).toBe('false')
      for (const name of PLACES) expect(await page.getByRole('link', { name, exact: true }).first().isVisible()).toBe(true)
      expect(await page.getByRole('button', { name: 'Sign out' }).isVisible()).toBe(true)
      expect(await page.getByRole('combobox', { name: 'Colour theme' }).isVisible()).toBe(true)
    }
    await check()

    const label = page.locator('.pane .places a[href="/board"] .label')
    const shown = () => label.evaluate((e) => getComputedStyle(e).opacity)
    expect(await shown()).toBe('0')
    await page.locator('.pane .places a[href="/board"]').hover()
    expect(await shown()).toBe('1')
    await page.keyboard.press('Escape')

    await page.reload()
    await fold.waitFor()
    expect(await width()).toBeLessThan(90)
    await check()
  })
})
