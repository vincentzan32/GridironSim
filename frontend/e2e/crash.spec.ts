import { expect, test } from '@playwright/test'

// Kept apart from app.spec.ts, whose tests fail on any console error: this one causes some.
test('a page that crashes says so, and the menu still works', async ({ page }) => {
  await page.route((url) => url.pathname.endsWith('/api/accuracy'),
    (route) => route.fulfill({ json: { season: 2026, overall: {} } }))
  await page.goto('/accuracy')
  await expect(page.getByRole('heading', { name: 'This page ran into a problem' })).toBeVisible()
  await page.getByRole('navigation').getByRole('link', { name: 'Projections' }).click()
  await expect(page.locator('table tbody tr').first()).toBeVisible()
})
