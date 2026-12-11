# Handoff

## Card
- Next: the planned work is done (queue live #26, Learn lesson view #30, parsaj.dev numbers handed to the site's own run). Left: check the first scheduled data rebuild (Monday 2026-12-14, 09:17 UTC), and on phones the Learn toolbar wraps its three text buttons unevenly.
- Needs him: nothing.
- Claims: merged #30 · gate passed (typecheck, lint, stylelint, 74 unit tests, build) · deploy of ee40160 live (Learn bundle has the new strings)
- Start: Opus medium lean: Read docs/PLAN.md and docs/HANDOFF.md. Check the Monday rebuild ran (`gh run list --workflow data-rebuild.yml`) and the live row count moved. Otherwise nothing is queued: ask Parsa what next. Same bar: a real app at $0, `yarn build`, `yarn lint` and `yarn stylelint` before any frontend PR, merge your own once checks pass.

## Done 2026-12-11: the Learn lesson view (#30)

- First shots of a lesson, from a mocked two-chapter course seeded into
  `localStorage` (`nq.lesson.v1`) in the untracked shots spec
  (`learn-lesson`, `learn-lesson-ref`).
- Lesson head gets the eyebrow (level, chapters, tasks). The hint is a dashed
  blue note under the toolbar (it was a sand box that read like the Not yet
  verdict); the verdict now sits next to the results. Outline is sticky on
  wide screens; solved chips carry a tick on phones; chapter goals get a label.
- parsaj.dev: the site's own run ("Refresh every project on parsaj.dev") owns
  `trout-sites/parsaj-dev` and wrote the Natural Queries numbers itself
  (240 back-end, 74 front-end unit, 5 browser tests; eval 70/70; queue live;
  Tables section). Do not edit that repo from here.

Written 2026-12-10, end of the seventh v2 session. The plan is `docs/PLAN.md`;
this file says where it stopped.

## State

- `main` is at the merge of this handoff PR, after #22. Live at
  naturalqueries.parsaj.dev with the API on Render free. Running cost is $0.
- Live data: release `data-2026-12-10` (marked Latest), 9,931,790 rows.
- Gate on 2026-12-10: frontend typecheck, eslint, stylelint clean, 59 unit
  tests, `yarn build` clean. Backend untouched (225).
- Story queue is live since 2026-12-11 (#26): Upstash Redis in us-west-2, worker inside the API on Render (Oregon), `/health` says `story_queue: embedded`. See `docs/decisions/0001-story-queue-in-the-web-process.md`. The first scheduled rebuild fires Monday 2026-12-14,
  09:17 UTC: check it.

## Done this session: the UI pass (#22)

- **Ask**: on screens under 56em the SQL and rows come before the query log
  once a question is answered (`data-asking` on `.workspace`, `.side` is
  `display: contents` there). While asking, the log leads: it is the progress.
- **ResultsPanel** is `width: fit-content` (min 30rem, max 100%), so it hugs
  its columns. Columns take an optional `bar(row)` (0 to 1); Ask sets it for
  count columns (`isCountColumn`) with more than one row.
- **SqlEditor** has a line-number gutter and a dark surface in both themes:
  tokens `--nq-code-panel`, `-gutter`, `-edge`, `-ink`, `-soft`, `-keyword`,
  `-string`, `-number` in `global.css`. Learn's read-only `Sql` block uses the
  same tokens, since it borrows the editor's token classes. Anything else
  that renders those classes must sit on `--nq-code-panel`.
- **QueryLog** sits in a panel; timing bars share the slowest step's scale.
- **Header** is sticky with a blurred backdrop above 40em, static on phones.
- **Dark filled buttons** take `--nq-paper` ink (`global.css`). Mantine's
  theme `autoContrast` did not reach a Button without a color prop, and a
  default-variant Button has no `data-variant` attribute, hence the selector.
- **How it works**: eyebrow and headline at the Tables scale, a section rail
  (`.section` grid, sticky h2) above 64em, facts four across, numbered steps
  in the family colours (one column with a where label under 36em), bars
  under the eval tallies. **Learn**: same head, picked rows marked.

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
- `yarn prettier --write <files>` does not format only those files: the
  script already names `**/*.{ts,tsx}`, so it rewrote 31 files. The repo is
  not prettier-formatted; never run it to tidy. Use `npx prettier --write
  <file>` if ever needed, and check `git status` after.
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
- **The Groq key in keyvault (`groq`) is fresh (2026-12-11)** and the same key is set in Render. (Replaces the note that it was expired.)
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

- ~~Azure leftovers~~ Resolved 2026-12-11: Parsa said delete if nothing
  depends on them. Deleted `nq-rg` (Container App copy of the API, its
  environment, Log Analytics, budget and cost-guard) and `nq-tfstate-rg`
  (state storage `nqtfstatedwjj93`), and the repo variable
  `TF_STATE_STORAGE_ACCOUNT` so the PR plan step skips instead of failing.
  Kept: `azure-signup-rg` (Azure's own free-account record, not ours), the
  OIDC app registration and the `AZURE_*` variables (free; they let the
  workflow rebuild it). See `deploy/terraform/README.md`.

## Rules that hold

- No em dashes anywhere. Commits carry no AI trailer.
- No claim without a command that backs it. Nothing that costs money.
- Work on a branch off `main`, PR, merge once checks pass. Stage files by path.
