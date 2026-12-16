import { describe, expect, it } from 'vitest';
import {
  decodeTile,
  dotRadius,
  fitProvince,
  paramsFromView,
  pick,
  pointAt,
  project,
  tilesInView,
  unproject,
  viewFromParams,
  zoomAt,
  type MapMeta,
} from './tiles';

const size = { w: 800, h: 600 };
const view = { lon: -110.969968, lat: 54.416953, scale: 20_000 };

// Two points: 221 records on one quarter section, 21 without a report, and one beside it.
function tile() {
  const buffer = new ArrayBuffer(4 + 2 * 18);
  const data = new DataView(buffer);
  data.setUint32(0, 2, true);
  data.setInt32(4, -110969968, true);
  data.setInt32(8, -110960000, true);
  data.setInt32(12, 54416953, true);
  data.setInt32(16, 54416953, true);
  data.setUint16(20, 221, true);
  data.setUint16(22, 1, true);
  new Uint8Array(buffer, 24).set([1, 0, 3, 20, 3, 3, 63, 63, 7, 7, 4, 4]);
  data.setUint16(36, 21, true);
  return decodeTile(buffer);
}

const meta = {
  west: -121,
  south: 48,
  tile: { lon: 1, lat: 0.5 },
} as MapMeta;

describe('well map tiles', () => {
  it('keeps the six decimals and names the quarter section', () => {
    expect(pointAt(tile(), 0)).toEqual({
      lon: -110.969968,
      lat: 54.416953,
      n: 221,
      bare: 21,
      land: 'SE-3-63-7-W4',
      quarter: true,
    });
  });

  it('gives no land description when the wells there disagree', () => {
    expect(pointAt(tile(), 1)).toMatchObject({ land: null, quarter: false });
  });

  it('goes to the screen and back', () => {
    const p = project(view, size, -110.95, 54.42);
    const back = unproject(view, size, p.x, p.y);
    expect(back.lon).toBeCloseTo(-110.95, 9);
    expect(back.lat).toBeCloseTo(54.42, 9);
  });

  it('keeps the place under the pointer when zooming', () => {
    const before = unproject(view, size, 200, 100);
    const after = unproject(zoomAt(view, size, 200, 100, 1.7), size, 200, 100);
    expect(after.lon).toBeCloseTo(before.lon, 9);
    expect(after.lat).toBeCloseTo(before.lat, 9);
  });

  it('never zooms out past the province or in without end', () => {
    expect(zoomAt(view, size, 0, 0, 1e-9).scale).toBeCloseTo(fitProvince(size).scale * 0.8);
    expect(zoomAt(view, size, 0, 0, 1e9).scale).toBe(200_000);
  });

  it('asks only for tiles that are on screen and exist', () => {
    expect(tilesInView(view, size, meta, new Set(['10_12', '3_3']))).toEqual(['10_12']);
  });

  it('picks the dot under the tap, and nothing on empty ground', () => {
    const tiles = [tile()];
    expect(pick(tiles, view, size, 410, 300, 14)?.n).toBe(221);
    expect(pick(tiles, view, size, 60, 60, 14)).toBeNull();
  });

  it('draws a stack larger than a single well', () => {
    expect(dotRadius(221, 20_000)).toBeGreaterThan(dotRadius(1, 20_000) * 5);
  });

  it('reads its own address back, and ignores a broken one', () => {
    const read = viewFromParams(new URLSearchParams(paramsFromView(view)));
    expect(read?.lat).toBe(54.416953);
    expect(read?.lon).toBe(-110.969968);
    expect(Math.log2(read!.scale)).toBeCloseTo(Math.log2(view.scale), 0);
    for (const bad of ['', 'at=', 'at=54', 'at=a,b', 'at=54,-110&z=x']) {
      expect(viewFromParams(new URLSearchParams(bad))).toBeNull();
    }
  });
});
