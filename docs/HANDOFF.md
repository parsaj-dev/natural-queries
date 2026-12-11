# Handoff

## Card
- Next: Parsa's ask (plan section 0). The Tables map shipped; now the UI pass on Ask, Learn and How it works from the list below, then before and after shots (phone and laptop, both themes) with cx share. After that: the story queue once he adds Upstash, and the parsaj.dev numbers.
- Needs him: a free Upstash Redis for the queue, a fresh Groq key in keyvault (still the August one), a yes or no on deleting the Azure leftovers.
- Claims: merged #17, #18, #19, #20 · deploys 48702860407, 48703596234 and 48705177670 passed · rebuild dispatch 48703499573 skipped on an unchanged source, as it should
- Start: Opus medium lean: Read docs/PLAN.md and docs/HANDOFF.md, then carry on without waiting for a go. First Parsa's UI ask (plan section 0): the UI pass on Ask, Learn and How it works from the handoff's list, keeping flows that work, light and dark, phone and laptop, no AI slop; fix UX that truly hurts and say why. Then send before and after shots (phone and laptop, both themes) with cx share; the before shots are described in the handoff. If he has added an Upstash Redis, then put the story queue in the live app at $0. Re-run the eval only if the /generate prompt changes. Same bar: a real app, deployed to naturalqueries.parsaj.dev at $0. Run `yarn build` and `yarn lint` before any frontend PR. Merge your own PRs once checks pass. Wrap at 200k context with a handoff.

Written 2026-12-10, end of the sixth v2 session. The plan is `docs/PLAN.md`;
this file says where it stopped.

## State

- `main` is at the merge of this handoff PR, after #20. Live at
  naturalqueries.parsaj.dev with the API on Render free. Running cost is $0.
- Live data: release `data-2026-12-10` (marked Latest), 9,931,790 rows,
  0 orphans on all 13 keys, 84.7 MB.
- Gate on 2026-12-10: frontend typecheck, lint (eslint and stylelint) clean,
  59 unit tests, `yarn build` clean. Backend untouched this session (225).
- No Upstash Redis yet (not in keyvault or the repo secrets). The first
  scheduled rebuild fires Monday 2026-12-14, 09:17 UTC: check it.

## The UI pass: what the before shots showed

Before shots (2026-12-10, from main before #20) were taken with the spec
below. What to fix, in order of what it costs a visitor:

1. **Phone order on Ask hurts**: after asking, the query log and the history
   come before the SQL and the rows, so the answer is a long scroll down. Put
   the content first on narrow screens (CSS `order`), the log after.
2. **Results table**: a 4-digit `decade` column stretches across half the
   panel and is right-aligned far from its label. Size columns to content
   (`width: auto`, max width), and consider a thin in-cell bar behind count
   columns (the counts already know they are counts: `isCountColumn`).
3. **SQL box** is a flat grey block. Give it a real code surface (line
   numbers, a darker panel in both themes) and keep the token colours.
4. **Header**: not sticky; the Tables panel is sticky at `top: 5rem` and
   would sit better under a sticky header with a blurred backdrop.
5. **Ask button** in dark mode is light blue with white text: low contrast.
6. **Query log**: good idea, little weight. Timing bars scaled to the
   slowest step, and entries that arrive in (motion that shows progress).
7. **Learn** and **How it works**: consistent section rhythm with Tables
   (eyebrow, headline, lede); the About "path of a question" boxes could use
   the family colours. The Learn shot caught only the loader: wait for the
   h1 (the spec now does).
8. Tokens added in #20 to reuse: `--nq-line-strong`, `--nq-selected`,
   `--nq-shadow`, and the family colours `--nq-core`, `--nq-people`,
   `--nq-construction`, `--nq-samples` (light and dark in `global.css`).

## Done this session

- **Actions on Node 24** (#17): every workflow action moved to its current
  major. `astral-sh/setup-uv` has no floating major tags since v8, so it is
  pinned to `v10.4.2`; bump it by hand. `setup-node` v5+ would cache by the
  `packageManager` field before Corepack is on, so `package-manager-cache:
  false` is set. No "Node.js 20 is deprecated" warnings left.
- **Digit grouping by origin** (#18): an integer column gets grouped digits
  only if the SQL that ran shows it comes from `count()` or `sum()`
  (`format.ts`, `aggregateAliases`).
- **Latest release** (#19): each data release is created with `--latest`.
- **Tables page** (#20): `src/pages/Tables.page.tsx`,
  `src/components/SchemaMap/` (`layout.ts` holds hand-placed positions, the
  families, the edges and port spreading; `SchemaMap.tsx` is the SVG;
  `TableDetail.tsx` the panel with sample rows). Two implied links
  (Analysis_Items.Element_Symbol to Elements, Driller_Drilling_Company.Driller_ID
  to Drillers) are dashed and labelled "by value"; the schema does not declare
  them. The lede counts 18 joins (declared edges); About's "13 foreign keys"
  is the orphan check's count. Different things, both true.
- parsaj.dev numbers to update before the cutover deploy: back-end tests 221 to
  225, unit tests 56 to 59, and the case study could mention the Tables map.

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
- Screenshots: `natural-queries-frontend/e2e/zz-shots.spec.ts` and
  `zz-pw.config.ts` (port 5199) are left untracked on purpose: every page at
  1440 and 390 wide, light and dark, with the API mocked. Run
  `SHOTS_DIR=<dir> [SHOTS_ONLY=tables,ask-result] PLAYWRIGHT_CHROME_PATH=$HOME/.nix-profile/bin/google-chrome-stable corepack yarn playwright test -c zz-pw.config.ts e2e/zz-shots.spec.ts --workers 4`.
  Never commit them. Port 5173 is often held by another project's dev server,
  which the stock config would reuse. A 404 fallback mock needs
  `{ detail: 'Not Found' }`.
- `yarn lint` runs eslint then stylelint and stops at the first failure, so a
  local eslint error hides stylelint errors (#20 failed CI on rem precision
  that way). Run `corepack yarn stylelint` on its own too.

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
