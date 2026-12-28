import { SITE, visit } from './visit.ts'

it('keeps a role in its column, moves it from the list, and leaves the choice in the address', async () => {
  await visit({ viewport: { width: 1280, height: 800 }, as: 'rehema', ai: false }, async ({ page }) => {
    await page.goto(`${SITE}/applications/new`)
    await page.getByLabel('Role title').fill('Data Analyst')
    await page.getByLabel('Company').fill('Acme')
    await page.getByRole('button', { name: 'Add role' }).click()

    // As far from one side of its column as from the other.
    const card = page.locator('.column .card')
    await card.waitFor()
    const [left, right] = await card.evaluate((e) => {
      const [at, column] = [e, e.closest('.column')!].map((x) => x.getBoundingClientRect())
      return [at.left - column.left, column.right - at.right]
    })
    expect(Math.abs(left - right)).toBeLessThan(2)

    await page.getByRole('button', { name: 'List' }).click()
    const row = page.getByRole('region', { name: /^Applied/ }).getByRole('link', { name: 'Data Analyst' })
    await page.getByRole('combobox', { name: 'Move Data Analyst to' }).selectOption('applied')
    await row.waitFor()
    await page.getByRole('group', { name: 'Show' }).getByRole('button', { name: /^Applied/ }).click()
    expect(page.url()).toBe(`${SITE}/applications?stage=applied`)
    await page.reload()
    await row.waitFor()
    expect(await page.getByRole('heading', { name: /^Saved/ }).count()).toBe(0)

    // Home counts it, and its count leads there.
    await page.getByRole('link', { name: 'Home', exact: true }).click()
    await page.getByRole('link', { name: '1 Applied' }).click()
    await row.waitFor()
  })
})
