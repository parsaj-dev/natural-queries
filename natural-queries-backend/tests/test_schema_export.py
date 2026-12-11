"""The frontend's table browser must show the schema the model is given."""

import json

import pytest

from app.schema.export import TARGET, browser_schema
from app.schema.loader import get_schema


def _without_rows(schema: dict) -> dict:
    tables = [{k: v for k, v in table.items() if k != "rows"} for table in schema["tables"]]
    return {"tables": tables}


def test_export_covers_every_table_and_marks_keys_and_joins() -> None:
    exported = browser_schema({"Wells": 5})
    by_name = {table["name"]: table for table in exported["tables"]}

    assert set(by_name) == get_schema().table_names
    assert by_name["Wells"]["rows"] == 5
    assert by_name["Well_Reports"]["rows"] is None

    wells = {column["name"]: column for column in by_name["Wells"]["columns"]}
    assert wells["Well_ID"]["key"] is True

    items = {column["name"]: column for column in by_name["Analysis_Items"]["columns"]}
    assert items["Chemical_Analysis_ID"]["joins"] == {
        "table": "Chemical_Analysis",
        "column": "Chemical_Analysis_ID",
    }


def test_committed_frontend_schema_is_current() -> None:
    if not TARGET.exists():
        pytest.skip("frontend tree not present (for example in the API image)")
    committed = json.loads(TARGET.read_text())
    assert _without_rows(committed) == _without_rows(browser_schema()), (
        "run: uv run python -m app.schema.export"
    )
