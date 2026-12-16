"""The map tiles: exact coordinates, nothing lost, shared points counted."""

import gzip
import struct

import pytest

duckdb = pytest.importorskip("duckdb")
pytest.importorskip("numpy")

from etl.build_map import PARTS, build, small_int  # noqa: E402


def wells(path, rows, bare=()):
    """Wells numbered from 1, each with a report unless its number is in `bare`."""
    con = duckdb.connect()
    con.execute(
        'CREATE TABLE w (Well_ID INTEGER, Longitude DOUBLE, Latitude DOUBLE, '
        'LSD VARCHAR, "Section" VARCHAR, Township VARCHAR, "Range" VARCHAR, Meridian VARCHAR)'
    )
    con.executemany("INSERT INTO w VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [(i, *row) for i, row in enumerate(rows, 1)])
    con.execute(f"COPY w TO '{path / 'Wells.parquet'}' (FORMAT parquet)")
    con.execute("CREATE TABLE r (Well_ID INTEGER)")
    con.executemany(
        "INSERT INTO r VALUES (?)", [(i,) for i in range(1, len(rows) + 1) if i not in bare]
    )
    con.execute(f"COPY r TO '{path / 'Well_Reports.parquet'}' (FORMAT parquet)")


def test_tiles_keep_every_well_and_the_exact_point(tmp_path):
    shared = (-110.969968, 54.416953, "SE", "3", "63", "7", "4")
    wells(
        tmp_path,
        [shared, shared, shared, (-114.07, 51.04, "16", "1", "24", "1", "5"),
         (None, None, None, None, None, None, None)],
    )
    meta = build(tmp_path, tmp_path / "map")

    assert (meta["wells"], meta["points"], meta["sharing"]) == (4, 2, 3)
    assert meta["top"] == {"lon": -110.969968, "lat": 54.416953, "n": 3}
    assert meta["tiles"] == ["10_12", "6_6"]

    raw = gzip.decompress((tmp_path / "map" / "10_12.bin").read_bytes())
    assert struct.unpack("<IiiH6BH", raw) == (
        1, -110969968, 54416953, 3, 1, PARTS.index("SE"), 3, 63, 7, 4, 0,
    )
    overview = gzip.decompress((tmp_path / "map" / "overview.bin").read_bytes())
    assert sum(overview) == 4
    assert len(overview) == meta["cell"]["columns"] * meta["cell"]["rows"]


def test_records_without_a_report_never_make_the_biggest_stack(tmp_path):
    empty = (-110.969968, 54.416953, "SE", "3", "63", "7", "4")
    real = (-114.07, 51.04, "SE", "1", "24", "1", "5")
    wells(tmp_path, [empty] * 5 + [real] * 2, bare={1, 2, 3, 4})
    meta = build(tmp_path, tmp_path / "map")

    assert (meta["wells"], meta["unreported"], meta["sharing"]) == (3, 4, 2)
    assert meta["top"] == {"lon": -114.07, "lat": 51.04, "n": 2}
    raw = gzip.decompress((tmp_path / "map" / "10_12.bin").read_bytes())
    assert struct.unpack("<IiiH6BH", raw)[3::7] == (5, 4)
    overview = gzip.decompress((tmp_path / "map" / "overview.bin").read_bytes())
    assert sum(overview) == 3


def test_mixed_land_descriptions_are_marked(tmp_path):
    point = (-110.5, 54.25)
    wells(tmp_path, [(*point, "SE", "3", "63", "7", "4"), (*point, "SW", "3", "63", "7", "4")])
    build(tmp_path, tmp_path / "map")
    raw = gzip.decompress((tmp_path / "map" / "10_12.bin").read_bytes())
    assert raw[14] == 0


@pytest.mark.parametrize(
    ("value", "expected"), [("36", 36), ("37", 0), (None, 0), ("x", 0), ("07", 7)]
)
def test_small_int(value, expected):
    assert small_int(value, 36) == expected
