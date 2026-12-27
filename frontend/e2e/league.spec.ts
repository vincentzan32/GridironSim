import { expect, test, type Page, type Route } from '@playwright/test'

// Switching and connecting leagues. Sleeper and ESPN are mocked at the /api boundary
// (page.route), so these tests never depend on, or send anything to, a real platform.
// The demo league is served by the real API.

test.beforeEach(async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (m) => {
    // 403/404 are the expected answers for a private or missing league.
    if (m.type() === 'error' && !/status of 40[34]/.test(m.text())) errors.push(m.text())
  })
  ;(page as Page & { errors: string[] }).errors = errors
})
test.afterEach(async ({ page }) => {
  expect((page as Page & { errors: string[] }).errors).toEqual([])
})

const LEAGUE = '123456789012345678'
const switcher = (page: Page) => page.getByTestId('league-switcher')
const dialog = (page: Page) => page.getByRole('dialog')

/** Answer /api/league/owners?league=<key> with `body` (status 200 unless given). */
async function mockOwners(page: Page, key: string, body: object, status = 200) {
  await page.route(
    (url) => url.pathname.endsWith('/league/owners') && url.searchParams.get('league') === key,
    (route: Route) => route.fulfill({ status, json: body }))
}

const mockLeague = {
  league: 'Mock League', key: `sleeper:${LEAGUE}`, platform: 'sleeper', scoring_format: 'half',
  my_team_id: '1', owners: {},
  teams: [{ team_id: '1', name: 'Alpha', owner: 'someone', owner_id: 'u1' },
    { team_id: '2', name: 'Bravo', owner: 'tester', owner_id: 'u9' }],
}

test('switch to the demo league and back; the choice persists', async ({ page }) => {
  await page.goto('/')
  await expect(switcher(page)).not.toContainText('Loading')
  const site = (await switcher(page).textContent())!.trim()

  await switcher(page).click()
  await dialog(page).getByRole('button', { name: 'Try it' }).click()
  await expect(dialog(page)).toBeHidden()
  await expect(switcher(page)).toContainText('Demo League')
  // The leaderboard is labelled with the demo league's managers now, and you're team 1.
  const tags = page.locator('table tbody tr').getByTestId('owner-tag')
  await expect(tags.first()).toBeVisible()
  await page.getByRole('combobox', { name: 'Show players' }).selectOption('mine')
  await expect.poll(async () => new Set(await tags.allTextContents())).toEqual(new Set(['You']))

  await page.reload()
  await expect(switcher(page)).toContainText('Demo League')
  // The Advisor opens your team. Its report (20,000 simulated seasons) is covered by
  // advisor.spec.ts, so answer it with a stub here instead of loading the dev API.
  await page.route((url) => /\/advisor\/\d+$/.test(url.pathname),
    (route) => route.fulfill({ status: 404, json: { detail: 'stubbed in this test' } }))
  await page.goto('/advisor')
  await expect(page.getByRole('combobox', { name: 'Team' })).toHaveValue('1')

  await switcher(page).click()
  await dialog(page).getByRole('listitem').filter({ hasText: "This site's league" })
    .getByRole('button', { name: 'Switch' }).click()
  await expect(switcher(page)).toHaveText(site)
  // Demo stays in the recent list for one-click switching.
  await switcher(page).click()
  await expect(dialog(page).getByRole('listitem').filter({ hasText: 'Demo League' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(dialog(page)).toBeHidden()
})

test('connect a Sleeper league by username: your team is found, projections switch format', async ({ page }) => {
  await page.route('**/api/connect/sleeper/**', (route) => route.fulfill({
    json: {
      user: { user_id: 'u9', display_name: 'tester' }, season: 2026,
      leagues: [{ key: `sleeper:${LEAGUE}`, league_id: LEAGUE, name: 'Mock League', season: 2026,
        teams: 2, status: 'in_season', scoring_format: 'half' }],
    },
  }))
  await mockOwners(page, `sleeper:${LEAGUE}`, mockLeague)
  await page.goto('/')
  await switcher(page).click()
  await dialog(page).getByRole('textbox', { name: 'Sleeper username or league ID' }).fill('tester')
  await dialog(page).getByRole('button', { name: 'Find' }).click()
  await dialog(page).getByRole('list', { name: 'Your leagues' }).getByRole('button', { name: 'Choose' }).click()

  const preview = dialog(page).getByTestId('league-preview')
  await expect(preview).toContainText('Mock League')
  await expect(preview).toContainText('Half PPR')
  // Matched by Sleeper user id, not by guessing.
  await expect(preview.getByRole('combobox', { name: 'Which team is yours?' })).toHaveValue('2')

  const halfPpr = page.waitForRequest((r) => r.url().includes('/projections') && r.url().includes('scoring=half'))
  await preview.getByRole('button', { name: 'Use this league' }).click()
  await halfPpr
  await expect(switcher(page)).toContainText('Mock League')
  await expect(page.getByText('Projected half-PPR points')).toBeVisible()
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('ffproj.league')!))).toEqual({
    key: `sleeper:${LEAGUE}`, name: 'Mock League', platform: 'sleeper', scoring: 'half', myTeamId: '2',
  })
})

test('a league with its own scoring rules gets projections that count them', async ({ page }) => {
  const scoring = 'ppr~pass_td:2'
  await mockOwners(page, `sleeper:${LEAGUE}`, { ...mockLeague, scoring_format: scoring })
  await page.addInitScript(([key, s]) => localStorage.setItem('ffproj.league', JSON.stringify(
    { key, name: 'Mock League', platform: 'sleeper', scoring: s, myTeamId: '1' })), [`sleeper:${LEAGUE}`, scoring])
  await page.goto('/')
  await expect(page.getByText('Projected custom-scoring points')).toBeVisible()
  await page.getByRole('tab', { name: 'QB', exact: true }).click()
  const top = page.locator('table tbody tr').first()
  await expect(top).toContainText('QB')
  const get = async (s: string) => ((await (await page.request.get('/api/projections',
    { params: { position: 'QB', limit: 1, scoring: s } })).json()) as { mean: number }[])[0].mean
  // A top quarterback throws more than one touchdown a game: over 2 points more.
  expect(await get(scoring)).toBeGreaterThan(await get('ppr') + 2)
  await expect(top).toContainText((await get(scoring)).toFixed(1))
})

test('league links and IDs are understood, and a private ESPN league says why', async ({ page }) => {
  await mockOwners(page, 'espn:99887766',
    { detail: 'ESPN league 99887766 is private. Ask the league manager to make it viewable to the public.' }, 403)
  await mockOwners(page, `sleeper:${LEAGUE}`, mockLeague)
  await page.goto('/')
  await switcher(page).click()
  const d = dialog(page)

  await d.getByRole('tab', { name: 'ESPN' }).click()
  const espn = d.getByRole('textbox', { name: 'ESPN league ID' })
  await espn.fill('https://fantasy.espn.com/football/league?leagueId=99887766&seasonId=2026')
  await d.getByRole('button', { name: 'Find' }).click()
  await expect(d.getByRole('alert')).toContainText('is private')

  await espn.fill('my league')  // caught before any request
  await d.getByRole('button', { name: 'Find' }).click()
  await expect(d.getByRole('alert')).toContainText('leagueId=')

  await d.getByRole('tab', { name: 'Sleeper' }).click()
  await d.getByRole('textbox', { name: 'Sleeper username or league ID' })
    .fill(`https://sleeper.com/leagues/${LEAGUE}/matchup`)
  await d.getByRole('button', { name: 'Find' }).click()
  await expect(d.getByTestId('league-preview')).toContainText('Mock League')
  // No Sleeper user here, so no team is assumed.
  await expect(d.getByRole('combobox', { name: 'Which team is yours?' })).toHaveValue('')
})
