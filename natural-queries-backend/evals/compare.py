"""Decide whether two query results give the same answer.

This is execution accuracy, the usual text-to-SQL measure: the generated query
is right if it returns the same rows as the reference, whatever the SQL looks
like. Three allowances keep the score about the answer rather than its dress:

- Row order is ignored. Every question is written so order does not carry the
  answer (top-N questions are checked for ties at the cut-off).
- Column names and column order are ignored, and the generated query may return
  extra columns (a label, a count next to a percentage). Every reference column
  must be matched by a distinct generated column.
- Numbers match within 0.005, so a query that rounds to two decimals is not
  marked wrong. Larger differences are.
"""

from collections.abc import Sequence
from datetime import date, datetime, time
from decimal import Decimal
from itertools import permutations
from typing import Any

Row = Sequence[Any]

ABS_TOLERANCE = 0.005
REL_TOLERANCE = 1e-9
# Searching column assignments is factorial in the worst case. Results in this
# eval are a handful of columns, so the cap is only a guard against a runaway.
MAX_ASSIGNMENTS = 5000


def _normalize(value: Any) -> Any:
    """Map a DuckDB value to None, a float or a string."""
    if value is None:
        return None
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, int | float | Decimal):
        return float(value)
    if isinstance(value, datetime):
        # A timestamp at midnight and the same calendar date are the same answer.
        if value.time() == time(0):
            return value.date().isoformat()
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _sort_key(value: Any) -> tuple[int, float, str]:
    if value is None:
        return (0, 0.0, "")
    if isinstance(value, float):
        return (1, value, "")
    return (2, 0.0, value)


def _same_value(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        if a != a or b != b:  # NaN
            return a != a and b != b
        return abs(a - b) <= max(ABS_TOLERANCE, REL_TOLERANCE * max(abs(a), abs(b)))
    return a == b


def _same_rows(a: list[tuple], b: list[tuple]) -> bool:
    """Compare two row lists as multisets, with the numeric tolerance."""
    if len(a) != len(b):
        return False
    a = sorted(a, key=lambda row: [_sort_key(v) for v in row])
    b = sorted(b, key=lambda row: [_sort_key(v) for v in row])
    return all(
        all(_same_value(x, y) for x, y in zip(row_a, row_b, strict=True))
        for row_a, row_b in zip(a, b, strict=True)
    )


def _column(rows: list[tuple], index: int) -> list[tuple]:
    return [(row[index],) for row in rows]


def results_match(reference: Sequence[Row], generated: Sequence[Row]) -> bool:
    """True if ``generated`` contains the reference result.

    Each reference column must line up with a distinct generated column such
    that the projected rows are equal as multisets.
    """
    ref = [tuple(_normalize(v) for v in row) for row in reference]
    gen = [tuple(_normalize(v) for v in row) for row in generated]
    if len(ref) != len(gen):
        return False
    if not ref:
        return True

    ref_width, gen_width = len(ref[0]), len(gen[0])
    if ref_width > gen_width:
        return False

    # For each reference column, the generated columns holding the same values.
    candidates = [
        [g for g in range(gen_width) if _same_rows(_column(ref, r), _column(gen, g))]
        for r in range(ref_width)
    ]
    if any(not options for options in candidates):
        return False
    if ref_width == 1:
        return True

    tried = 0
    for assignment in permutations(range(gen_width), ref_width):
        if any(g not in candidates[r] for r, g in enumerate(assignment)):
            continue
        tried += 1
        if tried > MAX_ASSIGNMENTS:
            return False
        projected = [tuple(row[g] for g in assignment) for row in gen]
        if _same_rows(ref, projected):
            return True
    return False
