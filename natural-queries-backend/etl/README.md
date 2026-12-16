# ETL: Access (.mdb) to Parquet

Turns the raw `Well_Reports.mdb` (about 2 GB Microsoft Access, JET4) into clean,
typed, compressed Parquet files that the browser loads and queries with
DuckDB-WASM. The database is never queried at request time. The build runs
weekly in GitHub Actions (see "Scheduled rebuild" below) and can be run by hand.

The province publishes the database as a zip, refreshed daily:
<https://groundwater.alberta.ca/WaterWells/Downloads/Well_Reports.zip>
(about 210 MB, `Well_Reports.mdb` inside).

## Prerequisites

- `mdbtools` on the PATH (`mdb-tables`, `mdb-schema`, `mdb-export`).
- The backend's `etl` dependency group: `uv sync --group etl`.
- `Well_Reports.mdb` at the repository root (gitignored, never committed).

## Run it

From `natural-queries-backend/`:

```bash
uv run --group etl python -m etl.extract        # .mdb -> data/raw/*.csv + schema.json
uv run --group etl python -m etl.build_parquet  # CSV -> public/data/*.parquet
uv run --group etl python -m etl.verify --baseline <previous release dir>  # checks + manifest.json
```

Outputs:

- `data/raw/*.csv` at the repo root: intermediate dumps, gitignored. Safe to delete
  after the build.
- `etl/schema.json`: the canonical schema (real table and column names, types,
  and foreign-key relationships), captured from the `.mdb`. Committed; consumed by
  the build step and, later, the backend's schema metadata.
- `natural-queries-frontend/public/data/*.parquet`: the browser-ready artifacts,
  gitignored (rebuilt from the source, not stored in git).

## How it works

**Extract (`extract.py`).** `mdb-export` streams each table row by row, so the
multi-million-row tables never sit in memory. Dates are emitted in ISO form
(`-D`/`-T` strftime flags) so the build can parse them directly. The Access UI
table `SwitchboardItems` is dropped.

**Schema (`schema.py`).** `mdb-schema`'s postgres dialect gives reliable column
types but lowercases identifiers, so the real CamelCase names are read from each
table's export header and matched back to the types. Postgres types map to a
DuckDB cast target and a human-facing Access type (shown in the schema viewer).
`NUMERIC` becomes `DOUBLE`: the measurements and coordinates fit comfortably and
doubles are far lighter in the browser than `DECIMAL`.

**Transform + load (`transform.py`, `build_parquet.py`).** pandas and DuckDB are
used where each is strongest:

- The three huge tables (`Lithologies`, `Analysis_Items`, `Pump_Test_Items`) are
  streamed straight from CSV to Parquet by DuckDB, never materialised in pandas.
- The rest are read into pandas as strings (so ids, postal codes, and leading
  zeros survive), text-cleaned (trim, blank to null), then handed to DuckDB.

Either way the final typed cast happens once in DuckDB from `schema.json`, with
`TRY_CAST` so a single dirty value nulls out instead of failing the run. Output is
zstd Parquet with 100k-row row groups, which lets DuckDB-WASM skip most of a file
via HTTP range requests when a query filters or projects columns.

The build also runs foreign-key integrity checks across the built tables and
prints a size report.

## Scheduled rebuild

`.github/workflows/data-rebuild.yml` runs every Monday (and on demand from the
Actions tab). It costs nothing: public repositories get Actions minutes free,
and the data lives in GitHub Releases.

1. Find the newest `data-*` release and download its `manifest.json` (or, for
   `data-v1`, which predates manifests, its Parquet) as the baseline.
2. Skip if the source zip's ETag matches the baseline's. Otherwise download it,
   extract, and stop if `etl/schema.json` changed: the prompts, lessons and
   eval are written against that schema, so a change upstream needs a person.
3. Build the Parquet and run `etl.verify`, which fails the run if a table is
   missing, empty, over 95 MB, or lost more than 1% of its rows, or if any
   foreign key has more orphan rows than before. It writes `manifest.json`:
   rows and bytes per table, orphans per key, and the source URL, date and
   SHA-256.
4. Publish `data-<source date>` with the Parquet and the manifest, keep the
   newest four such releases (and `data-v1`), and start the Deploy workflow.

Deploy takes the newest `data-*` release, sets the schema browser's row counts
and the data date shown on the site from its manifest, and serves the manifest
at `/data/manifest.json`. If any check fails, nothing is published and the site
keeps the previous data.

## Data check (after each rebuild)

`.github/workflows/data-check.yml` runs Mondays at 10:30 UTC, an hour after the
rebuild, and on demand. It runs `etl/live_check.py` (standard library only,
tests in `tests/test_live_check.py`) against what is live:

| check | passes when |
| --- | --- |
| rebuild | the latest Data rebuild run succeeded and started within 8 days |
| api | the live API's `/health` says `ok` |
| rows | the live manifest's `total_rows` matches its tables, is at least 90% of 9,931,790 (the 2026-12-10 build), and no table is empty |
| parquet | all 17 Parquet files are served, each at the byte size the manifest says |
| fresh | built within 45 days, and not from an older download than the province had published before the build started |

On any failure it opens an issue labelled `data-check` (or comments on the open
one), which emails the repo owner, then fails the run, which emails too. When
the check passes again it closes the issue. It never rebuilds anything.

To prove the alert still reaches a person, run it from the Actions tab (or
`gh workflow run data-check.yml -f simulate_failure=true`): it adds a failing
check and opens an issue labelled `data-check-test`. Close that issue by hand.

## Results (last build)

- 17 data tables, about 8.9M rows total.
- All 13 foreign-key relationships: 0 orphan rows.
- Total Parquet: about 84 MB (largest single file about 16 MB).

Because the full dataset compresses to about 84 MB with every file under ~17 MB,
the Parquet is served directly as GitHub Pages static assets (see the deployment
notes); no object storage or table partitioning is needed.

## Data notes

- Column types come from the real `.mdb`, not guesses. Notably `Drillers.User_ID`
  is a GUID, not text.
- Element symbols in `Analysis_Items` are upper-cased: iron is `FE` (and field
  iron `F_FE`), not `Fe`.
- `Chemical_Analysis.Aquifer` is sparsely populated (about 5k of 116k rows).

- 3,144 rows of `Wells` (0.7%, 2026-12-14) have no `Well_Reports` row. The
  province's file is like that; the import loses none. 1,719 of them sit in runs
  of 10 or more consecutive `GIC_Well_ID`s on one point, and none of those has an
  owner: most likely unused entries. Of the other 1,425, 1,047 have an owner, so
  some may be real wells. They stay in the table; the map counts them apart.
  `count(*) FROM Wells` includes them.
- A `Wells` row is not always a water well: `Type_of_Work` also has test holes,
  core holes and shot holes.

## Map tiles

`etl.build_map` cuts `Wells.parquet` (with `Well_Reports.parquet` beside it) into the files the Map page loads: a coarse
count grid for the whole province and one small gzipped file per 1 by 0.5 degree
tile (about 2 MB in all, fetched only for what is on screen). The deploy workflow
runs it on the data release it ships. Locally:

```sh
uv run --group etl python -m etl.build_map \
  --data ../natural-queries-frontend/public/data \
  --out ../natural-queries-frontend/public/data/map
```
