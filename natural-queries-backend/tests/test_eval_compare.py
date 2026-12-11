"""The eval's result comparison and question file.

A scoring bug would quietly make the published accuracy number wrong, so the
comparison rules are pinned here.
"""

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.pipeline.validate import validate_sql
from evals.compare import results_match
from evals.run import CATEGORIES, load_questions, summarize


def test_identical_results_match():
    assert results_match([(1, "a"), (2, "b")], [(1, "a"), (2, "b")])


def test_row_order_is_ignored():
    assert results_match([(1, "a"), (2, "b")], [(2, "b"), (1, "a")])


def test_column_order_is_ignored():
    assert results_match([("Shale", 10), ("Clay", 4)], [(10, "Shale"), (4, "Clay")])


def test_extra_generated_columns_are_allowed():
    reference = [("Shale", 25.0), ("Clay", 50.0)]
    generated = [("Shale", 40, 10, 25.0), ("Clay", 8, 4, 50.0)]
    assert results_match(reference, generated)


def test_missing_column_fails():
    assert not results_match([("Shale", 10)], [("Shale",)])


def test_different_values_fail():
    assert not results_match([(452725,)], [(452724,)])


def test_different_row_count_fails():
    assert not results_match([(1,), (2,)], [(1,), (2,), (3,)])


def test_duplicate_rows_are_counted():
    assert not results_match([(1,), (1,), (2,)], [(1,), (2,), (2,)])


def test_columns_must_pair_up_row_by_row():
    # Each column holds the right values, but against the wrong labels.
    assert not results_match([("a", 1), ("b", 2)], [("a", 2), ("b", 1)])


def test_one_generated_column_cannot_serve_two_reference_columns():
    assert not results_match([(5, 5)], [(5, "x")])


def test_rounding_to_two_decimals_matches():
    assert results_match([(17.81047965834233,)], [(17.81,)])


def test_a_real_numeric_difference_fails():
    assert not results_match([(17.81047965834233,)], [(17.9,)])
    assert not results_match([(1980, 77868)], [(1980.5, 77868)])


def test_numeric_types_are_interchangeable():
    assert results_match([(148,)], [(148.0,)])
    assert results_match([(Decimal("12.50"),)], [(12.5,)])


def test_midnight_timestamp_equals_date():
    assert results_match([(datetime(2015, 3, 1),)], [(date(2015, 3, 1),)])
    assert not results_match([(datetime(2015, 3, 1, 14, 0),)], [(date(2015, 3, 1),)])


def test_null_only_matches_null():
    assert results_match([(None, 3)], [(None, 3)])
    assert not results_match([(None, 3)], [("Unknown", 3)])


def test_empty_results_match_each_other_only():
    assert results_match([], [])
    assert not results_match([], [(0,)])


def test_summary_counts_by_category_and_status():
    base = {"cached": False, "model": "m"}
    records = [
        {**base, "category": "basic", "split": "dev", "status": "correct", "attempts": 1}
        | {"latency_ms": 900},
        {**base, "category": "basic", "split": "holdout", "status": "wrong_result", "attempts": 2}
        | {"latency_ms": 2100},
        {**base, "category": "join", "split": "dev", "status": "no_valid_sql", "attempts": None}
        | {"latency_ms": 5000, "model": None},
    ]
    summary = summarize(records)
    assert (summary["correct"], summary["total"]) == (1, 3)
    assert summary["accuracy"] == pytest.approx(0.3333, abs=1e-4)
    assert summary["by_category"]["basic"] == {"correct": 1, "total": 2}
    assert summary["by_category"]["join"] == {"correct": 0, "total": 1}
    assert summary["by_split"]["dev"] == {"correct": 1, "total": 2}
    assert summary["by_split"]["holdout"] == {"correct": 0, "total": 1}
    assert summary["by_model"] == {"m": {"correct": 1, "total": 2}}
    assert summary["statuses"] == {"correct": 1, "wrong_result": 1, "no_valid_sql": 1}
    assert (summary["valid_first_try"], summary["needed_repair"]) == (1, 1)
    assert summary["median_latency_ms"] == 1500


def test_question_file_is_well_formed():
    questions = load_questions()
    assert len(questions) >= 40
    assert {q["category"] for q in questions} == set(CATEGORIES)
    for q in questions:
        assert q["question"].strip() and q["sql"].strip()


@pytest.mark.parametrize("question", load_questions(), ids=lambda q: q["id"])
def test_reference_sql_passes_the_api_validator(question):
    # The references must clear the same parse, read-only and bind checks the
    # API applies to generated SQL, so a broken reference cannot hide in CI.
    result = validate_sql(question["sql"])
    assert result.ok, result.error
