// Regenerate the README screenshots in docs/screenshots/.  Usage: npm run screenshots
//
// Uses demo mode (LEAGUE_PLATFORM=demo): a fake 8-team league drafted from real players and
// projections, so no real managers' names end up in the README. Starts its own API (:8002,
// fake LLM provider) and a production build served by `vite preview` (:5175), so it doesn't
// disturb the dev servers. Needs Postgres with projections loaded.

import { execSync, spawn } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { chromium } from '@playwright/test'

const win = process.platform === 'win32'
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const root = path.resolve(frontend, '..')
const outDir = path.join(root, 'docs', 'screenshots')
const python = process.env.E2E_PYTHON
  ?? path.join(root, '.venv', win ? 'Scripts/python.exe' : 'bin/python')
const API = 8002
const WEB = 5175
const dist = 'node_modules/.shots-dist'
const api = (p) => fetch(`http://localhost:${API}${p}`).then((r) => r.json())

const procs = []
function start(cmd, args, opts) {
  // npx is a .cmd on Windows, which needs a shell; pass it one command string there.
  const p = opts.shell ? spawn([cmd, ...args].join(' '), { stdio: 'ignore', ...opts })
    : spawn(cmd, args, { stdio: 'ignore', ...opts })
  procs.push(p)
  return p
}
function stopAll() {
  for (const p of procs) {
    try {
      if (win) execSync(`taskkill /pid ${p.pid} /T /F`, { stdio: 'ignore' })
      else p.kill('SIGTERM')
    } catch { /* already gone */ }
  }
}
async function waitFor(url, ms = 90_000) {
  const t0 = Date.now()
  for (;;) {
    try {
      if ((await fetch(url)).ok) return
    } catch { /* not up yet */ }
    if (Date.now() - t0 > ms) throw new Error(`timed out waiting for ${url}`)
    await new Promise((r) => setTimeout(r, 500))
  }
}

async function main() {
  console.log('building…')
  execSync(`npx vite build --outDir ${dist} --emptyOutDir`,
    { cwd: frontend, stdio: 'inherit', env: { ...process.env, VITE_API_URL: '' } })
  start(python, ['-m', 'uvicorn', 'ffproj.api.main:app', '--port', String(API)],
    { cwd: root, env: { ...process.env, LEAGUE_PLATFORM: 'demo', LLM_PROVIDER: 'fake', RATE_LIMITS: 'false' } })
  start('npx', ['vite', 'preview', '--outDir', dist, '--port', String(WEB), '--strictPort'],
    { cwd: frontend, shell: true, env: { ...process.env, API_PROXY_TARGET: `http://localhost:${API}` } })
  await waitFor(`http://localhost:${API}/health`)
  await waitFor(`http://localhost:${WEB}/`)

  // Pick subjects from the data, so the script keeps working as projections change.
  // The Advisor shot: of the three likeliest champions, the one with the most lineup swaps.
  const odds = await api('/league/playoff-odds?n_sims=4000')
  const top = [...odds.teams].sort((a, b) => (b.champion_prob ?? 0) - (a.champion_prob ?? 0)).slice(0, 3)
  let contender = top[0]
  let most = -1
  for (const t of top) {
    const swaps = (await api(`/advisor/${t.team_id}`)).start_sit.swaps.length
    if (swaps > most) [contender, most] = [t, swaps]
  }
  const [wr] = await api('/projections?position=WR&limit=1')
  const rbs = await api('/projections?position=RB&limit=10')
  const wrs = await api('/projections?position=WR&limit=10')
  // A close call (about 1.5 points apart) reads better than a lopsided one or a dead heat.
  const off = ([a, b]) => Math.abs(Math.abs(a.mean - b.mean) - 1.5)
  let pair = [wrs[2], rbs[2]]
  for (const a of wrs) for (const b of rbs) if (off([a, b]) < off(pair)) pair = [a, b]

  const shots = [
    { file: 'rankings.png', url: '/', h: 1100, wait: '[data-testid=owner-tag]' },
    { file: 'player.png', url: `/player/${wr.player_id}`, h: 1700, wait: '[aria-label="Game log"]' },
    { file: 'draft.png', url: '/draft', h: 1100, wait: '[data-testid=advice]',
      before: async (page) => {
        await page.getByLabel('Your draft spot').selectOption('5')
        await page.getByRole('button', { name: 'Start drafting' }).click()
      } },
    { file: 'auction.png', url: '/draft', h: 1100, wait: '[data-testid=on-the-block]',
      before: async (page) => {
        await page.getByRole('tab', { name: 'Auction' }).click()
        await page.getByRole('button', { name: 'Start auction' }).click()
        // Two sales, then a third player up for bids.
        for (const [price, who] of [['58', 'I got him'], ['66', 'Someone else did'], []]) {
          await page.getByRole('button', { name: /^Bid on/ }).first().click()
          if (!price) break
          await page.getByLabel('Sold for').fill(price)
          await page.getByRole('button', { name: who }).click()
        }
      } },
    { file: 'accuracy.png', url: '/accuracy', h: 1100, wait: 'table tbody tr' },
    { file: 'startsit.png', url: `/start-sit?a=${pair[0].player_id}&b=${pair[1].player_id}`, h: 800, wait: 'text=Wins the matchup in' },
    { file: 'matchups.png', url: '/matchups', h: 900, wait: '[data-testid=matchup]' },
    { file: 'playoffs.png', url: '/playoffs', h: 900, wait: 'table tbody tr' },
    { file: 'advisor.png', url: `/advisor?team=${contender.team_id}`, h: 1300, wait: '[data-testid=advisor-report]' },
    // The league dialog from the header button, cropped to the dialog.
    { file: 'connect.png', url: '/', h: 900, wait: '[data-testid=owner-tag]',
      act: (page) => page.getByTestId('league-switcher').click(), clip: '[role=dialog]' },
    // On a phone (390 x 844, touch).
    { file: 'phone-rankings.png', url: '/', phone: true, wait: '[data-testid=owner-tag]' },
    { file: 'phone-playoffs.png', url: '/playoffs', phone: true, wait: 'table tbody tr',
      act: (page) => page.locator('table').first().scrollIntoViewIfNeeded() },
  ]
  const browser = await chromium.launch({ channel: process.env.E2E_CHANNEL ?? 'msedge' })
  try {
    for (const s of shots) {
      const page = await browser.newPage(s.phone
        ? { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true }
        : { viewport: { width: 1280, height: s.h } })
      await page.goto(`http://localhost:${WEB}${s.url}`)
      if (s.before) await s.before(page)
      await page.locator(s.wait).first().waitFor({ timeout: 120_000 })
      if (s.act) await s.act(page)
      await page.waitForTimeout(800) // let transitions settle
      const target = s.clip ? page.locator(s.clip) : page
      await target.screenshot({ path: path.join(outDir, s.file) })
      await page.close()
      console.log('saved', s.file)
    }
    // The picture shown when a link to the site is shared.
    const card = await browser.newPage({ viewport: { width: 1200, height: 630 } })
    await card.goto(`file://${path.join(frontend, 'scripts', 'preview.html')}`)
    await card.waitForTimeout(500)
    await card.screenshot({ path: path.join(frontend, 'public', 'preview.png') })
    console.log('saved preview.png')
  } finally {
    await browser.close()
  }
}

main().then(stopAll, (e) => {
  stopAll()
  console.error(e)
  process.exit(1)
})
