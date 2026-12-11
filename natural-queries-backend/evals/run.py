"""Run the accuracy eval against a running API.

    uv run python -m evals.run --api http://localhost:8000 --out evals/results/local.json
    uv run python -m evals.run --check        # only run the reference queries
    uv run python -m evals.run --rescore evals/results/local.json

For every question in ``evals/questions.toml`` the runner asks ``POST
/generate`` for SQL, the same call the web app makes, then executes that SQL and
the reference SQL against the real Parquet files with DuckDB and compares the
two results (see ``evals/compare.py``). Nothing is mocked: a question only
counts as correct if the API's query returns the reference answer on the full
data set.
"""

import argparse
import json
import statistics
import subprocess
import sys
import threading
import time
import tomllib
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import httpx

from evals.compare import results_match

HERE = Path(__file__).parent
DEFAULT_DATA = HERE.parent.parent / "natural-queries-frontend" / "public" / "data"
CATEGORIES = ["basic", "aggregate", "join", "date", "domain", "advanced"]
# "dev" questions may inform prompt changes. "holdout" questions never do.
SPLITS = ["dev", "holdout"]

# The API allows 30 generations a minute per client. Stay under it.
SECONDS_BETWEEN_REQUESTS = 2.2
QUERY_TIMEOUT_SECONDS = 120
# A generated query that returns a table dump is wrong for every question here,
# so there is no reason to pull millions of rows into memory to find that out.
MAX_ROWS = 10_000


def load_questions(path: Path = HERE / "questions.toml") -> list[dict]:
    questions = tomllib.loads(path.read_text())["question"]
    ids = [q["id"] for q in questions]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate question ids in questions.toml")
    for q in questions:
        q.setdefault("split", "dev")
        if q["category"] not in CATEGORIES:
            raise ValueError(f"{q['id']}: unknown category {q['category']!r}")
        if q["split"] not in SPLITS:
            raise ValueError(f"{q['id']}: unknown split {q['split']!r}")
    return questions


def connect(data_dir: Path) -> duckdb.DuckDBPyConnection:
    """An in-memory DuckDB with one view per Parquet file, named like the table."""
    files = sorted(data_dir.glob("*.parquet"))
    if not files:
        raise SystemExit(
            f"no Parquet files in {data_dir}. Download them with:\n"
            f"  gh release download <newest data-* tag> --dir {data_dir} --pattern '*.parquet'\n"
            "(list them with: gh release list)"
        )
    con = duckdb.connect(":memory:")
    for file in files:
        con.execute(f"CREATE VIEW \"{file.stem}\" AS SELECT * FROM read_parquet('{file}')")
    return con


def run_query(con: duckdb.DuckDBPyConnection, sql: str) -> list[tuple]:
    """Run one query with a time limit. Raises duckdb.Error on any failure."""
    timer = threading.Timer(QUERY_TIMEOUT_SECONDS, con.interrupt)
    timer.start()
    try:
        return con.execute(sql.strip().rstrip(";")).fetchmany(MAX_ROWS + 1)
    finally:
        timer.cancel()


def ask(
    client: httpx.Client, api: str, question: str, model: str | None, retrieval: str | None = None
) -> dict:
    """POST /generate, waiting out rate limits and cold starts.

    Returns the response body with an added ``http_status``. A 422 is a real
    answer (the pipeline could not produce valid SQL) and is not retried.
    """
    payload: dict[str, str] = {"question": question}
    if model:
        payload["model"] = model
    if retrieval:
        payload["retrieval"] = retrieval
    last = {"http_status": 0, "detail": "no response"}
    for attempt in range(4):
        try:
            response = client.post(f"{api}/generate", json=payload)
        except httpx.HTTPError as exc:
            last = {"http_status": 0, "detail": f"{type(exc).__name__}: {exc}"}
        else:
            try:
                body = response.json()
            except ValueError:
                body = {"detail": response.text[:300]}
            last = {**body, "http_status": response.status_code}
            if response.status_code in (200, 422):
                return last
        time.sleep(15 * (attempt + 1))
    return last


def evaluate(con: duckdb.DuckDBPyConnection, question: dict, answer: dict) -> dict:
    """Score one API answer against the reference."""
    record = {
        "id": question["id"],
        "category": question["category"],
        "split": question["split"],
        "question": question["question"],
        "sql": answer.get("sql"),
        "model": answer.get("model"),
        "provider": answer.get("provider"),
        "attempts": answer.get("attempts"),
        "cached": answer.get("cached", False),
        "error": None,
    }
    status = answer["http_status"]
    if status == 422:
        return {**record, "status": "no_valid_sql", "error": str(answer.get("detail"))}
    if status != 200:
        return {**record, "status": "api_error", "error": f"{status}: {answer.get('detail')}"}

    reference = run_query(con, question["sql"])
    try:
        generated = run_query(con, answer["sql"])
    except duckdb.Error as exc:
        return {**record, "status": "runtime_error", "error": str(exc).splitlines()[0]}

    record["rows"] = {"reference": len(reference), "generated": min(len(generated), MAX_ROWS)}
    if len(generated) <= MAX_ROWS and results_match(reference, generated):
        return {**record, "status": "correct"}
    return {**record, "status": "wrong_result"}


def rescore(con: duckdb.DuckDBPyConnection, path: Path, questions: list[dict]) -> dict:
    """Score a saved run again without calling the API.

    Used after a reference query is corrected: the SQL the API returned is
    already on file, so the run does not need repeating.
    """
    report = json.loads(path.read_text())
    by_id = {q["id"]: q for q in questions}
    records = []
    for old in report["results"]:
        question = by_id.get(old["id"])
        if question is None:
            continue  # the question was removed from the set
        status = 200 if old["sql"] else (422 if old["status"] == "no_valid_sql" else 0)
        answer = {**old, "http_status": status, "detail": old["error"]}
        records.append({**evaluate(con, question, answer), "latency_ms": old["latency_ms"]})
    return {**report, "summary": summarize(records), "results": records}


def summarize(records: list[dict]) -> dict:
    def tally(rows: list[dict]) -> dict:
        correct = sum(r["status"] == "correct" for r in rows)
        return {"correct": correct, "total": len(rows)}

    statuses: dict[str, int] = {}
    for record in records:
        statuses[record["status"]] = statuses.get(record["status"], 0) + 1
    answered = [r for r in records if r["attempts"]]
    latencies = [r["latency_ms"] for r in answered if not r["cached"]]
    overall = tally(records)
    return {
        **overall,
        "accuracy": round(overall["correct"] / overall["total"], 4) if records else 0.0,
        "statuses": statuses,
        "by_split": _tally_by(records, "split", SPLITS, tally),
        "by_category": _tally_by(records, "category", CATEGORIES, tally),
        "by_model": _tally_by(answered, "model", sorted({r["model"] for r in answered}), tally),
        "valid_first_try": sum(r["attempts"] == 1 for r in answered),
        "needed_repair": sum(r["attempts"] > 1 for r in answered),
        "median_latency_ms": round(statistics.median(latencies)) if latencies else None,
    }


def _tally_by(records: list[dict], field: str, values: list[str], tally) -> dict:
    groups = {value: [r for r in records if r[field] == value] for value in values}
    return {value: tally(rows) for value, rows in groups.items() if rows}


def _git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=HERE,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip()


def check_references(con: duckdb.DuckDBPyConnection, questions: list[dict]) -> int:
    """Run every reference query and print its result, for reviewing the set."""
    failures = 0
    for question in questions:
        try:
            rows = run_query(con, question["sql"])
        except duckdb.Error as exc:
            failures += 1
            print(f"FAIL {question['id']}: {exc}")
            continue
        if not rows:
            failures += 1
            print(f"FAIL {question['id']}: reference returns no rows")
            continue
        print(f"ok   {question['id']} ({len(rows)} rows): {rows[:12]}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://localhost:8000", help="API base URL")
    parser.add_argument("--model", help="catalog model id (default: the API's default)")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA, help="Parquet directory")
    parser.add_argument("--out", type=Path, help="write the full results as JSON")
    parser.add_argument("--only", help="comma-separated question ids")
    parser.add_argument("--split", choices=SPLITS, help="run one split only")
    parser.add_argument(
        "--retrieval",
        choices=["whole", "keyword", "vector", "hybrid"],
        help="schema retrieval mode for every request (default: the API's own)",
    )
    parser.add_argument("--check", action="store_true", help="only run the reference queries")
    parser.add_argument("--rescore", type=Path, help="score a saved run again, in place")
    args = parser.parse_args()

    questions = load_questions()
    if args.only:
        wanted = set(args.only.split(","))
        questions = [q for q in questions if q["id"] in wanted]
    if args.split:
        questions = [q for q in questions if q["split"] == args.split]
    con = connect(args.data)

    if args.check:
        return 1 if check_references(con, questions) else 0

    if args.rescore:
        report = rescore(con, args.rescore, questions)
        args.rescore.write_text(json.dumps(report, indent=2) + "\n")
        summary = report["summary"]
        print(f"{summary['correct']}/{summary['total']} correct, rewrote {args.rescore}")
        return 0

    api = args.api.rstrip("/")
    records = []
    with httpx.Client(timeout=httpx.Timeout(180.0, connect=30.0)) as client:
        # The free host sleeps when idle. Wake it before the first timed call.
        client.get(f"{api}/health").raise_for_status()
        for index, question in enumerate(questions):
            if index:
                time.sleep(SECONDS_BETWEEN_REQUESTS)
            started = time.perf_counter()
            answer = ask(client, api, question["question"], args.model, args.retrieval)
            latency_ms = round((time.perf_counter() - started) * 1000)
            record = {**evaluate(con, question, answer), "latency_ms": latency_ms}
            records.append(record)
            print(f"{record['status']:<13} {record['id']:<32} {latency_ms:>6} ms", flush=True)

    summary = summarize(records)
    print(
        f"\n{summary['correct']}/{summary['total']} correct "
        f"({summary['accuracy']:.1%}), statuses: {summary['statuses']}"
    )
    if args.out:
        report = {
            "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "api": api,
            "requested_model": args.model,
            "retrieval": args.retrieval,
            "commit": _git_commit(),
            "summary": summary,
            "results": records,
        }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n")
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
