"""The map tiles: exact coordinates, nothing lost, shared points counted."""

import gzip
import struct

import pytest

duckdb = pytest.importorskip("duckdb")
pytest.importorskip("numpy")

from etl.build_map import PARTS, build, small_int  # noqa: E402


def wells(path, rows):
    con = duckdb.connect()
    con.execute(
        'CREATE TABLE w (Longitude DOUBLE, Latitude DOUBLE, LSD VARCHAR, "Section" VARCHAR, '
        'Township VARCHAR, "Range" VARCHAR, Meridian VARCHAR)'
    )
    con.executemany("INSERT INTO w VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    con.execute(f"COPY w TO '{path / 'Wells.parquet'}' (FORMAT parquet)")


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
    assert struct.unpack("<IiiH6B", raw) == (
        1, -110969968, 54416953, 3, 1, PARTS.index("SE"), 3, 63, 7, 4,
    )
    overview = gzip.decompress((tmp_path / "map" / "overview.bin").read_bytes())
    assert sum(overview) == 4
    assert len(overview) == meta["cell"]["columns"] * meta["cell"]["rows"]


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
