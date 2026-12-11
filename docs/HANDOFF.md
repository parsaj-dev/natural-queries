# Handoff

## Card
- Next: rebuild the Learn page (`/learn`) to match Ask, then run the Playwright specs, then the two display fixes (format one-line SQL, round floats).
- Needs him: a fresh Groq key in keyvault (the stored one is expired), a free Upstash Redis for the queue, and a yes or no on deleting the Azure leftovers.
- Claims: merged #7 · merged #8
- Start: Opus medium lean: Read docs/PLAN.md and docs/HANDOFF.md, then carry on without waiting for a go. In order: (1) rebuild the Learn page (natural-queries-frontend/src/pages/StoryMode.page.tsx) in the Ask page's style: no toasts, no Tabs/Stepper/Accordion, inline hint and grading feedback, keep the lesson API and src/db/grade.ts, fix "Pick for me" which does nothing above Beginner; (2) run the Playwright specs with the Nix Chrome (executablePath gated on PLAYWRIGHT_CHROME_PATH, never `playwright install`) and fix what breaks; (3) format one-line SQL before showing it and round float cells; (4) re-run the eval if the prompt changes. Same bar: a real app, no AI slop, deployed to naturalqueries.parsaj.dev at $0. Merge your own PRs once checks pass, send screenshots with cx share. Wrap at 200k context with a handoff.

Written 2026-12-10, end of the second v2 session. The plan is `docs/PLAN.md`;
this file says where it stopped.

## What the next session is for

Building. Plan section 1: the Learn page and the schema browser/mobile check.
Then the rough edges below.

## State

- `main` is at the merge of PR #8. Tree clean, no open PRs. Live at
  naturalqueries.parsaj.dev (GitHub Pages) with the API on Render free.
  Running cost is still $0.
- Done this session: the accuracy eval (plan section 2 is now fully ticked),
  four prompt rules and corrected schema notes that came out of it, the
  measured-accuracy section on the About page, the row count correction.
- Gate as run on 2026-12-10: backend `uv run --group etl pytest -q` 219 passed,
  `ruff check app tests evals` clean. Frontend 33 unit tests passed, `yarn lint`
  and `yarn build` clean. `yarn prettier` reports 27 files; it is not in CI and
  was already like that.

## Already built, do not rebuild

- **The eval** lives in `natural-queries-backend/evals/`. Read its `README.md`.
  `questions.toml` (70 questions, 20 marked `split = "holdout"`), `run.py`
  (asks `POST /generate`, runs both queries on the Parquet, compares),
  `compare.py` (the matching rules, pinned by `tests/test_eval_compare.py`),
  `report.py` (writes `evals/RESULTS.md` and
  `natural-queries-frontend/src/data/eval.json`, which the About page renders).
- Numbers on 2026-12-10: live API 69/70 (58/70 before the prompt rules), 20/20
  on the holdout. Gemini 3.1 Flash Lite alone 70/70. The one live miss is
  `sodium-by-lab` (gpt-oss matched `'AE'` exactly and missed six rows spelled
  `'ae'`).
- **Never tune the prompt against holdout questions.** If a holdout question
  fails, fix the general cause or leave it failing. Dev failures are fair game.
- To re-run after a prompt or model change: deploy, then
  `uv run python -m evals.run --api https://natural-queries-api.onrender.com --out evals/results/live.json`
  and `uv run python -m evals.report`, commit both outputs.

## Things this session learned that the repo does not say elsewhere

- **The Groq key in keyvault (`groq`) is expired** (Groq answers
  `expired_api_key`), and the stored value is the key pasted twice. The live
  API has its own working key in Render. For local work use the Gemini key:
  start the API with only `GOOGLE_API_KEY` set and pass
  `--model gemini-3.1-flash-lite` to the eval. `scripts/dev-api.sh` still
  exports the dead Groq key, which only costs a failed call per request.
- **Groq's free tier is small.** The prompt is about 3,200 tokens, so
  gpt-oss-120b runs out within a couple of dozen questions and the API falls
  back to Gemini. The live eval was answered 25 by gpt-oss, 45 by Gemini. The
  About page says so. A pure gpt-oss number is not obtainable on the free tier
  in one sitting.
- **The data is in feet and inches, not metres.** Calgary wells have a median
  elevation of 3,430. The schema notes and prompt now say feet.
- **Row count is 9,878,058**, not 8.8 million. Fixed on Ask, About and the
  README.
- The result cache stores a fallback model's answer under the requested
  model's key, so a repeat question reports `cached` with the fallback's SQL.
  Harmless, but it means the eval cannot be repeated against one live process
  to get fresh answers. A deploy clears it.
- **Playwright on this machine (NixOS):** the downloaded Chromium cannot run.
  Use `/home/user/.nix-profile/bin/google-chrome-stable` through
  `launchOptions.executablePath` (with `--no-sandbox`), set only when an env
  var such as `PLAYWRIGHT_CHROME_PATH` is present so CI is unaffected. Chrome
  must be started outside the Bash sandbox. The Playwright MCP server works for
  screenshots without any of this.
- **Node** is not on PATH. `ls -d /nix/store/*-nodejs-24*/bin` and prepend one
  that holds a real `node` (this session used
  `/nix/store/b71pp6v8i9v6cjv6d3qnhbsb29p73bcz-nodejs-24.22.3/bin`), then
  `corepack yarn ...`.

## Notes for the Learn page rebuild

Read while planning it, not yet acted on:

- `src/pages/StoryMode.page.tsx` is 813 lines of Mantine Tabs, Stepper,
  Accordion, Timeline, Alert and toasts. The Ask page (`Ask.page.tsx`,
  `Ask.module.css`) is the model to follow: plain sections, the query log
  strip, inline errors, `SqlEditor`, `ResultsPanel`.
- The hint, the grading verdict, run errors and "API unreachable" are all
  toasts today. They belong inline next to the editor.
- `getRandomSelection` in `src/API/StoryModeAPI.ts` returns empty lists for
  Intermediate and Advanced, so "Pick for me" silently does nothing there. The
  unused `schemaElements` and `sqlSkills` exports in that file are dead.
- `src/db/grade.ts` insists on the same column count as the solution. The
  eval's rule (extra columns allowed) is kinder; consider matching it.
- `e2e/story.spec.ts` depends on the button names "Pick for me", "Write the
  lesson", "Execute Query", the placeholder "Write your SQL query here" and the
  text "Correct!". Update the spec with the page.
- Lesson prompts in `natural-queries-backend/app/story/prompts.py` have not
  been checked for the metres claim or the new prompt rules.

## Known rough edges

- Playwright specs have still never been run (see above for how).
- Models often return SQL on one line; format it before showing it.
- Float cells show full precision (213.91212121212124); round for display.
- Schema browser not restyled; mobile layout not checked at 390px.
- The parsaj.dev case study
  (`/home/user/Programming/trout-sites/parsaj-dev/src/content/work/natural-queries.mdx`)
  quotes numbers that changed: rows 8.8 million to 9.9 million, backend tests
  131 to 219, and it can now quote the accuracy (69 of 70 on 2026-12-10). Not
  edited from here.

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
