"""Mutation checks for the eval's grader.

Each case pairs a reference query with a deliberately wrong variant: one small
edit of the kind a model makes, which still parses and runs. The grader must
reject every one. Both queries run in DuckDB on a tiny table, so this tests the
whole path the eval scores by (run both, compare the rows) and not only the
comparison function. The first four are the patterns the eval's first run
found.
"""

import duckdb
import pytest

from evals.compare import results_match

ROWS = [
    # id, city, depth, elevation, drilled, pump
    (1, "RED DEER", 100, 900.0, "1985-06-01", True),
    (2, "Red Deer", 150, None, "1996-03-01", False),
    (3, "CALGARY", 100, 1000.0, "1999-01-01", True),
    (4, "CALGARY", 200, 1100.0, "2005-07-01", False),
    (5, "EDMONTON", 100, None, "2016-02-01", False),
    (6, "CALGARY", 300, 1050.0, "2021-01-01", False),
]

# (id, reference, wrong variant)
MUTANTS = [
    (
        "text-case",
        "SELECT id FROM wells WHERE upper(city) = 'RED DEER'",
        "SELECT id FROM wells WHERE city = 'Red Deer'",
    ),
    (
        "decade-by-decimal-division",
        "SELECT (year(drilled) // 10) * 10, count(*) FROM wells GROUP BY 1",
        "SELECT (year(drilled) / 10)::INT * 10, count(*) FROM wells GROUP BY 1",
    ),
    (
        "unasked-not-null-filter",
        "SELECT count(*), avg(elevation) FROM wells",
        "SELECT count(*), avg(elevation) FROM wells WHERE elevation IS NOT NULL",
    ),
    (
        "ranked-list-for-one-answer",
        "SELECT city FROM wells GROUP BY city ORDER BY count(*) DESC LIMIT 1",
        "SELECT city FROM wells GROUP BY city ORDER BY count(*) DESC LIMIT 10",
    ),
    (
        "percentage-by-integer-division",
        "SELECT 100.0 * count(*) FILTER (WHERE pump) / count(*) FROM wells",
        "SELECT 100 * count(*) FILTER (WHERE pump) // count(*) FROM wells",
    ),
    (
        "dropped-distinct",
        "SELECT count(DISTINCT city) FROM wells",
        "SELECT count(city) FROM wells",
    ),
    (
        "flipped-comparison",
        "SELECT count(*) FROM wells WHERE depth > 100",
        "SELECT count(*) FROM wells WHERE depth >= 100",
    ),
    (
        "wrong-aggregate",
        "SELECT city, max(depth) FROM wells GROUP BY city",
        "SELECT city, avg(depth) FROM wells GROUP BY city",
    ),
]

# (id, reference, a different query with the same answer)
EQUIVALENTS = [
    (
        "sum-case-for-filter",
        "SELECT 100.0 * count(*) FILTER (WHERE pump) / count(*) FROM wells",
        "SELECT sum(CASE WHEN pump THEN 1 ELSE 0 END) * 100.0 / count(*) AS pct FROM wells",
    ),
    (
        "rounded-with-extra-columns",
        "SELECT 100.0 * count(*) FILTER (WHERE pump) / count(*) FROM wells",
        "SELECT count(*), round(100.0 * count(*) FILTER (WHERE pump) / count(*), 2) FROM wells",
    ),
    (
        # In DuckDB "//" floors only between two integers. With a decimal on
        # one side it divides normally, so this form is right, not lucky.
        "integer-division-on-a-decimal",
        "SELECT 100.0 * count(*) FILTER (WHERE pump) / count(*) FROM wells",
        "SELECT 100.0 * count(*) FILTER (WHERE pump) // count(*) FROM wells",
    ),
    (
        "ilike-for-upper",
        "SELECT id FROM wells WHERE upper(city) = 'RED DEER'",
        "SELECT id, city FROM wells WHERE city ILIKE 'red deer' ORDER BY id DESC",
    ),
]


@pytest.fixture(scope="module")
def con():
    connection = duckdb.connect()
    connection.execute(
        "CREATE TABLE wells (id INTEGER, city VARCHAR, depth INTEGER,"
        " elevation DOUBLE, drilled DATE, pump BOOLEAN)"
    )
    connection.executemany("INSERT INTO wells VALUES (?, ?, ?, ?, ?, ?)", ROWS)
    yield connection
    connection.close()


def _run(con: duckdb.DuckDBPyConnection, sql: str) -> list[tuple]:
    return con.execute(sql).fetchall()


@pytest.mark.parametrize(
    ("reference", "mutant"), [m[1:] for m in MUTANTS], ids=[m[0] for m in MUTANTS]
)
def test_grader_rejects_a_wrong_variant(con, reference, mutant):
    assert not results_match(_run(con, reference), _run(con, mutant))


@pytest.mark.parametrize(
    ("reference", "other"), [e[1:] for e in EQUIVALENTS], ids=[e[0] for e in EQUIVALENTS]
)
def test_grader_accepts_a_different_query_with_the_same_answer(con, reference, other):
    assert results_match(_run(con, reference), _run(con, other))
