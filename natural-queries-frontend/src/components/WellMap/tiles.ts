// The map's data: what etl/build_map.py writes, and the arithmetic to place it.

export interface MapMeta {
  west: number;
  south: number;
  cell: { lon: number; lat: number; columns: number; rows: number };
  tile: { lon: number; lat: number };
  tiles: string[];
  // Records with a report. The totals below count only these.
  wells: number;
  // Records with a location and no report, so nothing shows they are wells.
  unreported: number;
  points: number;
  // Records whose exact point at least one other record has too.
  sharing: number;
  top: { lon: number; lat: number; n: number };
}

// Where the middle of the screen is, and how many pixels a degree of latitude takes.
export interface MapView {
  lon: number;
  lat: number;
  scale: number;
}

export interface Size {
  w: number;
  h: number;
}

export interface Tile {
  count: number;
  // Whole microdegrees, so the six decimals in the source survive exactly.
  lon: Int32Array;
  lat: Int32Array;
  n: Uint16Array;
  same: Uint8Array;
  land: Uint8Array[];
  // How many of the n have no report.
  bare: Uint16Array;
}

export interface WellPoint {
  lon: number;
  lat: number;
  n: number;
  bare: number;
  // "SE-3-63-7-W4", when every record here has the same land description.
  land: string | null;
  // Whether that description stops at a quarter section, half a mile across.
  quarter: boolean;
}

// Flat map, true to shape at the middle of the province.
const SQUEEZE = Math.cos((54.5 * Math.PI) / 180);
export const MAX_SCALE = 200_000;
// Below this the count grid is drawn; above it, the wells themselves.
export const DETAIL_SCALE = 450;
// Half a mile, in degrees of latitude.
export const HALF_MILE = 804.67 / 111_320;

const PARTS = ['', 'NE', 'NW', 'SE', 'SW', ...Array.from({ length: 16 }, (_, i) => String(i + 1))];

export function project(view: MapView, size: Size, lon: number, lat: number) {
  return {
    x: size.w / 2 + (lon - view.lon) * SQUEEZE * view.scale,
    y: size.h / 2 - (lat - view.lat) * view.scale,
  };
}

export function unproject(view: MapView, size: Size, x: number, y: number) {
  return {
    lon: view.lon + (x - size.w / 2) / (SQUEEZE * view.scale),
    lat: view.lat - (y - size.h / 2) / view.scale,
  };
}

// The whole province, with a little air around it.
export function fitProvince(size: Size): MapView {
  return {
    lon: -115,
    lat: 54.5,
    scale: 0.94 * Math.min(size.h / 11, size.w / (10 * SQUEEZE)),
  };
}

export const clampScale = (scale: number, size: Size) =>
  Math.min(MAX_SCALE, Math.max(fitProvince(size).scale * 0.8, scale));

// Zoom while the place under (x, y) stays under it.
export function zoomAt(view: MapView, size: Size, x: number, y: number, factor: number): MapView {
  const scale = clampScale(view.scale * factor, size);
  const under = unproject(view, size, x, y);
  return {
    scale,
    lon: under.lon - (x - size.w / 2) / (SQUEEZE * scale),
    lat: under.lat + (y - size.h / 2) / scale,
  };
}

export function clampCentre(view: MapView): MapView {
  return {
    ...view,
    lon: Math.min(-109.5, Math.max(-120.5, view.lon)),
    lat: Math.min(60.2, Math.max(48.8, view.lat)),
  };
}

export const tileKey = (meta: MapMeta, lon: number, lat: number) =>
  `${Math.floor((lon - meta.west) / meta.tile.lon)}_${Math.floor((lat - meta.south) / meta.tile.lat)}`;

// The tiles under the screen, out of those that exist.
export function tilesInView(view: MapView, size: Size, meta: MapMeta, known: Set<string>) {
  const low = unproject(view, size, 0, size.h);
  const high = unproject(view, size, size.w, 0);
  const keys: string[] = [];
  const column = (lon: number) => Math.floor((lon - meta.west) / meta.tile.lon);
  const row = (lat: number) => Math.floor((lat - meta.south) / meta.tile.lat);
  for (let y = row(low.lat); y <= row(high.lat); y += 1) {
    for (let x = column(low.lon); x <= column(high.lon); x += 1) {
      if (known.has(`${x}_${y}`)) {
        keys.push(`${x}_${y}`);
      }
    }
  }
  return keys;
}

export function decodeTile(buffer: ArrayBuffer): Tile {
  const count = new DataView(buffer).getUint32(0, true);
  let at = 4;
  const lon = new Int32Array(buffer, at, count);
  at += 4 * count;
  const lat = new Int32Array(buffer, at, count);
  at += 4 * count;
  const n = new Uint16Array(buffer, at, count);
  at += 2 * count;
  const bytes = Array.from({ length: 6 }, (_, i) => new Uint8Array(buffer, at + i * count, count));
  at += 6 * count;
  // Copied, since it can start on an odd byte.
  const bare = new Uint16Array(buffer.slice(at, at + 2 * count));
  return { count, lon, lat, n, same: bytes[0], land: bytes.slice(1), bare };
}

export function pointAt(tile: Tile, i: number): WellPoint {
  const [part, section, township, range, meridian] = tile.land.map((column) => column[i]);
  const known = tile.same[i] === 1 && part && section && township && range && meridian;
  return {
    lon: tile.lon[i] / 1e6,
    lat: tile.lat[i] / 1e6,
    n: tile.n[i],
    bare: tile.bare[i],
    land: known ? `${PARTS[part]}-${section}-${township}-${range}-W${meridian}` : null,
    quarter: Boolean(known) && part <= 4,
  };
}

export function dotRadius(n: number, scale: number): number {
  const zoom = Math.log2(scale);
  const base = Math.min(4, Math.max(0.9, 0.9 + (zoom - 9) * 0.62));
  if (n <= 1) {
    return base;
  }
  const grow = Math.min(1, Math.max(0.1, (zoom - 9) / 4.5));
  return base + grow * 2.4 * Math.sqrt(n);
}

// The point a tap meant: one whose dot is under it, else the nearest within reach.
export function pick(
  tiles: Tile[],
  view: MapView,
  size: Size,
  x: number,
  y: number,
  reach: number
): WellPoint | null {
  let best: { tile: Tile; i: number; score: number } | null = null;
  for (const tile of tiles) {
    for (let i = 0; i < tile.count; i += 1) {
      const p = project(view, size, tile.lon[i] / 1e6, tile.lat[i] / 1e6);
      const away = Math.hypot(p.x - x, p.y - y);
      const radius = dotRadius(tile.n[i] - tile.bare[i], view.scale);
      if (away <= Math.max(reach, radius)) {
        const score = away / Math.max(radius, 4);
        if (!best || score < best.score) {
          best = { tile, i, score };
        }
      }
    }
  }
  return best ? pointAt(best.tile, best.i) : null;
}

// The address of a view: `at=54.416953,-110.969968&z=14.5`.
export function viewFromParams(params: URLSearchParams): MapView | null {
  const parts = (params.get('at') ?? '').split(',');
  const [lat, lon] = parts.map(Number);
  const zoom = Number(params.get('z') ?? 14);
  if (parts.length !== 2 || parts.some((part) => part.trim() === '')) {
    return null;
  }
  if (![lat, lon, zoom].every(Number.isFinite)) {
    return null;
  }
  return clampCentre({ lat, lon, scale: Math.min(MAX_SCALE, Math.max(20, 2 ** zoom)) });
}

export const paramsFromView = (view: MapView) => ({
  at: `${view.lat.toFixed(6)},${view.lon.toFixed(6)}`,
  z: Math.log2(view.scale).toFixed(1),
});

const root = () => `${import.meta.env.BASE_URL}data/map/`;

export async function loadMeta(): Promise<MapMeta> {
  const response = await fetch(`${root()}meta.json`);
  if (!response.ok) {
    throw new Error(`The map data answered ${response.status}`);
  }
  return response.json();
}

// The files are gzipped on disk, since the host only compresses text.
export async function loadBin(name: string): Promise<ArrayBuffer> {
  const response = await fetch(`${root()}${name}.bin`);
  if (!response.ok || !response.body) {
    throw new Error(`The map data answered ${response.status}`);
  }
  return new Response(response.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
}
