# Handoff

Written 2026-12-10, end of the first v2 session. The plan is `docs/PLAN.md`;
this file says where it stopped.

## Start

Read `docs/PLAN.md`, then this file. Work on a new branch off `main`, PR, merge
when checks pass. Next, in order: (1) the accuracy eval (plan section 2), which
is the number the project and the parsaj.dev case study are missing; (2) rework
the Learn page to match Ask; (3) polish listed under "Known rough edges".

## State

- `main` holds v2 part one (PR #5, merged). Live at naturalqueries.parsaj.dev
  (GitHub Pages) with the API on Render free. Running cost is still $0.
- Done: Ask page with the query log, `POST /generate/stream`, named checks,
  row cap, CSV, share links, local history, How it works page, API wake-up
  indicator, new type and colour system, Story moved to `/learn` (copy and
  colours only).
- Backend: 131 tests pass. Frontend: 33 unit tests pass, lint and build clean.

## Run it locally

- API: `scripts/dev-api.sh` (reads the `groq` and `gemini` keys from keyvault).
- Web: `cd natural-queries-frontend && corepack yarn dev` with Node 24 on PATH.
- Data: `gh release download data-v1 --dir natural-queries-frontend/public/data
  --pattern '*.parquet'` (84 MB, gitignored).

## Known rough edges

- Playwright specs (`e2e/ask.spec.ts`, `e2e/story.spec.ts`) were rewritten for
  the new UI but never run: the project's Chromium is not installed on this
  machine. The same flows were checked by hand. Run them, fix what breaks.
- Locally the Groq key in keyvault is rejected or out of quota, so drafts fall
  through to Gemini (2 to 11 s). The live API is fine: gpt-oss-120b on Groq
  answered in 1.9 s after the deploy. Needs a working local key for the eval.
- Models often return SQL on one line; format it before showing it.
- Float cells show full precision (213.91212121212124); round for display.
- One model answer used `/ 10 * 10` for decades, which is float division in
  DuckDB. That is the kind of wrong answer the eval should catch; consider a
  prompt rule for integer division (`//`).
- Learn page: only retitled and recoloured. It still uses toasts and the old
  panel layout.

## Open decisions for Parsa

- Queue in the live app: needs a free Redis (an Upstash account). Until then
  the site and the case study say the queue is not live.
- Azure: Terraform state storage and Log Analytics exist from the earlier
  deploy test. If the hard rule is exactly $0, confirm in the Azure portal that
  nothing there bills, or destroy it.

## Rules that hold

- No em dashes anywhere. Commits carry no AI trailer.
- No claim without a command that backs it. Nothing that costs money.
