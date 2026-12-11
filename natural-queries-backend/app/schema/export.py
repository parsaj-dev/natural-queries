"""Write the schema the frontend's table browser shows.

The browser must describe the same tables the model is told about, so its data
is generated from the merged schema here rather than typed out a second time:

    uv run python -m app.schema.export

Row counts are read from the Parquet files in the frontend's ``public/data``
when they are present. Without them the counts already in the file are kept.
"""

import json
from pathlib import Path

from app.schema.loader import get_schema

REPO = Path(__file__).resolve().parents[3]
TARGET = REPO / "natural-queries-frontend" / "src" / "data" / "schema.json"
PARQUET_DIR = REPO / "natural-queries-frontend" / "public" / "data"


def browser_schema(rows: dict[str, int] | None = None) -> dict:
    """The schema as the browser reads it. ``rows`` maps table name to row count."""
    rows = rows or {}
    tables = []
    for table in sorted(get_schema().tables, key=lambda t: t.name):
        references = {fk.column: fk for fk in table.foreign_keys}
        columns = []
        for column in table.columns:
            entry: dict = {"name": column.name, "type": column.type}
            if column.description:
                entry["note"] = column.description
            if column.name == table.primary_key:
                entry["key"] = True
            if column.name in references:
                fk = references[column.name]
                entry["joins"] = {"table": fk.references_table, "column": fk.references_column}
            columns.append(entry)
        tables.append(
            {
                "name": table.name,
                "description": table.description or "",
                "rows": rows.get(table.name),
                "columns": columns,
            }
        )
    return {"tables": tables}


def count_rows() -> dict[str, int]:
    """Row counts from the Parquet files, for the tables whose file exists."""
    import duckdb

    counts: dict[str, int] = {}
    for table in get_schema().tables:
        path = PARQUET_DIR / f"{table.name}.parquet"
        if path.exists():
            row = duckdb.sql(f"SELECT count(*) FROM read_parquet('{path}')").fetchone()
            counts[table.name] = int(row[0]) if row else 0
    return counts


def main() -> None:
    rows: dict[str, int] = {}
    if TARGET.exists():
        current = json.loads(TARGET.read_text())
        rows = {t["name"]: t["rows"] for t in current["tables"] if t.get("rows") is not None}
    rows.update(count_rows())
    TARGET.write_text(json.dumps(browser_schema(rows), indent=2) + "\n")
    total = len(get_schema().tables)
    print(f"wrote {TARGET.relative_to(REPO)}: {len(rows)} of {total} tables counted")


if __name__ == "__main__":
    main()
