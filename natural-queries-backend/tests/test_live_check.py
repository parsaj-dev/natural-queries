"""The post-rebuild checker's decisions, with no network."""

from datetime import UTC, datetime, timedelta

from etl import live_check as lc

NOW = datetime(2026, 12, 14, 10, 30, tzinfo=UTC)


def _manifest(rows=9_931_790, built="2026-12-14T09:25:00Z", etag='"a"'):
    return {
        "built_at": built,
        "source": {"etag": etag, "date": "2026-12-14"},
        "total_rows": rows,
        "tables": {"A": {"rows": rows - 10, "bytes": 5}, "B": {"rows": 10, "bytes": 7}},
    }


def _run(conclusion="success", status="completed", age=timedelta(hours=1)):
    return {
        "status": status,
        "conclusion": conclusion,
        "createdAt": (NOW - age).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "databaseId": 1,
        "url": "u",
    }


def test_rebuild_success_and_failures():
    assert lc.check_rebuild([_run()], NOW).ok
    assert not lc.check_rebuild([_run("failure")], NOW).ok
    assert not lc.check_rebuild([_run(status="in_progress", conclusion="")], NOW).ok
    assert not lc.check_rebuild([], NOW).ok
    assert not lc.check_rebuild([_run(age=timedelta(days=9))], NOW).ok


def test_api():
    assert lc.check_api({"status": "ok"}).ok
    assert not lc.check_api({"status": "degraded"}).ok
    assert not lc.check_api(None, "timeout").ok


def test_rows():
    assert lc.check_rows(_manifest()).ok
    assert not lc.check_rows(_manifest(rows=0)).ok
    assert not lc.check_rows(_manifest(rows=5_000_000)).ok
    m = _manifest()
    m["total_rows"] += 1
    assert not lc.check_rows(m).ok
    m = _manifest()
    m["tables"]["B"]["rows"] = 0
    m["total_rows"] -= 10
    assert "B" in lc.check_rows(m).detail


def test_parquet():
    m = _manifest()
    assert lc.check_parquet(m, {"A": 5, "B": 7}).ok
    assert not lc.check_parquet(m, {"A": 5, "B": None}).ok
    assert not lc.check_parquet(m, {"A": 4, "B": 7}).ok


def test_fresh():
    same = ('"a"', "Sun, 13 Dec 2026 11:12:00 GMT")
    assert lc.check_fresh(_manifest(), same, NOW).ok
    assert lc.check_fresh(_manifest(), None, NOW).ok  # source unreachable: noted, not failed
    # Download changed after the build: next week's work, not a miss.
    newer = ('"b"', "Mon, 14 Dec 2026 11:12:00 GMT")
    ok = lc.check_fresh(_manifest(), newer, NOW)
    assert ok.ok and "newer download" in ok.detail
    # Download changed before the build, yet the build used another: a miss.
    older = ('"b"', "Sun, 13 Dec 2026 11:12:00 GMT")
    assert not lc.check_fresh(_manifest(), older, NOW).ok
    assert not lc.check_fresh(_manifest(built="2026-10-01T00:00:00Z"), same, NOW).ok


def test_report_and_exit_marks_failures():
    text = lc.report([lc.Result("x", True, "fine"), lc.Result("y", False, "bad")])
    assert "| x | ok | fine |" in text and "| y | FAILED | bad |" in text
