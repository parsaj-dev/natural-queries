# Natural Queries

Natural Queries turns plain-English questions into SQL against a groundwater well
database. The app has three pages (`src/pages/`):

- **Ask** (`/`) - a question goes to `POST /generate/stream`, and the query log
  (`src/components/QueryLog/`) fills in stage by stage: schema read, SQL drafted,
  the parse, read-only and schema checks, then the run in the browser. The SQL is
  editable, results run automatically under a row cap, and history is kept in
  localStorage. `?q=` links reopen a question.
- **Learn** (`/learn`) - pick tables, skills and a level; `POST /story` writes a
  lesson whose tasks are graded in the browser (`src/db/grade.ts`).
- **How it works** (`/about`) - the architecture and the accuracy numbers, read
  from `src/data/eval.json` (the backend eval's saved run).

The schema browser (`src/components/SchemaViewer/`) opens from Ask and Learn. It
reads `src/data/schema.json`, which is generated from the API's schema; see
"Schema" below. Old `/playground` and `/story` links redirect.

The frontend is built with [Vite](https://vitejs.dev/), [React](https://react.dev/),
[TypeScript](https://www.typescriptlang.org/) and [Mantine](https://mantine.dev/).
SQL execution is real: every query runs locally in the browser with DuckDB-WASM
against Parquet files (no server round-trip). Query *generation* and Learn
lessons come from the backend (`POST /generate/stream`, falling back to
`POST /generate`, and `POST /story`); set `VITE_API_URL` to point at it (defaults
to `http://localhost:8000`). The free API sleeps when idle, so the app pings
`/health` on load and the header says "API is waking up" until it answers.

## Data layer (DuckDB-WASM)

`src/db/duckdb.ts` boots DuckDB-WASM in a Web Worker and registers each table in
`public/data/*.parquet` as a view of the same name, so queries read like plain SQL
(`SELECT ... FROM Wells`). Files are fetched lazily over HTTP range requests, so a
query only pulls the columns and row groups it touches. `runQuery(sql)` returns the
result columns and rows; `src/db/format.ts` renders the Arrow values (BigInt,
timestamps, nulls) for display.

The Parquet files are produced by the backend ETL (see
`natural-queries-backend/etl/README.md`) and are gitignored. To point at a different
data location, change the base URL in `src/db/duckdb.ts`.

Result tables round floats to four decimals and group the digits of computed
counts (`175,498`); ids, years and stored columns are shown as stored. The CSV
download keeps every digit.

## Grading

`src/db/grade.ts` runs the student's query and the reference query in DuckDB-WASM
and compares the rows with `EXCEPT ALL` both ways, so row order does not matter.
Columns line up by name when every reference column is present (extra columns
pass), otherwise by position. Float columns are compared at two decimals, the
same 0.005 tolerance as the backend eval.

## Schema

`src/data/schema.json` is generated, not hand-written. From the backend:

```sh
cd ../natural-queries-backend
uv run python -m app.schema.export
```

It also reads row counts from `public/data/*.parquet`. A backend test fails if
the committed file drifts from the API's schema.

## Requirements

- Node `24` (see `.nvmrc`)
- Yarn `4` (Corepack)

```sh
nvm use
yarn install
```

## Scripts

- `yarn dev` - start the dev server
- `yarn build` - type-check and build for production
- `yarn preview` - preview the production build locally
- `yarn typecheck` - run the TypeScript compiler with no emit
- `yarn lint` - run ESLint and Stylelint
- `yarn test` - run the Vitest unit/component suite
- `yarn test:watch` - Vitest in watch mode
- `yarn test:e2e` - run the Playwright end-to-end tests
- `yarn prettier` / `yarn prettier:write` - check / format with Prettier
- `yarn deploy` - build and publish to GitHub Pages

## Testing

Two layers, because DuckDB-WASM (Web Worker + WASM) does not run in jsdom:

- **Vitest + React Testing Library** for logic and components: `formatCell`, the API
  client (mocked `fetch`), the grader's feedback branches (DuckDB layer mocked), SQL
  formatting, lessons, and the `ResultsPanel` component. Fast, no browser. Run with `yarn test`. The render
  helper that wraps components in `MantineProvider` lives in `test-utils/`.
- **Playwright** for the real flows in `e2e/`: Ask (streamed generation, the
  plain-endpoint fallback, a failed generation) and Learn (write a lesson, grade
  wrong and right answers, grade floats at two decimals). The backend is mocked per-test via request
  interception, so no API keys are needed; the dev server serves the real Parquet so
  the in-browser SQL engine runs for real.

The E2E tests need the browser binary and the Parquet data present:

```sh
npx playwright install chromium     # one-time browser download
# ensure natural-queries-frontend/public/data/*.parquet exists (from the ETL)
yarn test:e2e
# or, with an installed Chrome instead of the download (needed on NixOS):
PLAYWRIGHT_CHROME_PATH=/path/to/google-chrome yarn test:e2e
```
