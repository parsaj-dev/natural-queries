"""Unit tests for the ETL pure helpers (no .mdb or DuckDB needed)."""

from etl.schema import _classify
from etl.transform import projection_sql


def test_classify_maps_postgres_types():
    assert _classify("INTEGER") == ("INTEGER", "Long Integer")
    assert _classify("NUMERIC (18, 6)") == ("DOUBLE", "Numeric (18, 6)")
    assert _classify("VARCHAR (50)") == ("VARCHAR", "Text (50)")
    assert _classify("BOOLEAN") == ("BOOLEAN", "Boolean")
    assert _classify("TIMESTAMP WITHOUT TIME ZONE") == ("TIMESTAMP", "DateTime")
    assert _classify("UUID") == ("UUID", "GUID")
    assert _classify("TEXT") == ("VARCHAR", "Memo")


def test_projection_trims_and_casts():
    columns = [
        {"name": "Well_ID", "duckdb_type": "INTEGER"},
        {"name": "Owner_Name", "duckdb_type": "VARCHAR"},
        {"name": "Flag", "duckdb_type": "BOOLEAN"},
    ]
    sql = projection_sql(columns)
    # Strings are only trimmed/null-normalised, never cast.
    assert 'NULLIF(TRIM("Owner_Name"), \'\') AS "Owner_Name"' in sql
    # Non-strings get a guarded cast off the cleaned value.
    assert 'TRY_CAST(NULLIF(TRIM("Well_ID"), \'\') AS INTEGER) AS "Well_ID"' in sql
    assert 'TRY_CAST(NULLIF(TRIM("Flag"), \'\') AS BOOLEAN) AS "Flag"' in sql


def _build(rows: dict[str, int], orphans: dict[str, int] | None = None) -> dict:
    return {
        "tables": {name: {"rows": n, "bytes": 1_000} for name, n in rows.items()},
        "orphans": orphans or {},
    }


def test_verify_passes_a_build_that_grew():
    from etl.verify import problems

    before = _build({"Wells": 1_000, "Screens": 500})
    after = _build({"Wells": 1_020, "Screens": 500})
    assert problems(after, before, ["Wells", "Screens"]) == []


def test_verify_stops_a_table_that_shrank():
    from etl.verify import problems

    before = _build({"Wells": 1_000})
    found = problems(_build({"Wells": 900}), before, ["Wells"])
    assert found == ["Wells: 1,000 rows before, 900 now"]
    # A small drop (records do get merged or withdrawn) still ships.
    assert problems(_build({"Wells": 995}), before, ["Wells"]) == []


def test_verify_stops_missing_extra_and_empty_tables():
    from etl.verify import problems

    found = problems(_build({"Wells": 0, "Stray": 3}), None, ["Wells", "Screens"])
    assert "Screens: no Parquet file" in found
    assert "Stray: not in etl/schema.json" in found
    assert "Wells: empty" in found


def test_verify_stops_new_orphans_but_not_old_ones():
    from etl.verify import problems

    key = "Screens.Well_ID -> Wells.Well_ID"
    before = _build({"Wells": 10}, {key: 2})
    assert problems(_build({"Wells": 10}, {key: 2}), before, ["Wells"]) == []
    assert problems(_build({"Wells": 10}, {key: 3}), before, ["Wells"]) == [
        f"{key}: 3 orphan rows, 2 before"
    ]
    # With nothing to compare against, any orphan stops the build.
    assert problems(_build({"Wells": 10}, {key: 1}), None, ["Wells"]) != []
