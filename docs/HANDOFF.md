# Handoff

## Card
- Next: refresh the README, its screenshots and the parsaj.dev case study numbers (plan section 3), then the small display edges below.
- Needs him: a fresh Groq key in keyvault (the stored one is expired), a free Upstash Redis for the queue, and a yes or no on deleting the Azure leftovers.
- Claims: merged #10 · merged #11 · deploy passed f80e695 · live site checked end to end
- Start: Opus medium lean: Read docs/PLAN.md and docs/HANDOFF.md, then carry on without waiting for a go. Plan section 1 and 2 are done and live. In order: (1) refresh both READMEs and their screenshots to the current app (Ask, Learn, schema browser; "Story mode" wording is stale) and update the parsaj.dev case study numbers listed in the handoff; (2) display edges: thousands separators for integer result cells that are counts, a float tolerance in src/db/grade.ts like the eval's 0.005; (3) keep-warm ping for the API only if it stays at $0; (4) the story queue only if he has added an Upstash Redis. Re-run the eval only if the /generate prompt changes. Same bar: a real app, no AI slop, deployed to naturalqueries.parsaj.dev at $0. Run `yarn build` before any frontend PR. Merge your own PRs once checks pass, send screenshots with cx share. Wrap at 200k context with a handoff.

Written 2026-12-10, end of the third v2 session. The plan is `docs/PLAN.md`;
this file says where it stopped.

## State

- `main` is at the merge of PR #11 (`f80e695`). Tree clean, no open PRs. Live
  at naturalqueries.parsaj.dev (GitHub Pages) with the API on Render free.
  Running cost is still $0.
- Plan sections 1 (the app) and 2 (the API) are fully ticked. Section 3 is what
  is left.
- Gate as run on 2026-12-10: backend `uv run --group etl pytest -q` 221 passed,
  `ruff check app tests evals` clean. Frontend typecheck and `yarn lint` clean,
  52 unit tests, `yarn build` clean, 4 Playwright specs passed locally.
- Live check on 2026-12-10 after the deploy, driven with Playwright against the
  real site and API: a lesson was written (drilling, grouping), its reference
  query graded as correct in the browser, the schema browser opened with 17
  tables, and an example question on Ask returned rows.

## Done this session

- **Learn page rebuilt** (`src/pages/Learn.page.tsx`, `Learn.module.css`,
  `src/lib/lessons.ts`, `src/lib/lessonStore.ts`). Plain form with checkboxes
  and radios, inline hint, verdict and run errors, a task outline on the query
  log's track, the lesson in progress kept in localStorage (`nq.lesson.v1`).
  "Pick for me" works at every level. No toasts are left anywhere and
  `@mantine/notifications` is removed.
- **Grading** (`src/db/grade.ts`): columns are lined up by name when every
  reference column is present, so extra columns and a different order pass.
  Otherwise it compares by position as before.
- **SQL formatting** (`src/lib/formatSql.ts`): one-line SQL is laid out over
  several lines, whitespace only. SQL that already has line breaks is left as
  is. **Float cells** show four decimals; the CSV export keeps every digit.
- **Schema browser rebuilt** (`src/components/SchemaViewer/`). It reads
  `src/data/schema.json`, which is generated from the API's schema with
  `uv run python -m app.schema.export` (run from the backend; it also reads row
  counts from `natural-queries-frontend/public/data/*.parquet`).
  `tests/test_schema_export.py` fails if the committed JSON drifts. The Mermaid
  diagram, `mermaid` and `react-zoom-pan-pinch` are gone.
- **Lesson prompts** (`app/story/prompts.py`): every LIMIT needs an ORDER BY
  that fixes the rows, and depths are in feet. Not verified that Render has
  redeployed the API with this; the live lesson seen after the merge had an
  ORDER BY but no unique tiebreak.
- **Playwright** runs with `PLAYWRIGHT_CHROME_PATH=/home/user/.nix-profile/bin/google-chrome-stable corepack yarn playwright test`,
  outside the Bash sandbox. Frontend CI now also runs the production build.

## Mistakes worth not repeating

- Removing a dependency broke `vite.config.ts` (`manualChunks` named it), and
  the deploy on main failed after PR #10 until PR #11 fixed it. The site stayed
  on the old build meanwhile. CI builds now, but run `yarn build` locally after
  any dependency change.
- `git rm` stages the deletion at once, so the next `git commit` takes it even
  if you staged other paths for an unrelated commit. Two commits on main carry
  deletions that belong to their neighbour. Commit with explicit paths
  (`git commit -- <paths>`) when a deletion is staged.
- GitHub Pages caches `index.html` for 10 minutes. A live check straight after
  a deploy can see the old build; confirm with
  `curl -s https://naturalqueries.parsaj.dev/ | grep -o 'assets/index-[^"]*'`.
- Screenshots: write a temporary spec in `e2e/` (mock `**/health`,
  `**/providers` and the API routes), run it with the command above, delete it.

## Still true from earlier sessions

- **The eval** lives in `natural-queries-backend/evals/` (read its README).
  Live API 69/70, holdout 20/20 on 2026-12-10. Never tune the prompt against
  holdout questions. Re-run after any `/generate` prompt or model change:
  deploy, then
  `uv run python -m evals.run --api https://natural-queries-api.onrender.com --out evals/results/live.json`
  and `uv run python -m evals.report`, commit both outputs. This session did
  not touch the `/generate` prompt, so the numbers stand.
- **The Groq key in keyvault (`groq`) is expired.** The live API has its own
  working key in Render. For local work start the API with only
  `GOOGLE_API_KEY` set.
- **Node** is not on PATH: prepend
  `/nix/store/b71pp6v8i9v6cjv6d3qnhbsb29p73bcz-nodejs-24.22.3/bin` (or another
  from `ls -d /nix/store/*-nodejs-24*/bin`), then `corepack yarn ...`.
- The data is in feet and inches. Row count is 9,878,058 across 17 tables.

## Known rough edges

- Both READMEs still say "Story mode" and "Playground" in places, and their
  screenshots predate the v2 interface.
- Integer cells have no thousands separators (175498). Fine for ids, harder to
  read for counts.
- Grading compares floats exactly (`EXCEPT ALL`). Two correct queries that
  average in a different order could differ in the last digits. The eval allows
  0.005.
- `yarn prettier` reports files; it is not in CI and was already like that.
- The parsaj.dev case study
  (`/home/user/Programming/trout-sites/parsaj-dev/src/content/work/natural-queries.mdx`)
  quotes numbers that changed: rows 8.8 million to 9.9 million, backend tests
  131 to 221, frontend 52 unit tests and 4 browser tests, and it can quote the
  accuracy (69 of 70 on 2026-12-10). Not edited from here.

## Open decisions for Parsa

Answers may arrive mid-session. Fold each in as its own commit and never invent
one to close a line.

- A new Groq key in keyvault under `groq`.
- Queue in the live app: needs a free Redis (an Upstash account). Until then
  the site and the case study say the queue is not live.
- Azure: Terraform state storage (`nqtfstatedwjj93`) and Log Analytics exist
  from the earlier deploy test. If the hard rule is exactly $0, confirm in the
  Azure portal that nothing there bills, or say to destroy it.

## Rules that hold

- No em dashes anywhere. Commits carry no AI trailer.
- No claim without a command that backs it. Nothing that costs money.
- Work on a branch off `main`, PR, merge once checks pass. Stage files by path.
