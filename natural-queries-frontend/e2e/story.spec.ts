import { expect, test, type Page } from '@playwright/test';
import { PROVIDERS, STORY } from './fixtures';

// The Learn page queues a lesson and polls the job (see src/API/StoryModeAPI.ts).
async function mockLessonJob(page: Page, lesson: unknown) {
  await page.route('**/story/jobs', (route) =>
    route.fulfill({ status: 202, json: { job_id: 'j1', status: 'queued' } })
  );
  await page.route('**/story/jobs/j1', (route) =>
    route.fulfill({
      json: { job_id: 'j1', status: 'succeeded', attempts: 0, error: null, result: lesson },
    })
  );
}

test('Learn page writes a lesson and grades answers inline', async ({ page }) => {
  await page.route('**/health', (route) => route.fulfill({ json: { status: 'ok' } }));
  await page.route('**/providers', (route) => route.fulfill({ json: PROVIDERS }));
  await mockLessonJob(page, STORY);

  await page.goto('/learn');

  // Nothing is chosen yet, so the lesson cannot be written.
  const write = page.getByRole('button', { name: 'Write the lesson' });
  await expect(write).toBeDisabled();
  await page.getByRole('button', { name: 'Pick for me' }).click();
  await write.click();

  await expect(page.getByRole('heading', { name: 'Test Lesson' })).toBeVisible();
  await expect(page.getByText('List five wells by id.').last()).toBeVisible();

  const editor = page.getByLabel('Your SQL query');
  const check = page.getByRole('button', { name: 'Run and check' });

  // A query that does not run is reported next to the editor.
  await editor.fill('SELECT nope FROM Wells');
  await check.click();
  await expect(page.getByText('DuckDB could not run this query.')).toBeVisible({ timeout: 60_000 });

  // A wrong answer says so in the same place.
  await editor.fill('SELECT Well_ID FROM Wells LIMIT 2');
  await check.click();
  await expect(page.getByText('Not yet.')).toBeVisible({ timeout: 30_000 });

  // Grading runs both queries in DuckDB-WASM and compares result sets, so the
  // reference query itself must grade as correct. An extra column is allowed.
  await editor.fill('SELECT Well_ID, 1 AS extra FROM Wells LIMIT 5');
  await check.click();
  await expect(page.getByText('Correct.')).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText('1 of 1 solved')).toBeVisible();

  // The hint and the reference query open in place.
  await page.getByRole('button', { name: 'Show a hint' }).click();
  await expect(page.getByText('Use the Wells table.')).toBeVisible();
  await page.getByRole('button', { name: 'Show the reference query' }).click();
  await expect(page.getByText('Selects five well ids.')).toBeVisible();

  // The lesson survives a reload.
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Test Lesson' })).toBeVisible();
  await expect(page.getByText('1 of 1 solved')).toBeVisible();
});

test('floats are graded at two decimals, like the accuracy eval', async ({ page }) => {
  const solution =
    "SELECT count(*) AS readings, avg(Value) AS avg_iron FROM Analysis_Items WHERE Element_Symbol = 'FE'";
  const lesson = {
    ...STORY,
    title: 'Float Lesson',
    steps: [{ ...STORY.steps[0], task: 'Average the iron readings.', solution }],
  };
  await page.route('**/health', (route) => route.fulfill({ json: { status: 'ok' } }));
  await page.route('**/providers', (route) => route.fulfill({ json: PROVIDERS }));
  await mockLessonJob(page, lesson);

  await page.goto('/learn');
  await page.getByRole('button', { name: 'Pick for me' }).click();
  await page.getByRole('button', { name: 'Write the lesson' }).click();
  await expect(page.getByRole('heading', { name: 'Float Lesson' })).toBeVisible();

  const editor = page.getByLabel('Your SQL query');
  const check = page.getByRole('button', { name: 'Run and check' });

  // Rounded to two decimals, in the other column order: still the same answer.
  await editor.fill(
    "SELECT round(sum(Value) / count(Value), 2) AS avg_iron, count(*) AS readings FROM Analysis_Items WHERE Element_Symbol = 'FE'"
  );
  await check.click();
  await expect(page.getByText('Correct.')).toBeVisible({ timeout: 60_000 });
});
