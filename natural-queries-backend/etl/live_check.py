"""Check the weekly data rebuild and what is live, after the rebuild has run.

Run by .github/workflows/data-check.yml. Standard library only. Prints a
Markdown report and exits 1 if any check failed, so the workflow can alert.

Checks:
  rebuild   the latest Data rebuild run succeeded and is recent
  api       the live API's /health says ok
  rows      the live manifest has a sane row count (not zero, not far below
            the last known size) and every table has rows
  parquet   every table's Parquet is served, with the size the manifest says
  fresh     the manifest was built recently and from the province's current
            download (same ETag as the source serves now)
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

SITE = "https://naturalqueries.parsaj.dev"
API = "https://natural-queries-api.onrender.com"
SOURCE_URL = "https://groundwater.alberta.ca/WaterWells/Downloads/Well_Reports.zip"

LAST_KNOWN_ROWS = 9_931_790  # data-2026-12-10
MIN_ROWS = int(LAST_KNOWN_ROWS * 0.9)  # the weekly rebuild's own check is tighter
MAX_RUN_AGE = timedelta(days=8)  # a weekly run missed shows up as stale
MAX_BUILD_AGE = timedelta(days=45)  # the source rarely sits still this long


@dataclass
class Result:
    name: str
    ok: bool
    detail: str


def _parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def check_rebuild(runs: list[dict], now: datetime) -> Result:
    """`runs` is `gh run list --workflow data-rebuild.yml --json ...`, newest first."""
    if not runs:
        return Result("rebuild", False, "no Data rebuild run found")
    latest = runs[0]
    if latest.get("status") != "completed":
        return Result("rebuild", False, f"latest run is still {latest.get('status')}")
    if latest.get("conclusion") != "success":
        return Result(
            "rebuild",
            False,
            f"latest run concluded {latest.get('conclusion')}: {latest.get('url', '')}",
        )
    age = now - _parse_time(latest["createdAt"])
    if age > MAX_RUN_AGE:
        return Result(
            "rebuild", False, f"latest successful run is {age.days} days old, a week was missed"
        )
    return Result("rebuild", True, f"run {latest.get('databaseId', '?')} succeeded {age.days}d ago")


def check_api(health: dict | None, error: str = "") -> Result:
    if health is None:
        return Result("api", False, f"/health unreachable: {error}")
    if health.get("status") != "ok":
        return Result("api", False, f"/health says {health}")
    return Result("api", True, "/health ok")


def check_rows(manifest: dict) -> Result:
    total = manifest.get("total_rows", 0)
    tables = manifest.get("tables", {})
    summed = sum(t.get("rows", 0) for t in tables.values())
    empty = sorted(n for n, t in tables.items() if not t.get("rows"))
    if not total or not tables:
        return Result("rows", False, "manifest has no rows")
    if total != summed:
        return Result("rows", False, f"total_rows {total:,} does not match the tables ({summed:,})")
    if total < MIN_ROWS:
        return Result("rows", False, f"{total:,} rows, below the floor of {MIN_ROWS:,}")
    if empty:
        return Result("rows", False, f"empty tables: {', '.join(empty)}")
    return Result("rows", True, f"{total:,} rows in {len(tables)} tables (floor {MIN_ROWS:,})")


def check_parquet(manifest: dict, sizes: dict[str, int | None]) -> Result:
    """`sizes` maps table to the served Content-Length, or None if not served."""
    bad = []
    for name, info in manifest.get("tables", {}).items():
        got = sizes.get(name)
        if got is None:
            bad.append(f"{name} not served")
        elif got != info.get("bytes"):
            bad.append(f"{name} is {got} bytes, manifest says {info.get('bytes')}")
    if bad:
        return Result("parquet", False, "; ".join(bad))
    return Result("parquet", True, f"{len(sizes)} files served at the manifest's sizes")


def check_fresh(manifest: dict, source: tuple[str, str] | None, now: datetime) -> Result:
    """`source` is the province download's current (ETag, Last-Modified), if reachable.

    A different ETag only counts against us when the download changed before
    this build started: then the rebuild had it available and used another.
    A download that changed since the build is simply next week's work.
    """
    built = _parse_time(manifest["built_at"])
    age = now - built
    if age > MAX_BUILD_AGE:
        return Result("fresh", False, f"built {age.days} days ago ({manifest['built_at']})")
    date = manifest.get("source", {}).get("date")
    note = ""
    if source is None:
        note = "; source unreachable, not compared"
    elif source[0] != manifest.get("source", {}).get("etag", ""):
        changed = parsedate_to_datetime(source[1])
        if changed < built:
            return Result(
                "fresh",
                False,
                f"the download changed {source[1]}, before the build at {manifest['built_at']}, "
                "yet the live data is from an older one",
            )
        note = f"; the province has published a newer download since ({source[1]})"
    return Result("fresh", True, f"built {age.days}d ago from the download of {date}{note}")


def _get(url: str, method: str = "GET"):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": "nq-data-check"})
    return urllib.request.urlopen(req, timeout=60)  # noqa: S310 (fixed https URLs)


def _retry(fn, tries: int = 3):
    last = None
    for _ in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            last = e
    raise last  # type: ignore[misc]


def run(runs: list[dict], force_fail: bool, now: datetime | None = None) -> list[Result]:
    now = now or datetime.now(UTC)
    results = [check_rebuild(runs, now)]

    try:
        health = _retry(lambda: json.load(_get(f"{API}/health")))
        results.append(check_api(health))
    except Exception as e:  # noqa: BLE001
        results.append(check_api(None, str(e)))

    try:
        manifest = _retry(lambda: json.load(_get(f"{SITE}/data/manifest.json")))
    except Exception as e:  # noqa: BLE001
        for name in ("rows", "parquet", "fresh"):
            results.append(Result(name, False, f"manifest unreachable: {e}"))
    else:
        results.append(check_rows(manifest))
        sizes: dict[str, int | None] = {}
        for table in manifest.get("tables", {}):
            try:
                resp = _retry(lambda t=table: _get(f"{SITE}/data/{t}.parquet", "HEAD"))
                sizes[table] = int(resp.headers.get("Content-Length", -1))
            except Exception:  # noqa: BLE001
                sizes[table] = None
        results.append(check_parquet(manifest, sizes))
        try:
            head = _retry(lambda: _get(SOURCE_URL, "HEAD").headers)
            source = (head.get("ETag", ""), head.get("Last-Modified", ""))
            if not source[0] or not source[1]:
                source = None
        except Exception:  # noqa: BLE001
            source = None
        results.append(check_fresh(manifest, source, now))

    if force_fail:
        results.append(
            Result("simulated", False, "forced failure, to prove the alert reaches a person")
        )
    return results


def report(results: list[Result]) -> str:
    lines = ["| check | result | detail |", "| --- | --- | --- |"]
    for r in results:
        lines.append(f"| {r.name} | {'ok' if r.ok else 'FAILED'} | {r.detail} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--runs", required=True, help="JSON from `gh run list --workflow data-rebuild.yml`"
    )
    ap.add_argument("--force-fail", action="store_true")
    ap.add_argument("--out", help="write the Markdown report here")
    args = ap.parse_args()
    with open(args.runs) as f:
        runs = json.load(f)
    results = run(runs, args.force_fail)
    text = report(results)
    print(text)
    if args.out:
        with open(args.out, "w") as f:
            f.write(text)
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
