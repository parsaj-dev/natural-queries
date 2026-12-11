# Handoff

## Card
- Next: plan section 3 is done except the story queue (needs his Upstash Redis). Then deploy the parsaj.dev numbers with the site cutover; the test counts there are now behind (see below).
- Needs him: a free Upstash Redis for the queue, a fresh Groq key in keyvault (still the August one), a yes or no on deleting the Azure leftovers.
- Claims: merged #15 · data rebuild run 48700690199 passed, published data-2026-12-10 · deploy 48701483251 passed
- Start: Opus medium lean: Read docs/PLAN.md and docs/HANDOFF.md, then carry on without waiting for a go. If he has added an Upstash Redis, put the story queue in the live app at $0 (worker inside the web process). Otherwise check the Monday data rebuild ran green, then take small polish from "Known rough edges". Re-run the eval only if the /generate prompt changes. Same bar: a real app, no AI slop, deployed to naturalqueries.parsaj.dev at $0. Run `yarn build` before any frontend PR. Merge your own PRs once checks pass, send screenshots with cx share. Wrap at 200k context with a handoff.

Written 2026-12-10, end of the fifth v2 session. The plan is `docs/PLAN.md`;
this file says where it stopped.

## State

- `main` is at the merge of PR #15 plus this docs PR. Live at
  naturalqueries.parsaj.dev with the API on Render free. Running cost is still $0.
- Live data: release `data-2026-12-10`, 9,931,790 rows (+53,732 on `data-v1`),
  0 orphans on all 13 keys, 84.7 MB. The live manifest is at
  `https://naturalqueries.parsaj.dev/data/manifest.json`.
- Gate on 2026-12-10: backend `uv run --group etl pytest -q` 225 passed.
  Frontend typecheck and lint clean, 58 unit tests, `yarn build` clean.

## Done this session

- **Scheduled data rebuild** (`.github/workflows/data-rebuild.yml`, Mondays
  09:17 UTC and on demand). Source: the province's daily zip at
  `https://groundwater.alberta.ca/WaterWells/Downloads/Well_Reports.zip`
  (214 MB, `Well_Reports.mdb` inside). It skips on an unchanged ETag, stops on
  any change to `etl/schema.json`, builds, runs `etl.verify`, publishes
  `data-<source date>`, keeps four plus `data-v1`, then dispatches Deploy.
  A full run takes about 6 minutes. Details in `natural-queries-backend/etl/README.md`.
- **`etl.verify`**: fails on a missing, empty or >95 MB table, a table down
  more than 1% of its rows, or more orphans on a key than the last build.
  Writes `manifest.json`. Four unit tests in `tests/test_etl.py`.
- **Deploy** takes the newest `data-*` release (not `data-v1` by name), patches
  the schema browser's row counts from its manifest, sets `VITE_DATA_DATE`, and
  serves the manifest.
- **Site**: footer says "as of <date>"; the About limit about the data being a
  hand-run snapshot now names the date and the weekly job.
- parsaj.dev numbers to update before that deploy: back-end tests 221 to 225,
  unit tests 56 to 58. Rows still read 9.9M.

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
- The data is in feet and inches. Row count is 9,931,790 across 17 tables
  (data-2026-12-10); it grows by each weekly rebuild.

## Known rough edges

- Count detection is by name. A computed integer named like a label it does
  not know (say `elevation_band`) gets grouped digits.
- Float grading rounds at two decimals, so two values either side of a
  rounding boundary (1.234999 and 1.235001) still differ. Rare.
- `yarn prettier` reports files; it is not in CI and was already like that.
- GitHub disables scheduled workflows in a repository with no activity for
  60 days. If the repo goes quiet, the rebuild stops until someone re-enables
  it in the Actions tab.
- `data-v1` is still marked "Latest" release; data releases are created with
  `--latest=false`. Deploy and the rebuild sort by creation date, so it does
  not matter, but the repo page shows data-v1 as latest.
- Actions warn that `actions/checkout@v4` and `astral-sh/setup-uv@v5` run on a
  deprecated Node 20; bump them in all workflows together.
- The parsaj.dev case study recording (`nq-ask.mp4`) and its alt text say
  "playground"; re-record from the Ask page some time.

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
