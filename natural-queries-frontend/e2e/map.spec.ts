import { expect, test } from '@playwright/test';

// Needs the tiles from etl.build_map in public/data/map.
test.beforeEach(async ({ page }) => {
  await page.route('**/health', (route) => route.fulfill({ json: { status: 'ok' } }));
});

test('the button zooms to the busiest point and the address keeps it', async ({ page }) => {
  await page.goto('/map');
  await page.getByRole('button', { name: /^Show the \d+ records on one point$/ }).click();
  await expect(page.getByRole('heading', { name: /^\d+ records on this point$/ })).toBeVisible();
  await expect(page).toHaveURL(/at=.*z=14\.7/);

  await page.reload();
  await expect(page.getByRole('heading', { name: /^\d+ records on this point$/ })).toBeVisible();
  await page.getByRole('button', { name: 'Show the whole province' }).click();
  await expect(page).toHaveURL(/\/map$/);
});

test('the province loads no detail tiles', async ({ page }) => {
  const tiles: string[] = [];
  page.on('request', (request) => {
    if (/\/data\/map\/\d+_\d+\.bin/.test(request.url())) {
      tiles.push(request.url());
    }
  });
  await page.goto('/map');
  await expect(page.getByRole('button', { name: /records on one point$/ })).toBeEnabled();
  await page.waitForLoadState('networkidle');
  expect(tiles).toEqual([]);
});
