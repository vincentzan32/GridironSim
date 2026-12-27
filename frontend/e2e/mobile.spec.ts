import { expect, test, type Page } from '@playwright/test'

// The site on a phone: the `mobile` project runs this file as a Pixel 7 (412 x 839, touch),
// against the production build (see playwright.config.ts).

type TestPage = Page & { errors: string[] }

test.beforeEach(async ({ page }) => {
  const p = page as TestPage
  p.errors = []
  page.on('pageerror', (e) => p.errors.push(e.message))
  page.on('console', (m) => {
    if (m.type() === 'error' && !m.text().includes('status of 404')) p.errors.push(m.text())
  })
})
test.afterEach(async ({ page }) => {
  expect((page as TestPage).errors).toEqual([])
})

/** Two players with a projection this week (for pages that need ids). */
async function twoPlayers(page: Page): Promise<[string, string]> {
  const res = await page.request.get('/api/projections?position=WR&limit=2')
  const rows = (await res.json()) as { player_id: string }[]
  return [rows[0].player_id, rows[1].player_id]
}

async function expectNoSidewaysScroll(page: Page, what: string) {
  const { scroll, width } = await page.evaluate(() => ({
    scroll: document.documentElement.scrollWidth, width: window.innerWidth,
  }))
  expect(scroll, `${what} is wider than the screen`).toBeLessThanOrEqual(width)
}

test('every page fits the screen: nothing scrolls sideways', async ({ page }) => {
  test.setTimeout(120_000)
  const [a, b] = await twoPlayers(page)
  const pages: [string, () => Promise<void>][] = [
    ['/', () => expect(page.locator('table tbody tr').first()).toBeVisible()],
    [`/player/${a}`, () => expect(page.getByRole('heading', { name: 'Game log' })).toBeVisible()],
    [`/start-sit?a=${a}&b=${b}`, () => expect(page.getByRole('heading', { name: 'Outcome ranges' })).toBeVisible()],
    ['/trade', () => expect(page.getByText('Team A')).toBeVisible()],
    ['/matchups', () => expect(page.getByTestId('matchup').first()).toBeVisible({ timeout: 45_000 })],
    ['/playoffs', () => expect(page.locator('table tbody tr').first()).toBeVisible({ timeout: 45_000 })],
    ['/playoffs/review', () => expect(page.getByText('How this works')).toBeVisible({ timeout: 45_000 })],
    ['/accuracy', () => expect(page.getByText('How this works')).toBeVisible()],
    ['/draft', async () => {
      await page.getByRole('button', { name: 'Start drafting' }).click()
      await expect(page.getByTestId('advice').first()).toBeVisible()
    }],
    ['/advisor', () => expect(page.getByTestId('advisor-report')).toBeVisible({ timeout: 60_000 })],
  ]
  for (const [path, ready] of pages) {
    await page.goto(path)
    await ready()
    await expectNoSidewaysScroll(page, path)
  }
})

test('the menu button lists the pages and closes after picking one', async ({ page }) => {
  await page.goto('/')
  const button = page.getByRole('button', { name: 'Menu' })
  const menu = page.getByRole('navigation', { name: 'Pages' })
  await expect(menu).toHaveCount(0) // the desktop row of links is hidden on a phone
  await button.click()
  await expect(button).toHaveAttribute('aria-expanded', 'true')
  await expect(menu.getByRole('link')).toHaveCount(9)
  await menu.getByRole('link', { name: 'Playoffs' }).click()
  await expect(page).toHaveURL(/\/playoffs$/)
  await expect(page.getByRole('heading', { name: 'Playoff odds' })).toBeVisible()
  await expect(menu).toHaveCount(0)

  await button.click()
  await expect(menu).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(menu).toHaveCount(0)
})

test('projections show every player\'s points and manager without scrolling sideways', async ({ page }) => {
  await page.goto('/')
  const row = page.locator('table tbody tr').first()
  await expect(row).toBeVisible()
  const points = row.locator('td').nth(2) // #, player, points: the rest is hidden on a phone
  await expect(points).toHaveText(/^\d+\.\d/)
  const box = (await points.boundingBox())!
  expect(box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width)
  await expect(row.locator('td').nth(1).getByTestId('owner-tag')).toBeVisible() // under the name
})

test('tapping a chart shows its numbers, inside the screen', async ({ page }) => {
  const [a] = await twoPlayers(page)
  await page.goto(`/player/${a}`)
  await page.getByRole('img', { name: /^Week \d+: mean/ }).first().tap()
  const tip = page.locator('.tooltip')
  await expect(tip).toContainText('80% range')
  const box = (await tip.boundingBox())!
  expect(box.x).toBeGreaterThanOrEqual(0)
  expect(box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width)
})

test('form fields use 16px text, so iOS Safari does not zoom in on them', async ({ page }) => {
  for (const [path, ready] of [['/', 'table tbody tr'], ['/player', 'input']] as const) {
    await page.goto(path)
    await expect(page.locator(ready).first()).toBeVisible()
    const sizes = await page.locator('input:not([type=checkbox]), select, textarea').evaluateAll((els) =>
      els.filter((e) => (e as HTMLElement).offsetParent !== null)
        .map((e) => parseFloat(getComputedStyle(e).fontSize)))
    expect(sizes.length, path).toBeGreaterThan(0)
    for (const s of sizes) expect(s, path).toBeGreaterThanOrEqual(16)
  }
})

test('the Advisor has a shortcut to the chat under its long report', async ({ page }) => {
  await page.goto('/advisor')
  await expect(page.getByTestId('advisor-report')).toBeVisible({ timeout: 60_000 })
  const chat = page.getByRole('complementary', { name: 'Ask the Advisor' })
  await expect(chat).not.toBeInViewport()
  await page.getByRole('button', { name: /Ask the Advisor/ }).click()
  await expect(chat).toBeInViewport()
})
