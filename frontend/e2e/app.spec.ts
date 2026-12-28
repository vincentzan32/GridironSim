import { expect, test, type Page } from '@playwright/test'

type TestPage = Page & { errors: string[]; allowed: string[] }

// Fail any test whose page logs an error or throws: catches broken renders the
// assertions themselves might not look at.
test.beforeEach(async ({ page }) => {
  const p = page as TestPage
  p.errors = []
  // A 404 is expected when a test asks for something that doesn't exist; anything else
  // (500s, JS errors) fails the test unless the test allows it.
  p.allowed = ['status of 404']
  page.on('pageerror', (e) => p.errors.push(e.message))
  page.on('console', (m) => {
    if (m.type() === 'error' && !p.allowed.some((a) => m.text().includes(a))) p.errors.push(m.text())
  })
})
test.afterEach(async ({ page }) => {
  expect((page as TestPage).errors).toEqual([])
})

const rows = (page: Page) => page.locator('table tbody tr')

async function pickPlayer(page: Page, slot: number, query: string) {
  const box = page.getByRole('combobox').nth(slot)
  await box.fill(query)
  const option = page.getByRole('option').first()
  await expect(option).toBeVisible()
  const name = (await option.locator('span.font-medium').first().textContent())!.trim()
  await option.click()
  return name
}

test('projections page lists players and filters by every position', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: /Week \d+ projections/ })).toBeVisible()
  await expect(rows(page).first()).toBeVisible()
  for (const pos of ['QB', 'RB', 'WR', 'TE', 'K', 'DEF']) {
    const tab = page.getByRole('tab', { name: pos, exact: true })
    await tab.click()
    await expect(tab).toHaveAttribute('aria-selected', 'true')
    // The previous position's rows stay up until the new ones arrive, so poll.
    const badges = rows(page).locator('td span.rounded-md')
    await expect.poll(async () => new Set((await badges.allTextContents()).map((b) => b.trim())))
      .toEqual(new Set([pos]))
    expect(await badges.count()).toBeGreaterThan(5)
  }
  // Defenses are named "<Team> D/ST"; every team playing this week has one.
  const names = await rows(page).locator('td .font-semibold').allTextContents()
  expect(names.every((n) => n.includes('D/ST'))).toBe(true)
})

test('week selector switches the projected week', async ({ page }) => {
  await page.goto('/')
  const week = page.getByLabel('Week')
  await expect(rows(page).first()).toBeVisible()
  const options = await week.locator('option').allTextContents()
  expect(options.length).toBeGreaterThan(1)
  await week.selectOption({ label: options[1] })
  await expect(page.getByRole('heading', { name: `${options[1]} projections` })).toBeVisible()
})

test('rest of season ranks players by the points they have left', async ({ page }) => {
  await page.goto('/')
  const week = page.getByLabel('Week')
  await expect(rows(page).first()).toBeVisible()
  await week.selectOption('rest')
  await expect(page.getByRole('heading', { name: 'Rest of season' })).toBeVisible()
  await expect(rows(page).first()).toBeVisible()
  const totals = (await rows(page).locator('td:last-child').allTextContents()).map(Number)
  expect(totals.length).toBeGreaterThan(50)
  expect(totals).toEqual([...totals].sort((x, y) => y - x))
  // And back to a single week.
  await week.selectOption({ index: 0 })
  await expect(page.getByRole('heading', { name: /Week \d+ projections/ })).toBeVisible()
})

test('player search is forgiving and opens the player page', async ({ page }) => {
  await page.goto('/player/00-0036900')
  await expect(page.getByRole('heading', { name: "Ja'Marr Chase" })).toBeVisible()
  await page.getByRole('combobox', { name: /search/i }).fill('amonra')  // no hyphen, no space
  await page.getByRole('option', { name: /Amon-Ra St\. Brown/ }).click()
  await expect(page.getByRole('heading', { name: 'Amon-Ra St. Brown' })).toBeVisible()
  await expect(page.getByText('Rest of season')).toBeVisible()
})

test('a team defense has a full player page', async ({ page }) => {
  await page.goto('/player/DET')
  await expect(page.getByRole('heading', { name: 'Detroit Lions D/ST' })).toBeVisible()
  await expect(page.getByText('Recent games')).toBeVisible()
  await expect(page.getByText('Rest of season')).toBeVisible()
})

test('start/sit: pick two players and get a recommendation that sums to 100%', async ({ page }) => {
  await page.goto('/start-sit')
  await expect(page.getByRole('heading', { name: 'Start / Sit' })).toBeVisible()
  const a = await pickPlayer(page, 0, 'chase')
  const b = await pickPlayer(page, 1, 'dst')  // position alias: any defense
  await expect(page.getByText(a).first()).toBeVisible()
  await expect(page.getByText(b).first()).toBeVisible()
  const start = page.locator('section').filter({ hasText: 'Outscores' })
  await expect(start).toBeVisible()
  const pcts = (await start.getByText(/^\d+%$/).allTextContents()).map((t) => parseInt(t))
  expect(pcts).toHaveLength(2)
  expect(pcts[0] + pcts[1]).toBeGreaterThanOrEqual(99)
  expect(pcts[0] + pcts[1]).toBeLessThanOrEqual(101)
  // The URL carries the pick, so the comparison survives a reload.
  await page.reload()
  await expect(page.locator('section').filter({ hasText: 'Outscores' })).toBeVisible()
})

test('start/sit: three or more players are ranked for one spot', async ({ page }) => {
  await page.goto('/start-sit')
  await pickPlayer(page, 0, 'chase')
  await pickPlayer(page, 1, 'allen')
  await page.getByRole('button', { name: '+ Add another player' }).click()
  await page.getByPlaceholder('Search a player…').last().fill('jefferson')
  await page.getByRole('option').first().click()
  const options = page.getByTestId('start-options')
  await expect(options.getByRole('listitem')).toHaveCount(3)
  const chances = (await options.getByText(/best of these/).allTextContents()).map((t) => parseInt(t.match(/(\d+)%/)![1]))
  expect(Math.abs(chances.reduce((s, c) => s + c, 0) - 100)).toBeLessThanOrEqual(2)
  await page.reload() // the players are in the address
  await expect(options.getByRole('listitem')).toHaveCount(3)
})

test('trade evaluator simulates a two-team trade', async ({ page }) => {
  await page.goto('/trade')
  const teamA = page.getByLabel('Team A')
  const teamB = page.getByLabel('Team B')
  await expect(teamA.locator('option')).not.toHaveCount(1)
  const evaluate = page.getByRole('button', { name: 'Evaluate trade' })
  await expect(evaluate).toBeDisabled()
  if (!(await teamA.inputValue())) await teamA.selectOption({ index: 1 }) // starts as your team, if known
  await teamB.selectOption({ index: 1 })
  // Tick the first player on each side.
  const lists = page.locator('ul').filter({ has: page.locator('input[type=checkbox]') })
  await lists.nth(0).locator('label').first().click()
  await lists.nth(1).locator('label').first().click()
  await expect(evaluate).toBeEnabled()
  await evaluate.click()
  await expect(page.getByText('Playoff odds').first()).toBeVisible({ timeout: 45_000 })
  await expect(page.getByText('Points left').first()).toBeVisible()
})

test('matchups show both lineups and win chances that add up', async ({ page }) => {
  await page.goto('/matchups')
  const game = page.getByTestId('matchup').first()
  await expect(game).toBeVisible({ timeout: 45_000 })
  const shown = await game.locator('h2 + p').allTextContents() // each team's win chance
  expect(shown).toHaveLength(2)
  expect(Math.abs(shown.reduce((s, t) => s + parseFloat(t.replace(/[^\d.]/g, '')), 0) - 100)).toBeLessThanOrEqual(1)
  expect(await game.getByRole('listitem').count()).toBeGreaterThan(5) // the first game's lineups are open
  // The nine page links fit at the smallest width that shows them.
  await page.setViewportSize({ width: 1024, height: 768 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1024)
})

test('season review: luck adds up to zero, and any team can be opened', async ({ page }) => {
  await page.goto('/playoffs')
  await page.getByRole('link', { name: 'Season review' }).click()
  const all = page.getByRole('region', { name: 'Every team' })
  await expect(all.locator('tbody tr')).toHaveCount(8, { timeout: 45_000 })
  const luck = await all.locator('tbody tr td:nth-child(4)').allTextContents()
  expect(Math.abs(luck.reduce((s, t) => s + Number(t.replace('−', '-')), 0))).toBeLessThan(0.5)
  const review = page.getByRole('region', { name: 'Team review' })
  const last = await all.locator('tbody tr').last().locator('td').first().textContent()
  await review.getByLabel('Team').selectOption({ label: last! })
  await expect(review.getByRole('heading', { name: last! })).toBeVisible()
  expect(await review.locator('tbody tr').count()).toBeGreaterThan(0)
})

test('playoff odds table covers every team and the probabilities add up', async ({ page }) => {
  await page.goto('/playoffs')
  await expect(page.getByRole('heading', { name: 'Playoff odds' })).toBeVisible()
  const table = page.locator('table').first()
  await expect(table.locator('tbody tr')).toHaveCount(8, { timeout: 45_000 })
  const total = async (header: string) => {
    const i = (await table.locator('th').allTextContents()).findIndex((h) => h.trim() === header)
    const cells = await table.locator('tbody tr').evaluateAll((trs, i) =>
      trs.map((tr) => tr.querySelectorAll('td')[i]?.textContent ?? ''), i)
    return cells.map((c) => parseFloat(c.replace(/[^\d.]/g, ''))).reduce((s, v) => s + v, 0)
  }
  // Within rounding of the displayed percents: one champion, and six playoff spots.
  expect(Math.abs(await total('Win title') - 100)).toBeLessThan(5)
  const bracket = page.getByRole('region', { name: 'Playoff bracket' })
  if (await bracket.isVisible()) { // the regular season is over: a bracket instead of seeds
    expect(await bracket.getByTestId('bracket-game').count()).toBeGreaterThan(2)
    await expect(bracket.getByText('Final', { exact: true })).toBeVisible()
  } else {
    expect(Math.abs(await total('Make playoffs') - 600)).toBeLessThan(5)
    await expect(page.getByText('Final seed distribution')).toBeVisible()
  }
})

test('a rate-limited request says how long to wait', async ({ page }) => {
  ;(page as TestPage).allowed.push('status of 429')
  await page.route('**/league/playoff-odds**', (route) => route.fulfill({
    status: 429, headers: { 'Retry-After': '120' }, contentType: 'application/json',
    body: JSON.stringify({ detail: "That's a lot of simulations in a short time. Try again in 2 minutes." }),
  }))
  await page.goto('/playoffs')
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('Too many requests')
  await expect(alert).toContainText('Try again in 2 minutes.')
})

test('every page has its own title, and Tab shows an outline', async ({ page }) => {
  for (const [path, title] of [['/player', 'Players'], ['/draft', 'Draft room'], ['/no-such-page', 'Page not found']]) {
    await page.goto(path)
    await expect(page).toHaveTitle(`${title} · GridironSim`)
    await expect(page.getByRole('heading', { level: 1, name: title })).toBeVisible()
  }
  await page.goto('/player')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  for (let i = 0; i < 12; i++) { // the header's links and buttons, then the search box
    await page.keyboard.press('Tab')
    const outline = await page.evaluate(() => {
      const s = getComputedStyle(document.activeElement!)
      return `${s.outlineStyle} ${s.outlineWidth}`
    })
    expect(outline).toBe('solid 2px')
  }
})

test('unknown routes and players fail gracefully', async ({ page }) => {
  await page.goto('/no-such-page')
  await expect(page.getByRole('heading', { name: "There's no page here" })).toBeVisible()
  await page.getByRole('link', { name: 'Go to projections' }).click()
  await expect(page.locator('table tbody tr').first()).toBeVisible()

  await page.goto('/player/not-a-player')
  await expect(page.locator('body')).not.toBeEmpty()
  await expect(page.getByRole('navigation').first()).toBeVisible()
})

test('leaderboard shows who rosters each player and filters by owner', async ({ page }) => {
  await page.goto('/')
  const tags = rows(page).getByTestId('owner-tag')
  await expect(tags.first()).toBeVisible()
  expect(await tags.count()).toBe(await rows(page).count()) // every row is labelled

  const show = page.getByRole('combobox', { name: 'Show players' })
  await show.selectOption('available')
  await expect(rows(page).first()).toBeVisible()
  await expect.poll(async () => new Set(await tags.allTextContents())).toEqual(new Set(['FA']))

  await show.selectOption('mine')
  await expect.poll(async () => new Set(await tags.allTextContents())).toEqual(new Set(['You']))

  // The player page says who owns the player too.
  const first = rows(page).first().getByRole('link')
  const name = (await first.textContent())!.trim()
  await first.click()
  await expect(page.getByRole('heading', { name })).toBeVisible()
  await expect(page.getByTestId('owner-tag')).toHaveText('Your team')
})

test('every page is on the same week', async ({ page }) => {
  const meta = await (await page.request.get('/api/meta')).json()
  const league = await (await page.request.get('/api/league')).json()
  await page.goto('/')
  await expect(page.getByRole('heading', { name: `Week ${meta.next_week} projections` })).toBeVisible()
  // Sleeper turns the week over on its own clock, so allow a day of difference, not a stale site.
  expect(Math.abs(meta.next_week - league.current_week)).toBeLessThanOrEqual(1)
})

test('a player page shows stats next to what everyone projected', async ({ page }) => {
  await page.goto('/player/00-0036900')
  const log = page.getByRole('region', { name: 'Game log' })
  for (const h of ['Points', 'Ours', 'Sleeper', 'ESPN', 'Tgt']) {
    await expect(log.getByRole('columnheader', { name: h, exact: true })).toBeVisible()
  }
  await expect(page.getByRole('img', { name: 'Points scored and projected, by week' })).toBeVisible()
  await page.getByLabel('Stats season').selectOption({ index: 1 })
  await expect(page.getByRole('heading', { name: /^\d{4} season$/ })).toHaveText(
    `${await page.getByLabel('Stats season').inputValue()} season`)
})

test('accuracy page compares the three sources', async ({ page }) => {
  await page.goto('/accuracy')
  const table = page.locator('table.data-table')
  await expect(page.getByTestId('calibration')).toContainText('It happened')
  await expect(page.getByTestId('odds-calibration')).toContainText('It happened')
  await expect(page.getByTestId('right-calls')).toContainText('GridironSim')
  await expect(table.locator('tbody tr')).toHaveCount(4)
  await expect(page.getByRole('img', { name: /error by week/ })).toBeVisible()
  const before = await table.textContent()
  await page.getByRole('tab', { name: 'Big misses' }).click()
  await expect(table).not.toHaveText(before!)
})

test('mock draft: advice, picks, undo, and it survives a reload', async ({ page }) => {
  await page.goto('/draft')
  await page.getByLabel('Your draft spot').selectOption('3')
  await page.getByRole('button', { name: 'Start drafting' }).click()
  const status = page.getByTestId('draft-status')
  await expect(status).toContainText('pick 3')       // two computer teams went first
  const advice = page.getByTestId('advice')
  await expect(advice).toHaveCount(3)
  const name = (await advice.first().locator('.font-semibold').first().textContent())!.trim()
  await advice.first().getByRole('button', { name: 'Draft' }).click()
  await expect(status).toContainText('Round 2')
  const team = page.getByRole('region', { name: 'Your team' })
  await expect(team).toContainText(name)
  await page.reload()
  await expect(team).toContainText(name)
  await page.getByRole('button', { name: 'Undo' }).click()
  await expect(status).toContainText('pick 3')
  await expect(team).not.toContainText(name)
})

test('draft room: settings follow the league, scoring can be changed, and picks are explained', async ({ page, request }) => {
  const league = await (await request.get('/api/league')).json()
  await page.goto('/draft')
  await expect(page.getByLabel('Teams')).toHaveValue(String(league.teams.length))
  await expect(page.getByLabel('Bench spots')).toHaveValue(String(league.bench_slots))
  const board = page.waitForResponse((r) => r.url().includes('/draft/board') && r.url().includes('scoring=std'))
  await page.getByLabel('Scoring').selectOption('std')
  await board
  await page.getByRole('button', { name: 'Start drafting' }).click()
  const top = page.getByTestId('advice').first()
  for (const text of ['Fills an open', 'Value over replacement', 'Cost of waiting', 'Would start for you', 'Risk adjustment']) {
    await expect(top).toContainText(text)
  }
  await page.reload() // the scoring choice, and so the draft, is still there
  await expect(page.getByTestId('draft-status')).toContainText('Round 1')
  // A new draft in the league's own scoring doesn't touch that one: choosing Standard opens it.
  await page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith('ffproj.draftScoring')).forEach((k) => localStorage.removeItem(k)))
  await page.reload()
  await page.getByLabel('Scoring').selectOption('std')
  await expect(page.getByTestId('draft-status')).toContainText('Round 1')
})

test('real draft: you enter every pick, and advice comes on your turn', async ({ page }) => {
  await page.goto('/draft')
  await page.getByRole('tab', { name: 'Real draft' }).click()
  await page.getByLabel('Teams').selectOption('2')
  await page.getByLabel('Your draft spot').selectOption('2')
  await page.getByRole('button', { name: 'Start drafting' }).click()
  await expect(page.getByTestId('draft-status')).toContainText('Team 1 is picking')
  await expect(page.getByTestId('advice')).toHaveCount(0)
  await page.getByRole('button', { name: /^Mark taken/ }).first().click()
  await expect(page.getByTestId('draft-status')).toContainText('on the clock')
  await expect(page.getByTestId('advice').first()).toBeVisible()
})

test('auction: prices, your budget, undo, and it survives a reload', async ({ page }) => {
  await page.goto('/draft')
  await page.getByRole('tab', { name: 'Auction' }).click()
  await page.getByLabel('Budget per team').fill('5')
  await expect(page.getByRole('button', { name: 'Start auction' })).toBeDisabled() // less than $1 a spot
  await page.getByLabel('Budget per team').fill('200')
  await page.getByRole('button', { name: 'Start auction' }).click()
  const status = page.getByTestId('auction-status')
  await expect(status).toContainText('$200')
  const bid = page.getByRole('button', { name: /^Bid on/ }).first()
  const name = (await bid.getAttribute('aria-label'))!.replace('Bid on ', '')
  await bid.click()
  const block = page.getByTestId('on-the-block')
  await expect(block).toContainText(name)
  await block.getByLabel('Sold for').fill('50')
  await block.getByRole('button', { name: 'I got him' }).click()
  await expect(status).toContainText('$150')
  await expect(page.getByRole('region', { name: 'Your team' })).toContainText(name)
  // Someone else overpays for a kicker: everyone left gets cheaper.
  await page.getByRole('tab', { name: 'K', exact: true }).click()
  await page.getByRole('button', { name: /^Bid on/ }).first().click()
  await block.getByLabel('Sold for').fill('190')
  await block.getByRole('button', { name: 'Someone else did' }).click()
  await expect(status).toContainText('players left cost less')
  await page.reload()
  await expect(status).toContainText('$150')
  await page.getByRole('button', { name: 'Undo' }).click()
  await page.getByRole('button', { name: 'Undo' }).click()
  await expect(status).toContainText('Normal')
  await expect(page.getByRole('region', { name: 'Your team' })).not.toContainText(name)
})

test('follow a Sleeper draft: picks fill in by themselves, with advice on your turn', async ({ page, request }) => {
  const board = await (await request.get('/api/draft/board')).json()
  const known = board.players.filter((p: { sleeper_id: string | null }) => p.sleeper_id)
  expect(known.length).toBeGreaterThan(board.players.length * 0.9)
  const [a, b, c] = known
  const draft = {
    draft_id: '111111111111111111', season: '2027', status: 'pre_draft', type: 'snake', metadata: { name: 'Test draft' },
    settings: { teams: 2, rounds: 4, slots_qb: 1, slots_rb: 1, slots_bn: 2 }, slot_to_roster_id: { 1: 1, 2: 2 },
  }
  const pick = (n: number, slot: number, id: string) => ({ pick_no: n, draft_slot: slot, roster_id: slot, player_id: id, metadata: { first_name: 'Some', last_name: 'Rookie', position: 'WR' } })
  let picks: unknown[] = []
  await page.route('https://api.sleeper.app/**', (route) => {
    const path = new URL(route.request().url()).pathname
    const body = path.endsWith('/picks') ? picks : path.endsWith('/traded_picks') || path.includes('/user/') ? [] : draft
    return route.fulfill({ json: body, headers: { 'access-control-allow-origin': '*' } })
  })
  await page.goto('/draft')
  await page.getByRole('tab', { name: 'Real draft' }).click()
  await page.getByLabel('Sleeper draft link').fill('not a link')
  await page.getByRole('button', { name: 'Find' }).click()
  await expect(page.getByRole('alert')).toContainText('Paste the link')
  await page.getByLabel('Sleeper draft link').fill('https://sleeper.com/draft/nfl/111111111111111111')
  await page.getByRole('button', { name: 'Find' }).click()
  await page.getByLabel('You pick from spot').selectOption('2')
  await page.getByRole('button', { name: 'Follow draft' }).click()

  const status = page.getByTestId('draft-status')
  await expect(status).toContainText('Waiting for the draft to start')
  draft.status = 'drafting'
  picks = [pick(1, 1, a.sleeper_id)]
  await expect(status).toContainText('on the clock')
  await expect(page.getByTestId('advice').first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Draft', exact: true })).toHaveCount(0) // you pick on Sleeper
  picks = [...picks, pick(2, 2, b.sleeper_id), pick(3, 2, '99999999'), pick(4, 1, c.sleeper_id)]
  await expect(status).toContainText('pick 5')
  const team = page.getByRole('region', { name: 'Your team' })
  await expect(team).toContainText(b.name)
  await expect(team).toContainText('Some Rookie') // not on our board
  await expect(team).not.toContainText(a.name)
})
