import { expect, test } from '@playwright/test'

/** Before the draft there is nothing to simulate. The server's answers are real, with
 *  not_started switched on, so this doesn't depend on the time of year. */
for (const path of ['/matchups', '/playoffs', '/trade', '/advisor']) {
  test(`${path} says the season hasn't started`, async ({ page }) => {
    await page.route(/\/(league|league\/matchups|league\/playoff-odds|advisor\/\d+)(\?.*)?$/, async (route) => {
      if (route.request().resourceType() === 'document') return route.continue()
      const res = await route.fetch()
      await route.fulfill({ response: res, json: { ...(await res.json()), season_over: false, not_started: true } })
    })
    const errors: string[] = []
    page.on('pageerror', (e) => errors.push(e.message))
    await page.goto(path)
    await expect(page.getByText("The season hasn't started")).toBeVisible()
    await expect(page.getByRole('link', { name: 'draft room' })).toBeVisible()
    expect(errors).toEqual([])
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/pre${path.replace('/', '-')}.png` })
  })
}
