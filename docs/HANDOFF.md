# Handoff

## Card
- Next: plan section 3 is done except the story queue (needs his Upstash Redis). Then deploy the parsaj.dev numbers with the site cutover (see below). Check that the first scheduled rebuild (Monday 2026-12-14, 09:17 UTC) ran green.
- Needs him: a free Upstash Redis for the queue, a fresh Groq key in keyvault (still the August one), a yes or no on deleting the Azure leftovers.
- Claims: merged #17, #18, #19 · deploys 48702860407 and 48703596234 passed · rebuild dispatch 48703499573 skipped on an unchanged source, as it should
- Start: Opus medium lean: Read docs/PLAN.md and docs/HANDOFF.md, then carry on without waiting for a go. If he has added an Upstash Redis, put the story queue in the live app at $0 (worker inside the web process). Otherwise check the Monday data rebuild ran green, then take small polish from "Known rough edges". Re-run the eval only if the /generate prompt changes. Same bar: a real app, no AI slop, deployed to naturalqueries.parsaj.dev at $0. Run `yarn build` before any frontend PR. Merge your own PRs once checks pass, send screenshots with cx share. Wrap at 200k context with a handoff.

Written 2026-12-10, end of the sixth v2 session. The plan is `docs/PLAN.md`;
this file says where it stopped.

## State

- `main` is at the merge of PR #19. Live at naturalqueries.parsaj.dev with the
  API on Render free. Running cost is still $0.
- Live data: release `data-2026-12-10` (now marked Latest), 9,931,790 rows,
  0 orphans on all 13 keys, 84.7 MB. Manifest at
  `https://naturalqueries.parsaj.dev/data/manifest.json`.
- Gate on 2026-12-10: frontend typecheck and lint clean, 59 unit tests,
  `yarn build` clean. Backend untouched this session (225 passed last session).
- No Upstash Redis yet (not in keyvault or the repo secrets), so the queue
  stays off. No scheduled rebuild has fired yet: the first is Monday.

## Done this session

- **Actions on Node 24** (#17): every workflow action moved to its current
  major. `astral-sh/setup-uv` has no floating major tags since v8, so it is
  pinned to `v10.4.2`; bump it by hand. `setup-node` v5+ would cache by the
  `packageManager` field before Corepack is on, so `package-manager-cache:
  false` is set. No "Node.js 20 is deprecated" warnings left in any run.
- **Digit grouping by origin** (#18): results keep the SQL that ran, and an
  integer column gets grouped digits only if that SQL shows it comes from
  `count()` or `sum()` (`format.ts`, `aggregateAliases`). `elevation_band`
  now reads 1000, the counts beside it 1,434. A count renamed again through a
  CTE (`SELECT n AS wells FROM t`) shows plain digits; that is fine.
- **Latest release** (#19): the rebuild creates each data release with
  `--latest`; `data-2026-12-10` was marked Latest by hand.
- parsaj.dev numbers to update before the cutover deploy: back-end tests 221 to
  225, unit tests 56 to 59. Rows still read 9.9M.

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
  `**/providers` and the API routes; a 404 fallback needs
  `{ detail: 'Not Found' }`), run it with
  `PLAYWRIGHT_CHROME_PATH=$HOME/.nix-profile/bin/google-chrome-stable corepack yarn playwright test <spec>`,
  delete it. Port 5173 is often held by another project's dev server, which
  the config reuses: copy the config with another port and pass `-c`.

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

- Float grading rounds at two decimals, so two values either side of a
  rounding boundary (1.234999 and 1.235001) still differ. Rare.
- `yarn prettier` reports files; it is not in CI and was already like that.
- GitHub disables scheduled workflows in a repository with no activity for
  60 days. If the repo goes quiet, the rebuild stops until someone re-enables
  it in the Actions tab.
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
