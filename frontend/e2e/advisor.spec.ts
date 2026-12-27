import { expect, test, type Page } from '@playwright/test'

// Runs in the `advisor` project (playwright.config.ts): its own API with LLM_PROVIDER=fake,
// so the chat round trip is real (browser -> API -> tools -> provider) but never calls an LLM.

const allowed = new Map<Page, RegExp>() // per-test console errors that are expected

test.beforeEach(async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (m) => {
    if (m.type() === 'error' && !allowed.get(page)?.test(m.text())) errors.push(m.text())
  })
  ;(page as Page & { errors: string[] }).errors = errors
})
test.afterEach(async ({ page }) => {
  expect((page as Page & { errors: string[] }).errors).toEqual([])
})

// The first report for a team runs the full simulation on a cold server.
const REPORT_TIMEOUT = 90_000

async function openAdvisor(page: Page, path = '/advisor') {
  await page.goto(path)
  await expect(page.getByRole('heading', { name: 'What should I do this week?' })).toBeVisible()
  await expect(page.getByTestId('advisor-report')).toBeVisible({ timeout: REPORT_TIMEOUT })
}

test('advisor shows every section for the default team and switches teams', async ({ page }) => {
  test.setTimeout(3 * REPORT_TIMEOUT)
  await page.goto('/')
  await page.getByRole('link', { name: 'Advisor' }).click()
  await expect(page).toHaveURL(/\/advisor$/)
  await expect(page.getByTestId('advisor-report')).toBeVisible({ timeout: REPORT_TIMEOUT })

  const report = page.getByTestId('advisor-report')
  for (const name of ['Start / Sit', 'Waiver adds', 'IR', 'Trade ideas']) {
    await expect(report.getByRole('heading', { name, exact: false }).first()).toBeVisible()
  }
  for (const tile of ['Playoff odds', 'Title odds', 'Roster']) {
    await expect(report.getByText(tile, { exact: true }).first()).toBeVisible()
  }

  const picker = page.getByRole('combobox', { name: 'Team' })
  const first = await picker.inputValue()
  expect(first).not.toBe('')
  const other = await picker.locator('option').evaluateAll(
    (opts, cur) => (opts as HTMLOptionElement[]).map((o) => o.value).find((v) => v !== cur)!, first)
  await picker.selectOption(other)
  await expect(page).toHaveURL(new RegExp(`team=${other}$`))
  await expect(page.getByTestId('advisor-report')).toBeVisible({ timeout: REPORT_TIMEOUT })
  await expect(picker).toHaveValue(other)

  // The team lives in the URL, so a reload keeps it.
  await page.reload()
  await expect(picker).toHaveValue(other)
  await expect(page.getByTestId('advisor-report')).toBeVisible({ timeout: REPORT_TIMEOUT })
})

test.describe('drafted messages', () => {
  test.use({ permissions: ['clipboard-read', 'clipboard-write'] })

  test('copy button puts the drafted message on the clipboard', async ({ page }) => {
    test.setTimeout(4 * REPORT_TIMEOUT)
    // The demo league has no trade deadline, so it has ideas all season.
    await page.addInitScript((k) => localStorage.setItem(k, JSON.stringify(
      { key: 'demo', name: 'Demo League', platform: 'demo', scoring: 'ppr', myTeamId: '1' })), 'ffproj.league')
    // An eliminated team gets none, so take the first of its teams that has some.
    const messages = page.getByTestId('drafted-message')
    for (const team of ['1', '2', '3', '4']) {
      await openAdvisor(page, `/advisor?team=${team}`)
      if (await messages.count()) break
    }
    test.skip((await messages.count()) === 0, 'no trade ideas for these teams right now')

    const block = messages.first()
    const text = (await block.locator('blockquote').textContent())!.trim()
    expect(text).toMatch(/^Hey .+!/)
    await block.getByRole('button', { name: 'Copy message' }).click()
    await expect(block.getByRole('button', { name: 'Copied' })).toBeVisible()
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(text)
    // Only a copy: nothing on the page offers to send it.
    await expect(page.getByRole('button', { name: /send (trade|offer|message)/i })).toHaveCount(0)
  })
})

test('chat answers a suggestion and a follow-up through the fake provider', async ({ page }) => {
  test.setTimeout(2 * REPORT_TIMEOUT)
  await openAdvisor(page)
  const chat = page.getByRole('complementary', { name: 'Ask the Advisor' })

  await chat.getByRole('button', { name: 'Who should I start this week?' }).click()
  await expect(chat.getByTestId('chat-user')).toHaveText('Who should I start this week?')
  const replies = chat.getByTestId('chat-reply')
  await expect(replies.first()).toContainText('[fake advisor]', { timeout: REPORT_TIMEOUT })
  await expect(replies.first()).toContainText('Checked: get_recommendations')

  await chat.getByRole('textbox', { name: 'Message the Advisor' }).fill('What are my playoff odds?')
  await chat.getByRole('button', { name: 'Send' }).click()
  await expect(replies).toHaveCount(2)
  await expect(replies.nth(1)).toContainText(/playoffs \d+%/)
  await expect(replies.nth(1)).toContainText('Checked: get_playoff_odds')
  await expect(chat.getByRole('button', { name: 'Send' })).toBeDisabled() // input cleared
})

test('chat shows the busy message when the LLM is rate limited', async ({ page }) => {
  test.setTimeout(2 * REPORT_TIMEOUT)
  allowed.set(page, /status of 429/)
  await page.route('**/api/advisor/chat', (route) => route.fulfill({
    status: 429,
    headers: { 'Retry-After': '60' },
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Advisor is busy, try again in a minute.' }),
  }))
  await openAdvisor(page)
  const chat = page.getByRole('complementary', { name: 'Ask the Advisor' })
  await chat.getByRole('button', { name: 'Any trade ideas?' }).click()
  await expect(chat.getByTestId('chat-reply')).toHaveText('Error: Advisor is busy, try again in a minute.')
  // The report itself is unaffected.
  await expect(page.getByTestId('advisor-report')).toBeVisible()
})
