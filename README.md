# Natural Queries

Ask a question about Alberta's groundwater in plain English, get correct SQL back,
and run it on real data, all in the browser.

Natural Queries turns ~9.9 million rows of Alberta water-well records (a 2 GB
Microsoft Access database) into a fast, private, in-browser SQL sandbox, paired with
a Python backend that translates natural language into validated SQL.

Live at [naturalqueries.parsaj.dev](https://naturalqueries.parsaj.dev). Four pages:

- **Ask** - type a question and watch it move through the pipeline in the query
  log: schema read, SQL drafted, three checks, run in your browser, with real
  timings. The SQL is editable, results run on their own, and each question
  gets a shareable link and a CSV download.
- **Map** - every well record in the province, zoomable down to the half-mile survey
  grid many of the records are pinned to. Each point says how many wells share it.
- **Learn** - pick tables, skills and a level, and the API writes a short
  lesson. Your answer is graded by running it and the reference query in the
  browser and comparing the rows, so a different but correct query passes.
- **How it works** - the architecture, the measured accuracy, and the limits.

The schema browser (17 tables, row counts, what joins to what) opens from Ask
and Learn.

![Ask: a question, the query log with real timings, the checked SQL and its rows](docs/img/ask.png)

![Learn: a lesson task graded as correct, with the rows it returned](docs/img/learn.png)

![The schema browser with the Wells table open](docs/img/schema.png)

### Accuracy

70 questions with reference SQL (20 held out from any prompt work) are sent
through the live API and scored by comparing result sets on the real Parquet.
The current run is in
[natural-queries-backend/evals/RESULTS.md](natural-queries-backend/evals/RESULTS.md);
the questions, the scorer and every saved run are in
[natural-queries-backend/evals](natural-queries-backend/evals/README.md).

### Schema retrieval, measured

Four ways of choosing which tables go in the prompt were run through the same
70 questions on the live API: the whole schema, keyword overlap, vector search
(each table's description embedded with `bge-small-en-v1.5` inside the API and
searched with **pgvector** on a free Neon Postgres), and a hybrid of the two
rankings by reciprocal rank fusion. Whole, keyword and hybrid all scored 70/70;
vector alone 69/70 (the miss came from a fallback model, with the needed table
in its prompt). The live API uses the hybrid, which sends about 19% less schema
than the whole thing. The table, the model mix, the misses and the method are in
[natural-queries-backend/evals/RETRIEVAL.md](natural-queries-backend/evals/RETRIEVAL.md).

## How it works

```
┌────────────────────────────────────────────────────────────────────┐
│  BROWSER  (static site on GitHub Pages)                            │
│                                                                    │
│   React / Mantine UI                                               │
│      ├─ DuckDB-WASM ── runs ALL SQL locally over Parquet files     │
│      │                  (and grades Learn answers by comparing     │
│      │                   result sets)                              │
│      └─ POST /generate/stream, /story ──────┐                      │
└─────────────────────────────────────────────┼──────────────────────┘
                                               │ HTTP/JSON (optional BYO key)
┌──────────────────────────────────────────────▼─────────────────────┐
│  BACKEND  (Python / FastAPI on Render)                             │
│   /generate : question ─> agentic pipeline ─> validated SQL        │
│                 ├─ schema retrieval (RAG)                          │
│                 ├─ multi-provider LLM (Gemini / Groq / Claude)     │
│                 └─ generate ─> validate (sqlglot+DuckDB) ─> repair │
│   /generate/stream : the same, one event per pipeline stage        │
│   /story     : write Learn lessons with runnable reference queries │
│   /providers : list selectable models                              │
└────────────────────────────────────────────────────────────────────┘

   BUILD TIME:  Well_Reports.mdb (2 GB) ──ETL──> Parquet (84 MB, 17 files)
```

The database lives in the browser. The backend never stores or queries the well
data; it only generates SQL, which the browser executes. That keeps hosting at $0 (a
static site plus a small stateless API on a free tier) and makes every session a
private sandbox. The free API sleeps when idle; the site wakes it on page load and
says so while it wakes.

### The four ideas

- **ETL** turns the 2 GB Access database into clean, compressed Parquet the browser
  can load (`mdbtools` -> pandas/DuckDB -> zstd Parquet).
- **DuckDB-WASM** is a real SQL engine running inside the browser, range-fetching
  only the columns and row groups a query touches.
- **RAG** selects the relevant slice of the schema for a question before prompting
  the model: keyword and pgvector embedding rankings fused, measured against the
  whole schema on the eval (same accuracy, smaller prompt).
- **Agentic pipeline** generates SQL, validates it against the schema (parse,
  read-only check, and a DuckDB bind-check), and loops back to fix errors before
  returning it.

## Tech

| Area | Choice |
|---|---|
| Frontend | Vite, React, TypeScript, Mantine |
| In-browser SQL | DuckDB-WASM over Parquet |
| Backend | Python, FastAPI |
| LLM providers | Google AI Studio (Gemini), Groq, Anthropic (Claude), with optional bring-your-own-key |
| Validation | sqlglot + DuckDB bind-check |
| Tests | pytest (backend), Vitest + React Testing Library + Playwright (frontend) |
| Hosting | GitHub Pages (frontend) + Render (backend) |

## Layout

```
natural-queries/
├── natural-queries-frontend/   Vite + React app, DuckDB-WASM data layer
├── natural-queries-backend/    FastAPI service: schema, providers, pipeline, lessons
│   ├── etl/                    Access-to-Parquet build
│   └── evals/                  the 70-question accuracy eval
├── docs/DEPLOYMENT.md          deployment runbook
└── render.yaml                 backend deploy blueprint
```

Each half has its own README with the details:
[frontend](natural-queries-frontend/README.md),
[backend](natural-queries-backend/README.md),
[ETL](natural-queries-backend/etl/README.md).

## Run it locally

Backend (Python 3.12+, [uv](https://docs.astral.sh/uv/)):

```sh
cd natural-queries-backend
uv sync
cp .env.example .env            # add GROQ_API_KEY and/or GOOGLE_API_KEY
uv run uvicorn app.main:app --reload --port 8000
```

Frontend (Node 24, Yarn 4 via Corepack):

```sh
cd natural-queries-frontend
yarn install
yarn dev                        # defaults to the backend at http://localhost:8000
```

The Parquet data is produced by the ETL from the source `.mdb` (see the ETL README)
and lands in `natural-queries-frontend/public/data/` (gitignored).

## Tests

```sh
# backend
cd natural-queries-backend && uv run --group etl pytest

# frontend unit/component
cd natural-queries-frontend && yarn test

# frontend end-to-end (needs the browser once: npx playwright install chromium)
cd natural-queries-frontend && yarn test:e2e
```

## Deploying

The frontend auto-deploys to GitHub Pages; the backend deploys to Render from
`render.yaml`; the Parquet data is published as a GitHub Release and pulled into the
Pages build. Full steps are in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
