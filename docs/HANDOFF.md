# Handoff

## Card
- Next: plan section 3 is done except the story queue (needs his Upstash Redis) and the scheduled data rebuild. Then deploy the parsaj.dev numbers with the site cutover.
- Needs him: a free Upstash Redis for the queue, a fresh Groq key in keyvault (still the August one), a yes or no on deleting the Azure leftovers.
- Claims: merged #13 · merged #14 · parsaj-dev gate passed e8a4cd6 (local, not deployed)
- Start: Opus medium lean: Read docs/PLAN.md and docs/HANDOFF.md, then carry on without waiting for a go. If he has added an Upstash Redis, put the story queue in the live app at $0 (worker inside the web process), else take the scheduled data rebuild if it can run at $0 (GitHub Actions on a schedule, Release upload). Re-run the eval only if the /generate prompt changes. Same bar: a real app, no AI slop, deployed to naturalqueries.parsaj.dev at $0. Run `yarn build` before any frontend PR. Merge your own PRs once checks pass, send screenshots with cx share. Wrap at 200k context with a handoff.

Written 2026-12-10, end of the fourth v2 session. The plan is `docs/PLAN.md`;
this file says where it stopped.

## State

- `main` is at the merge of PR #14. Live at naturalqueries.parsaj.dev with the
  API on Render free. Running cost is still $0.
- Gate on 2026-12-10: backend `uv run --group etl pytest -q` 221 passed.
  Frontend typecheck and lint clean, 56 unit tests, `yarn build` clean,
  5 Playwright specs passed locally.

## Done this session

- **Counts** (`src/db/format.ts`, `isCountColumn`): computed integer columns
  show grouped digits (175,498). Ids, years, decades, codes and any column
  named like a stored schema column stay plain. The CSV keeps plain numbers.
- **Grading floats** (`src/db/grade.ts`): when the reference has float
  columns, both sides round them to two decimals before `EXCEPT ALL`, the
  eval's 0.005. A Playwright test grades an average written another way; it
  fails with the tolerance off.
- **READMEs**: root, frontend and backend describe Ask, Learn and How it
  works; no "Playground" or "Story mode" left. Screenshots in `docs/img/`
  (`ask.png`, `learn.png`, `schema.png`) were taken with a real streamed answer
  and a real lesson captured from the live API, replayed through a temporary
  Playwright spec (deleted after).
- **parsaj.dev** (`~/Programming/trout-sites/parsaj-dev`, no remote): commit
  `e8a4cd6` on its main (branch `nq-numbers`). 9.9M rows, 221 back-end tests,
  56 unit and 5 browser tests, the eval (69 of 70, holdout 20 of 20), the
  limit about unmeasured accuracy replaced, plan 3.5 updated first as that
  repo's rules require, preview image redrawn. Its gate passed. **Not
  deployed**: that repo deploys only with his yes, and its own handoff has a
  DNS cutover pending; the numbers ship with that deploy.
- **Keep-warm ping: decided against.** See the plan entry. $0 either way, but
  it uses up the workspace's free hours and Render's support discourages it.
- **Queue**: not started. No Upstash or Redis key in keyvault.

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

- Count detection is by name. A computed integer named like a label it does
  not know (say `elevation_band`) gets grouped digits.
- Float grading rounds at two decimals, so two values either side of a
  rounding boundary (1.234999 and 1.235001) still differ. Rare.
- `yarn prettier` reports files; it is not in CI and was already like that.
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
