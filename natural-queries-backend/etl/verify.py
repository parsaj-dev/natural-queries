"""Check a fresh Parquet build against the last good one before it ships.

The scheduled rebuild runs this after `etl.build_parquet`. It measures every
table (rows, bytes) and every foreign key (orphan rows), compares them with the
previous release, writes `manifest.json` next to the Parquet, and exits non-zero
if anything looks wrong, so a broken export never reaches the site:

    uv run --group etl python -m etl.verify --baseline <dir> --source <json>

`--baseline` is a directory holding the previous release's `manifest.json`, or,
for a release made before manifests existed, its Parquet files.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from etl.build_parquet import orphan_counts
from etl.config import PARQUET_DIR
from etl.schema import load_schema

# Records are added to the source far more often than removed, so a table that
# loses more than this share of its rows points at a broken export.
MAX_SHRINK = 0.01

# GitHub Pages refuses files over 100 MB; stay clear of it.
MAX_FILE_BYTES = 95 * 1_048_576


def measure(data_dir: Path, schema: dict) -> dict:
    """Rows and bytes per table, and orphan rows per foreign key."""
    con = duckdb.connect()
    tables: dict[str, dict] = {}
    for path in sorted(data_dir.glob("*.parquet")):
        rows = con.execute(f"SELECT count(*) FROM read_parquet('{path}')").fetchone()[0]
        tables[path.stem] = {"rows": int(rows), "bytes": path.stat().st_size}
    orphans = orphan_counts(con, schema["relationships"], data_dir)
    con.close()
    return {"tables": tables, "orphans": orphans}


def load_baseline(baseline_dir: Path | None, schema: dict) -> dict | None:
    if baseline_dir is None:
        return None
    manifest = baseline_dir / "manifest.json"
    if manifest.exists():
        return json.loads(manifest.read_text())
    if any(baseline_dir.glob("*.parquet")):
        return measure(baseline_dir, schema)
    return None


def problems(new: dict, baseline: dict | None, expected: list[str]) -> list[str]:
    """Everything that should stop this build from shipping. Empty means ship."""
    found: list[str] = []
    tables = new["tables"]

    for name in sorted(set(expected) - set(tables)):
        found.append(f"{name}: no Parquet file")
    for name in sorted(set(tables) - set(expected)):
        found.append(f"{name}: not in etl/schema.json")

    for name, stats in sorted(tables.items()):
        if stats["rows"] == 0:
            found.append(f"{name}: empty")
        if stats["bytes"] > MAX_FILE_BYTES:
            found.append(f"{name}: {stats['bytes'] / 1_048_576:.0f} MB, over the Pages limit")
        before = (baseline or {}).get("tables", {}).get(name)
        if before and stats["rows"] < before["rows"] * (1 - MAX_SHRINK):
            found.append(f"{name}: {before['rows']:,} rows before, {stats['rows']:,} now")

    old_orphans = (baseline or {}).get("orphans", {})
    for key, count in sorted(new["orphans"].items()):
        allowed = old_orphans.get(key, 0)
        if count > allowed:
            found.append(f"{key}: {count:,} orphan rows, {allowed:,} before")

    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--baseline", type=Path, help="previous release, downloaded")
    parser.add_argument("--source", type=Path, help="JSON describing the source download")
    parser.add_argument("--data", type=Path, default=PARQUET_DIR)
    args = parser.parse_args(argv)

    schema = load_schema()
    new = measure(args.data, schema)
    baseline = load_baseline(args.baseline, schema)
    expected = [t["name"] for t in schema["tables"]]

    manifest = {
        "built_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": json.loads(args.source.read_text()) if args.source else None,
        "total_rows": sum(t["rows"] for t in new["tables"].values()),
        **new,
    }
    (args.data / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    print(f"{len(new['tables'])} tables, {manifest['total_rows']:,} rows")
    if baseline:
        before = sum(t["rows"] for t in baseline["tables"].values())
        print(f"previous build: {before:,} rows ({manifest['total_rows'] - before:+,})")
    else:
        print("no previous build to compare with")

    found = problems(new, baseline, expected)
    for line in found:
        print(f"  FAIL {line}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
