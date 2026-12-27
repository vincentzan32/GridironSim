import { createRequire } from 'node:module'
import { expect, test } from '@playwright/test'
import type { AxeResults } from 'axe-core'

// Every page, light and dark, against axe-core's rules: readable contrast, labelled
// controls, headers that screen readers can announce.
const axe = createRequire(import.meta.url).resolve('axe-core/axe.min.js')

const PAGES: [path: string, loaded: string][] = [
  ['/', 'table tbody tr'],
  ['/player/00-0036900', 'h2:has-text("Game log")'],
  ['/start-sit', 'h1'],
  ['/trade', 'text=Team A'],
  ['/matchups', '[data-testid=matchup]'],
  ['/playoffs', 'table tbody tr'],
  ['/playoffs/review', 'text=How this works'],
  ['/advisor', '[data-testid=advisor-report]'],
  ['/draft', 'text=Start drafting'],
  ['/accuracy', 'text=How this works'],
]

for (const colorScheme of ['light', 'dark'] as const) {
  test(`every page is accessible in ${colorScheme} mode`, async ({ page }) => {
    test.setTimeout(180_000)
    await page.emulateMedia({ colorScheme, reducedMotion: 'reduce' })
    for (const [path, loaded] of PAGES) {
      await page.goto(path)
      await page.locator(loaded).first().waitFor({ timeout: 60_000 })
      await page.addScriptTag({ path: axe })
      const found = await page.evaluate(async () => {
        const r = await (window as unknown as { axe: { run(): Promise<AxeResults> } }).axe.run()
        return r.violations.map((v) => `${v.id}: ${v.nodes[0].html.slice(0, 150)}`)
      })
      expect(found, path).toEqual([])
    }
  })
}
