# Plan: Natural Queries v2

Goal: a finished project that reads as a real product, with claims a reader can
check. Hard limit: running cost stays at $0 (GitHub Pages + Render free tier).
This plan is worked across sessions; tick items as they land.

## 0. Now: make it look as good as it is (asked 2026-12-10)

Parsa: the UI hinders how impressive the project is; the UX is fine. Keep the
flows and layouts that work and raise the visual quality: type, spacing,
colour, hierarchy, states, motion where it earns it. No AI slop. Light and
dark, phone and laptop. Fix UX that truly hurts and say why.

- [x] **Tables** (`/tables`, 2026-12-10, PR #20): the schema as a clickable
      map (families, joins, hover lights neighbours), a detail panel with
      columns, joins and 25 sample rows read by DuckDB in the browser, column
      search, `?t=` links, phone list with a bottom sheet. Plain SVG.
- [x] **Diagram view on Tables** (2026-12-11): the entity diagram the first
      version drew with Mermaid, back as plain SVG from `schema.json`. Each
      card lists its keys and first columns, lines run column to column, and
      it pans, zooms and goes full screen. Phones get List, Map and Diagram.
      The site opens light unless the system or a saved choice says dark
      (`index.html`, before first paint).
- [x] **UI pass on Ask, Learn and How it works** (2026-12-10, PR #22):
      answer first on phones (the one UX fix), results that hug their
      columns with count bars, a dark code surface with line numbers, the
      query log in a panel with timing bars, sticky header, readable dark
      buttons; Learn and How it works share the Tables head, About gets a
      section rail and family-coloured steps.
- [x] Before and after shots, phone and laptop, both themes, sent with
      `cx share` (2026-12-10).

## 1. The app (frontend)

Direction: the subject is groundwater well records, so the interface borrows
from a driller's log. One memorable element, the **query log**: a vertical strip
that fills in as a question moves through the pipeline (schema, draft, three
checks, repair, run in the browser), with the real timings. Everything else
stays quiet.

- Tokens: glacial paper `#EEF2F1`, spruce ink `#14262B`, aquifer blue `#0E6BA8`,
  sandstone `#C8963E`, pass `#2F7D5B`, fail `#B4433A`. Light and dark.
- Type: Archivo (variable, wide for headlines) and JetBrains Mono for SQL only.
  Self-hosted, no font CDN.
- Left aligned. No gradient text, no card grid, no toast for every action.

Pages:

- [x] **Ask** (`/`, replaces Playground): question box with real example
      questions, the query log, the SQL (highlighted, editable), results that run
      automatically, row cap, timing, CSV download, real history in localStorage,
      shareable `?q=` link. Removes the mocked history and the dead Saved button.
- [x] **Learn** (`/learn`, replaces Story): same lessons, plainer names, same
      grading (extra columns now allowed), new layout, feedback inline.
- [x] **How it works** (`/about`): the architecture, the measured accuracy, and
      the limits, stated plainly.
- [x] API status: the free API sleeps; wake it on page load and say so while it
      wakes, instead of a silent 30 second wait.
- [x] Schema browser rebuilt from the API's own schema (17 tables, row counts,
      join links); mobile layout checked at 390px.

## 2. The API (backend)

- [x] `POST /generate/stream`: server-sent events for each pipeline stage, so
      the query log shows real progress. `/generate` stays as is.
- [x] Each of the three checks reported by name (parse, read-only, bind).
- [x] **Accuracy eval**: 70 questions with reference SQL (20 held out), run
      through the API and scored by comparing result sets on the real Parquet.
      Lives in `natural-queries-backend/evals/`; the About page reads its
      numbers from the saved run. Re-run it after any prompt or model change.
- [x] Result row cap enforced in the browser, not trusted to the model.

## 3. Later sessions

- [x] Story queue in the live app at $0 (2026-12-11): a free Upstash Redis in
      us-west-2, next to the API on Render in Oregon, and the worker loop inside
      the web process. The Learn page queues and polls; bring-your-own-key
      lessons stay on `/story`.
- [x] Keep-warm ping: decided against (2026-12-10). It would stay at $0, but
      a ping every 14 minutes keeps the service up about 744 of the 750 free
      hours Render grants per workspace each month, and Render's support calls
      that abusing the free tier. The wake-up message stays.
- [x] Scheduled data rebuild (2026-12-10): `data-rebuild.yml` every Monday
      downloads the province's zip, builds and verifies the Parquet against the
      last release, publishes `data-<date>` and redeploys. $0: public-repo
      Actions minutes, data in Releases.
- [x] Data check (2026-12-11): `data-check.yml` runs an hour after each
      rebuild and opens an issue if the rebuild, API, row count, Parquet or
      freshness is off.
- [x] Refresh the README, screenshots and the parsaj.dev case study numbers.
- [x] Display edges: counts with grouped digits, floats graded at two decimals.
- [x] **Retrieval comparison** (2026-12-11, #33 to #35; build 5 of the
      portfolio plan): vector (bge-small-en-v1.5 in-process, pgvector on a free
      Neon Postgres) and hybrid (reciprocal rank fusion with keywords) next to
      whole and keyword, each scored on the 70-question eval against the live
      API and offline for table coverage. Hybrid matched whole at 70/70 with
      about 19% less schema and is the live default; whole is one setting
      away. Results: `natural-queries-backend/evals/RETRIEVAL.md`.

## Rules

- No claim without a way to check it. Numbers come from a command in the repo.
- Nothing that costs money. No paid tiers, no always-on compute.
