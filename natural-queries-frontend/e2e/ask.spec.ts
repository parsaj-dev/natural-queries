import { expect, test } from '@playwright/test';
import { GENERATED, PROVIDERS } from './fixtures';

// The pipeline events the API would stream for a first-try success.
const sse = (events: Record<string, unknown>[]) =>
  events.map(({ type, ...data }) => `event: ${type}\ndata: ${JSON.stringify(data)}\n\n`).join('');

const STREAM = sse([
  { type: 'retrieval', mode: 'whole', tables: 17, ms: 1.2 },
  { type: 'draft_started', attempt: 1 },
  { type: 'draft', attempt: 1, model: 'openai/gpt-oss-120b', provider: 'groq', ms: 900 },
  { type: 'check', attempt: 1, name: 'json', ok: true, error: null },
  { type: 'check', attempt: 1, name: 'parse', ok: true, error: null },
  { type: 'check', attempt: 1, name: 'read_only', ok: true, error: null },
  { type: 'check', attempt: 1, name: 'bind', ok: true, error: null },
  { type: 'result', output: GENERATED },
]);

test.beforeEach(async ({ page }) => {
  await page.route('**/health', (route) => route.fulfill({ json: { status: 'ok' } }));
  await page.route('**/providers', (route) => route.fulfill({ json: PROVIDERS }));
});

test('a question is drafted, checked, and run in the browser', async ({ page }) => {
  await page.route('**/generate/stream', (route) =>
    route.fulfill({ contentType: 'text/event-stream', body: STREAM })
  );

  await page.goto('/');
  await page.getByLabel('Your question').fill('how many wells are there?');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();

  // The streamed stages show up in the query log.
  await expect(page.getByText('It fits the schema')).toBeVisible();
  await expect(page.getByLabel('SQL query, editable')).toHaveValue(/SELECT count\(\*\) AS well_count\s+FROM Wells/);

  // Real DuckDB-WASM runs it against the Parquet without a second click. The
  // first query also has to download and boot the wasm engine, so allow time.
  await expect(page.getByRole('columnheader', { name: 'well_count' })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByLabel('Results').getByText('1 row', { exact: true })).toBeVisible();
  await expect(page).toHaveURL(/\?q=how\+many\+wells/);
});

test('falls back to the plain endpoint when streaming is not available', async ({ page }) => {
  await page.route('**/generate/stream', (route) =>
    route.fulfill({ status: 404, json: { detail: 'Not Found' } })
  );
  await page.route('**/generate', (route) => route.fulfill({ json: GENERATED }));

  await page.goto('/?q=how%20many%20wells%20are%20there');

  await expect(page.getByRole('columnheader', { name: 'well_count' })).toBeVisible({ timeout: 30_000 });
});

test('a failed generation says why', async ({ page }) => {
  await page.route('**/generate/stream', (route) =>
    route.fulfill({
      contentType: 'text/event-stream',
      body: sse([{ type: 'error', status: 422, detail: 'could not generate valid SQL: unknown table: Rivers' }]),
    })
  );

  await page.goto('/');
  await page.getByLabel('Your question').fill('how long is the Bow River?');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();

  await expect(page.getByRole('alert')).toContainText('unknown table: Rivers');
});
