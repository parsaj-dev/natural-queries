"""Cut the Wells table into small map tiles for the site's Map page.

The site never loads every well at once. It draws a coarse count grid of the
province first, then fetches the few detail tiles under the screen:

    uv run --group etl python -m etl.build_map --data <parquet dir> --out <dir>

Written to `--out`:

- `meta.json`: the tile scheme, the tiles that exist, and the totals the page
  quotes, so its text always matches the data it shows.
- `overview.bin`: one byte per cell, records with a report in it, capped at 255.
- `<column>_<row>.bin`: the distinct points in one tile, south-west corner first.

Some rows of Wells have no row in Well_Reports: a location and nothing else.
Long runs of them, with consecutive ids, sit on single points, and once made the
biggest "stack of wells" on the map. They stay in the tiles, counted apart, and
no total or top point includes them.

Coordinates are whole microdegrees, exactly the six decimals in the source.
Every `.bin` is gzipped here, because GitHub Pages only compresses text.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
from pathlib import Path

import duckdb
import numpy as np

WEST, SOUTH, EAST, NORTH = -121, 48, -109, 61
CELL_LON, CELL_LAT = 0.015, 0.01
TILE_LON, TILE_LAT = 1.0, 0.5

# How a legal land description names the part of a section: a quarter, or one
# of 16 legal subdivisions. 0 is anything else.
PARTS = ["", "NE", "NW", "SE", "SW", *[str(n) for n in range(1, 17)]]

# One row per distinct point. `bare` is how many records there have no report.
# `same` is whether every record there has the same
# land description; `lsd` and the rest are then that description.
POINTS = """
SELECT
  CAST(round(Longitude * 1e6) AS INTEGER) AS lon,
  CAST(round(Latitude * 1e6) AS INTEGER) AS lat,
  count(*) AS n,
  count(DISTINCT concat_ws('|', LSD, Section, Township, "Range", Meridian)) = 1 AS same,
  any_value(trim(LSD)) AS lsd,
  any_value(trim(Section)) AS sec,
  any_value(trim(Township)) AS twp,
  any_value(trim("Range")) AS rge,
  any_value(trim(Meridian)) AS mer,
  count(*) FILTER (WHERE NOT EXISTS (
    SELECT 1 FROM read_parquet(?) r WHERE r.Well_ID = w.Well_ID
  )) AS bare
FROM read_parquet(?) w
WHERE Longitude BETWEEN ? AND ? AND Latitude BETWEEN ? AND ?
GROUP BY 1, 2
ORDER BY lat, lon
"""


def small_int(value: str | None, top: int) -> int:
    """A land-description number as one byte; 0 when missing or not a number."""
    if value is None or not re.fullmatch(r"\d{1,3}", value):
        return 0
    number = int(value)
    return number if number <= top else 0


def encode_tile(rows: list[tuple]) -> bytes:
    """Column by column, little-endian: count, then lon, lat, n, six bytes, and bare."""
    columns = list(zip(*rows, strict=True))
    lon, lat, n, same, lsd, sec, twp, rge, mer, bare = columns
    parts = [
        np.array([len(rows)], "<u4"),
        np.array(lon, "<i4"),
        np.array(lat, "<i4"),
        np.minimum(np.array(n), 65535).astype("<u2"),
        np.array(same, "u1"),
        np.array([PARTS.index(v) if v in PARTS else 0 for v in lsd], "u1"),
        np.array([small_int(v, 36) for v in sec], "u1"),
        np.array([small_int(v, 126) for v in twp], "u1"),
        np.array([small_int(v, 34) for v in rge], "u1"),
        np.array([small_int(v, 6) for v in mer], "u1"),
        np.minimum(np.array(bare), 65535).astype("<u2"),
    ]
    return b"".join(part.tobytes() for part in parts)


def build(data_dir: Path, out: Path) -> dict:
    con = duckdb.connect()
    rows = con.execute(
        POINTS,
        [
            str(data_dir / "Well_Reports.parquet"),
            str(data_dir / "Wells.parquet"),
            WEST,
            EAST,
            SOUTH,
            NORTH,
        ],
    ).fetchall()
    con.close()
    if not rows:
        raise SystemExit("No wells with a location: nothing to map.")

    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.bin"):
        old.unlink()

    def write(name: str, raw: bytes) -> None:
        (out / name).write_bytes(gzip.compress(raw, 9, mtime=0))

    columns, lines = round((EAST - WEST) / CELL_LON), round((NORTH - SOUTH) / CELL_LAT)
    grid = np.zeros((lines, columns), "i8")
    tiles: dict[tuple[int, int], list[tuple]] = {}
    for row in rows:
        lon, lat, n = row[0] / 1e6, row[1] / 1e6, row[2]
        x = min(columns - 1, int((lon - WEST) / CELL_LON))
        y = min(lines - 1, int((lat - SOUTH) / CELL_LAT))
        grid[y, x] += n - row[9]
        key = (int((lon - WEST) // TILE_LON), int((lat - SOUTH) // TILE_LAT))
        tiles.setdefault(key, []).append(row)

    write("overview.bin", np.minimum(grid, 255).astype("u1").tobytes())
    for (column, line), points in tiles.items():
        write(f"{column}_{line}.bin", encode_tile(points))

    reported = [row[2] - row[9] for row in rows]
    # Ties go to the point with fewer records lacking a report, then the southernmost.
    top = max(rows, key=lambda row: (row[2] - row[9], -row[9], -row[1], -row[0]))
    meta = {
        "west": WEST,
        "south": SOUTH,
        "cell": {"lon": CELL_LON, "lat": CELL_LAT, "columns": columns, "rows": lines},
        "tile": {"lon": TILE_LON, "lat": TILE_LAT},
        "tiles": sorted(f"{column}_{line}" for column, line in tiles),
        "wells": sum(reported),
        "unreported": sum(row[9] for row in rows),
        "points": len(rows),
        "sharing": sum(n for n in reported if n > 1),
        "top": {"lon": top[0] / 1e6, "lat": top[1] / 1e6, "n": top[2] - top[9]},
    }
    (out / "meta.json").write_text(json.dumps(meta, separators=(",", ":")))
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    meta = build(args.data, args.out)
    sizes = [path.stat().st_size for path in args.out.glob("*.bin")]
    print(
        f"{meta['wells']:,} records with a report and {meta['unreported']:,} without, "
        f"on {meta['points']:,} points: {len(sizes)} files, "
        f"{sum(sizes) / 1e6:.2f} MB, largest {max(sizes) / 1e3:.0f} kB. Top: {meta['top']}"
    )


if __name__ == "__main__":
    main()
