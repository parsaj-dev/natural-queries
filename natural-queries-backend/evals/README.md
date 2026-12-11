# Accuracy eval

How often does the API turn a question into SQL that returns the right answer?
This folder holds the question set, the runner that measures it and the saved
runs. The current numbers are in [RESULTS.md](RESULTS.md).

## What is measured

Execution accuracy. For each question the runner:

1. asks the API for SQL with `POST /generate`, the same call the web app makes;
2. runs that SQL against the real Parquet files (about 10 million rows) with
   DuckDB;
3. runs the hand-written reference SQL for the question the same way;
4. marks the question correct only if the two results match.

Passing the API's own validation is not enough. A query that parses, binds and
runs but counts the wrong thing is scored `wrong_result`.

Two results match when they hold the same rows. Row order, column order and
column names are ignored, and the generated query may return extra columns.
Numbers match within 0.005, so rounding to two decimals is fine and anything
larger is not. The rules live in `compare.py` and are pinned by
`tests/test_eval_compare.py`.

Each question ends in one of five states:

| State | Meaning |
| --- | --- |
| `correct` | Same answer as the reference. |
| `wrong_result` | Valid SQL that ran, different answer. |
| `runtime_error` | Passed validation, failed on the real data. |
| `no_valid_sql` | The API gave up after its repair attempts (HTTP 422). |
| `api_error` | No answer from the API after four tries (provider outage or rate limit). |

Every state other than `correct` counts against the score.

## The questions

`questions.toml` has 70 questions in six categories (basic, aggregate, join,
date, domain, advanced) and two splits:

- **dev** (50): failures here may be used to improve the prompt and the schema
  notes.
- **holdout** (20): written after the first dev run and before any prompt
  change. The prompt is never tuned against them. They lean toward the kinds of
  mistake the first run exposed (text case, NULL handling, integer division,
  one row versus a ranked list), so they are harder than the dev set on
  purpose.

Questions are written to have one defensible answer. Where two careful people
could disagree, the question says which reading it wants. That makes the set
easier than free-form questions from real users, and the score should be read
with that in mind.

A reference query that turns out to be wrong gets fixed, with a comment in
`questions.toml`, and saved runs are scored again with `--rescore`.

## Running it

The Parquet files are not in git. Fetch them once:

```sh
gh release download data-v1 --dir natural-queries-frontend/public/data --pattern '*.parquet'
```

Then, from `natural-queries-backend/`:

```sh
# Check every reference query runs and look at its answer.
uv run python -m evals.run --check

# Against a local API (scripts/dev-api.sh) or the live one.
uv run python -m evals.run --api http://localhost:8000 --out evals/results/local.json
uv run python -m evals.run --api https://natural-queries-api.onrender.com \
    --out evals/results/live.json

# One model, one split, or a few questions.
uv run python -m evals.run --model gemini-3.1-flash-lite --split holdout
uv run python -m evals.run --only reports-by-decade,red-deer-companies

# Score a saved run again after correcting a reference, then rebuild the report.
uv run python -m evals.run --rescore evals/results/live.json
uv run python -m evals.report
```

The runner waits 2.2 seconds between questions to stay under the API's rate
limit, so a full run takes five to fifteen minutes depending on the model.

## Retrieval comparison

`--retrieval whole|keyword|vector|hybrid` sends that schema retrieval mode with
every request. `python -m evals.retrieval` scores table coverage and prompt size
per mode without a model, and `python -m evals.retrieval_report` builds
[RETRIEVAL.md](RETRIEVAL.md) and the web app's summary from both.

```sh
for m in whole keyword vector hybrid; do
  uv run python -m evals.run --api https://natural-queries-api.onrender.com \
      --model gemini-3.1-flash-lite --retrieval $m --out evals/results/retrieval-$m.json
done
uv run python -m evals.retrieval --database "$DATABASE_URL" --out evals/results/retrieval.json
uv run python -m evals.retrieval_report
```

## Reading a result file

Each file in `results/` records the API it ran against, the commit, a summary
(overall, per split, per category, per model that answered) and, for every
question, the SQL the API returned and how it was scored. The model is recorded
per question because the API falls back to another provider when the first one
is rate limited, so one run can mix models.
