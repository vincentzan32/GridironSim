import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig, devices } from '@playwright/test'

/**
 * End-to-end tests: a real browser driving the real app (Vite frontend + FastAPI + Postgres
 * with projections loaded). Uses the installed Microsoft Edge, so no browser download is
 * needed; set E2E_CHANNEL=chrome (or empty for bundled Chromium) elsewhere.
 *
 * Three projects:
 * - `app` runs against the dev servers you already have up (:5173 -> API on :8000).
 * - `advisor` gets its own pair, started here: an API on :8001 with LLM_PROVIDER=fake, so
 *   the chat test never calls a real LLM or uses quota, and a production build served by
 *   `vite preview` on :5174 that proxies /api to it. (Vite allows one dev server per
 *   project, and this way the built bundle is covered too.) Both are reused if running.
 * - `mobile` runs mobile.spec.ts against that same pair as a phone (Pixel 7: small touch screen).
 */
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const python = process.env.E2E_PYTHON
  ?? path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
const ADVISOR_API = 8001
const ADVISOR_WEB = 5174
const E2E_DIST = 'node_modules/.e2e-dist' // keeps the e2e build out of dist/

export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1, // one API simulates for every test: two at once make each other time out
  reporter: [['list']],
  use: {
    channel: process.env.E2E_CHANNEL ?? 'msedge',
    viewport: { width: 1280, height: 900 },
    trace: 'retain-on-failure',
  },
  projects: [
    {
      name: 'app',
      testIgnore: /(advisor|mobile)\.spec\.ts/,
      use: { baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:5173' },
    },
    {
      name: 'advisor',
      testMatch: /advisor\.spec\.ts/,
      use: { baseURL: `http://localhost:${ADVISOR_WEB}` },
    },
    {
      name: 'mobile',
      testMatch: /mobile\.spec\.ts/,
      use: {
        ...devices['Pixel 7'],
        channel: process.env.E2E_CHANNEL ?? 'msedge',
        baseURL: `http://localhost:${ADVISOR_WEB}`,
      },
    },
  ],
  webServer: [
    {
      command: `"${python}" -m uvicorn ffproj.api.main:app --port ${ADVISOR_API}`,
      cwd: root,
      // Fewer sims than the real page (20,000): this checks the UI; the numbers are covered
      // by tests/integration/test_live_advisor.py. Rate limits off: a full run makes more
      // requests than one visitor would (they're tested in tests/test_ratelimit.py).
      env: { LLM_PROVIDER: 'fake', ADVISOR_SIMS: '5000', RATE_LIMITS: 'false' },
      url: `http://localhost:${ADVISOR_API}/health`,
      reuseExistingServer: true,
      timeout: 60_000,
    },
    {
      command: `npx vite build --outDir ${E2E_DIST} --emptyOutDir`
        + ` && npx vite preview --outDir ${E2E_DIST} --port ${ADVISOR_WEB} --strictPort`,
      // VITE_API_URL empty: the bundle calls /api on its own origin, which preview proxies.
      env: { API_PROXY_TARGET: `http://localhost:${ADVISOR_API}`, VITE_API_URL: '' },
      url: `http://localhost:${ADVISOR_WEB}`,
      reuseExistingServer: true,
      timeout: 120_000,
    },
  ],
})
