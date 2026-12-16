import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
} from 'react';
import {
  IconArrowsMaximize,
  IconArrowsMinimize,
  IconMinus,
  IconPlus,
  IconZoomReset,
} from '@tabler/icons-react';
import { useComputedColorScheme } from '@mantine/core';
import tools from '@/components/SchemaMap/PanZoom.module.css';
import {
  clampCentre,
  clampScale,
  decodeTile,
  DETAIL_SCALE,
  dotRadius,
  fitProvince,
  HALF_MILE,
  loadBin,
  pick,
  pointAt,
  project,
  tileKey,
  tilesInView,
  unproject,
  zoomAt,
  type MapMeta,
  type MapView,
  type Tile,
  type WellPoint,
} from './tiles';
import classes from './WellMap.module.css';

const CITIES: [string, number, number][] = [
  ['Calgary', -114.0719, 51.0447],
  ['Edmonton', -113.4938, 53.5461],
  ['Red Deer', -113.8116, 52.2681],
  ['Lethbridge', -112.8451, 49.6956],
  ['Medicine Hat', -110.6764, 50.0405],
  ['Grande Prairie', -118.7947, 55.1707],
  ['Fort McMurray', -111.3803, 56.7266],
  ['Cold Lake', -110.1825, 54.4639],
];

export interface WellMapHandle {
  flyTo: (view: MapView) => void;
  reset: () => void;
  // Select the point at exactly these coordinates, loading its tile if needed.
  selectAt: (lon: number, lat: number) => void;
}

interface WellMapProps {
  meta: MapMeta;
  start: MapView | null;
  selected: WellPoint | null;
  onSelect: (point: WellPoint | null) => void;
  // After the reader stops moving; null once the whole province is back.
  onSettle: (view: MapView | null) => void;
}

// The count grid as a picture, darker where there are more wells.
function shade(cells: Uint8Array, meta: MapMeta, ink: string): HTMLCanvasElement {
  const { columns, rows } = meta.cell;
  const image = document.createElement('canvas');
  image.width = columns;
  image.height = rows;
  const g = image.getContext('2d')!;
  const pixels = g.createImageData(columns, rows);
  for (let y = 0; y < rows; y += 1) {
    for (let x = 0; x < columns; x += 1) {
      const n = cells[y * columns + x];
      // The grid starts in the south; a picture starts at the top.
      pixels.data[((rows - 1 - y) * columns + x) * 4 + 3] = n
        ? Math.min(255, 95 + 38 * Math.log2(n))
        : 0;
    }
  }
  g.putImageData(pixels, 0, 0);
  g.globalCompositeOperation = 'source-in';
  g.fillStyle = ink;
  g.fillRect(0, 0, columns, rows);
  return image;
}

const ease = (t: number) => t * t * (3 - 2 * t);

// Every well on one canvas. Far out it draws a count per cell; closer in it
// fetches the tiles under the screen and draws one dot per distinct point.
export const WellMap = forwardRef<WellMapHandle, WellMapProps>(
  ({ meta, start, selected, onSelect, onSettle }, ref) => {
    const frame = useRef<HTMLDivElement>(null);
    const canvas = useRef<HTMLCanvasElement>(null);
    const view = useRef<MapView | null>(start);
    const home = useRef(start === null);
    const tiles = useRef(new Map<string, Tile | 'loading'>());
    const known = useRef(new Set(meta.tiles));
    const overview = useRef<Uint8Array | null>(null);
    const sheet = useRef<{ scheme: string; image: HTMLCanvasElement } | null>(null);
    const queued = useRef(0);
    const flight = useRef(0);
    const settle = useRef<number>();
    const pointers = useRef(new Map<number, { x: number; y: number }>());
    const gesture = useRef({ moved: false, pinch: 0 });
    const [full, setFull] = useState(false);
    const [failed, setFailed] = useState(false);
    const scheme = useComputedColorScheme('light');

    const measure = () => ({
      w: canvas.current?.clientWidth ?? 0,
      h: canvas.current?.clientHeight ?? 0,
    });

    const paintNow = useRef<() => void>(() => {});
    const schedule = useCallback(() => {
      if (!queued.current) {
        queued.current = requestAnimationFrame(() => {
          queued.current = 0;
          paintNow.current();
        });
      }
    }, []);

    const paint = useCallback(() => {
      const element = canvas.current;
      const g = element?.getContext('2d');
      const size = measure();
      if (!element || !g || size.w === 0) {
        return;
      }
      if (home.current || !view.current) {
        view.current = fitProvince(size);
      }
      const at = view.current;
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const width = Math.round(size.w * ratio);
      const height = Math.round(size.h * ratio);
      if (element.width !== width || element.height !== height) {
        element.width = width;
        element.height = height;
      }
      g.setTransform(ratio, 0, 0, ratio, 0, 0);
      g.clearRect(0, 0, size.w, size.h);
      const style = getComputedStyle(element);
      const colour = (name: string) => style.getPropertyValue(name).trim();
      const ink = colour('--nq-ink');
      const blue = colour('--nq-blue');
      const sand = colour('--nq-sand');
      const paper = colour('--nq-paper');

      const keys = at.scale >= DETAIL_SCALE ? tilesInView(at, size, meta, known.current) : [];
      for (const key of keys) {
        if (!tiles.current.has(key)) {
          tiles.current.set(key, 'loading');
          loadBin(key)
            .then((buffer) => {
              tiles.current.set(key, decodeTile(buffer));
              setFailed(false);
              schedule();
            })
            .catch(() => {
              // Forget it, so the next move asks again.
              tiles.current.delete(key);
              setFailed(true);
            });
        }
      }
      const drawn = keys
        .map((key) => tiles.current.get(key))
        .filter((t): t is Tile => typeof t === 'object');

      // Until every tile on screen is here, the count grid stands in for them.
      if (overview.current && (keys.length === 0 || drawn.length < keys.length)) {
        if (sheet.current?.scheme !== scheme) {
          sheet.current = { scheme, image: shade(overview.current, meta, ink) };
        }
        const { image } = sheet.current;
        const north = meta.south + meta.cell.rows * meta.cell.lat;
        const east = meta.west + meta.cell.columns * meta.cell.lon;
        const a = project(at, size, meta.west, north);
        const b = project(at, size, east, meta.south);
        g.imageSmoothingEnabled = at.scale * meta.cell.lat < 1.5;
        g.globalAlpha = keys.length ? 0.35 : 1;
        g.drawImage(image, a.x, a.y, b.x - a.x, b.y - a.y);
        g.globalAlpha = 1;
      }

      // Single wells first, so a stack is never hidden under them.
      for (const stacked of [false, true]) {
        g.fillStyle = stacked ? blue : ink;
        g.globalAlpha = stacked ? 0.78 : 0.6;
        for (const tile of drawn) {
          for (let i = 0; i < tile.count; i += 1) {
            // Records without a report add nothing to a dot; alone, they are a faint ring.
            const n = tile.n[i] - tile.bare[i];
            if (n > 1 !== stacked) {
              continue;
            }
            const { x, y } = project(at, size, tile.lon[i] / 1e6, tile.lat[i] / 1e6);
            const r = dotRadius(n, at.scale);
            if (x < -r || y < -r || x > size.w + r || y > size.h + r) {
              continue;
            }
            if (n === 0) {
              if (r >= 1.6) {
                g.strokeStyle = ink;
                g.lineWidth = 1;
                g.beginPath();
                g.arc(x, y, r, 0, 2 * Math.PI);
                g.stroke();
              }
            } else if (r < 1.6) {
              g.fillRect(x - r, y - r, 2 * r, 2 * r);
            } else {
              g.beginPath();
              g.arc(x, y, r, 0, 2 * Math.PI);
              g.fill();
            }
            if (r > 14) {
              g.globalAlpha = 1;
              g.fillStyle = paper;
              g.font = `600 ${Math.min(17, r * 0.72)}px "Archivo Variable", sans-serif`;
              g.textAlign = 'center';
              g.textBaseline = 'middle';
              g.fillText(String(n), x, y + 0.5);
              g.fillStyle = blue;
              g.globalAlpha = 0.78;
            }
          }
        }
      }
      g.globalAlpha = 1;

      g.textBaseline = 'middle';
      g.textAlign = 'left';
      g.font = '600 12.5px "Archivo Variable", sans-serif';
      g.lineJoin = 'round';
      for (const [name, lon, lat] of CITIES) {
        const { x, y } = project(at, size, lon, lat);
        if (x < -80 || y < 0 || x > size.w || y > size.h) {
          continue;
        }
        const label = g.measureText(name).width;
        const left = x + 8 + label > size.w ? x - 8 - label : x + 8;
        g.strokeStyle = paper;
        g.lineWidth = 4;
        g.strokeText(name, left, y);
        g.fillStyle = sand;
        g.fillRect(x - 3.5, y - 3.5, 7, 7);
        g.fillStyle = ink;
        g.fillText(name, left, y);
      }

      if (selected && at.scale >= DETAIL_SCALE) {
        const { x, y } = project(at, size, selected.lon, selected.lat);
        g.strokeStyle = sand;
        g.lineWidth = 2.5;
        g.beginPath();
        g.arc(x, y, dotRadius(selected.n - selected.bare, at.scale) + 4, 0, 2 * Math.PI);
        g.stroke();
        const half = (HALF_MILE / 2) * at.scale;
        if (selected.quarter && half > 12) {
          // The quarter section these wells are described by.
          const east = project(
            at,
            size,
            selected.lon + HALF_MILE / 2 / Math.cos((selected.lat * Math.PI) / 180),
            selected.lat
          );
          const wide = east.x - x;
          g.setLineDash([7, 5]);
          g.lineWidth = 2;
          g.strokeStyle = ink;
          g.strokeRect(x - wide, y - half, 2 * wide, 2 * half);
          g.setLineDash([]);
          if (half > 45) {
            g.textAlign = 'center';
            g.strokeStyle = paper;
            g.lineWidth = 5;
            g.fillStyle = ink;
            g.strokeText('half a mile', x, y + half + 14);
            g.fillText('half a mile', x, y + half + 14);
          }
        }
      }
    }, [meta, schedule, scheme, selected]);

    useEffect(() => {
      paintNow.current = paint;
      schedule();
    }, [paint, schedule]);

    useEffect(() => {
      loadBin('overview')
        .then((buffer) => {
          overview.current = new Uint8Array(buffer);
          schedule();
        })
        .catch(() => setFailed(true));
      const observer = new ResizeObserver(schedule);
      observer.observe(canvas.current!);
      return () => {
        observer.disconnect();
        cancelAnimationFrame(queued.current);
        queued.current = 0;
        cancelAnimationFrame(flight.current);
        window.clearTimeout(settle.current);
      };
    }, [schedule]);

    const move = useCallback(
      (next: MapView) => {
        home.current = false;
        view.current = clampCentre(next);
        schedule();
        window.clearTimeout(settle.current);
        settle.current = window.setTimeout(() => onSettle(view.current), 300);
      },
      [onSettle, schedule]
    );

    const reset = useCallback(() => {
      cancelAnimationFrame(flight.current);
      window.clearTimeout(settle.current);
      home.current = true;
      schedule();
      onSettle(null);
    }, [onSettle, schedule]);

    const flyTo = useCallback(
      (to: MapView) => {
        cancelAnimationFrame(flight.current);
        const from = view.current ?? fitProvince(measure());
        const target = { ...to, scale: clampScale(to.scale, measure()) };
        const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        if (still || document.hidden) {
          move(target);
          return;
        }
        const began = performance.now();
        const step = (now: number) => {
          const t = ease(Math.min(1, Math.max(0, (now - began) / 2200)));
          const scale = from.scale * (target.scale / from.scale) ** t;
          // Move the centre at a steady pace on screen, not on the ground.
          const spread = 1 / from.scale - 1 / target.scale;
          const left = Math.abs(spread) < 1e-9 ? 1 - t : (1 / scale - 1 / target.scale) / spread;
          move({
            scale,
            lon: target.lon + (from.lon - target.lon) * left,
            lat: target.lat + (from.lat - target.lat) * left,
          });
          if (t < 1) {
            flight.current = requestAnimationFrame(step);
          }
        };
        flight.current = requestAnimationFrame(step);
      },
      [move]
    );

    const selectAt = useCallback(
      (lon: number, lat: number) => {
        const key = tileKey(meta, lon, lat);
        const find = (tile: Tile) => {
          const x = Math.round(lon * 1e6);
          const y = Math.round(lat * 1e6);
          for (let i = 0; i < tile.count; i += 1) {
            if (tile.lon[i] === x && tile.lat[i] === y) {
              onSelect(pointAt(tile, i));
            }
          }
        };
        const here = tiles.current.get(key);
        if (typeof here === 'object') {
          find(here);
        } else if (known.current.has(key)) {
          loadBin(key)
            .then((buffer) => {
              const tile = decodeTile(buffer);
              tiles.current.set(key, tile);
              find(tile);
            })
            .catch(() => setFailed(true));
        }
      },
      [meta, onSelect]
    );

    // An address that points exactly at a point opens with it selected.
    useEffect(() => {
      if (start) {
        selectAt(start.lon, start.lat);
      }
    }, [selectAt, start]);

    useImperativeHandle(ref, () => ({ flyTo, reset, selectAt }), [flyTo, reset, selectAt]);

    const zoom = useCallback(
      (x: number, y: number, factor: number) => {
        cancelAnimationFrame(flight.current);
        if (view.current) {
          move(zoomAt(view.current, measure(), x, y, factor));
        }
      },
      [move]
    );

    const zoomCentre = (factor: number) => {
      const { w, h } = measure();
      zoom(w / 2, h / 2, factor);
    };

    // A plain scroll still scrolls the page; ctrl or a trackpad pinch zooms, as
    // on the Tables page.
    useEffect(() => {
      const element = canvas.current!;
      const onWheel = (event: WheelEvent) => {
        if (!event.ctrlKey && !event.metaKey && document.fullscreenElement !== frame.current) {
          return;
        }
        event.preventDefault();
        const rect = element.getBoundingClientRect();
        zoom(event.clientX - rect.left, event.clientY - rect.top, Math.exp(-event.deltaY * 0.005));
      };
      element.addEventListener('wheel', onWheel, { passive: false });
      return () => element.removeEventListener('wheel', onWheel);
    }, [zoom]);

    useEffect(() => {
      const onChange = () => setFull(document.fullscreenElement === frame.current);
      document.addEventListener('fullscreenchange', onChange);
      return () => document.removeEventListener('fullscreenchange', onChange);
    }, []);

    const spread = () => {
      const [a, b] = [...pointers.current.values()];
      return Math.hypot(a.x - b.x, a.y - b.y);
    };

    const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
      if (event.pointerType === 'mouse' && event.button !== 0) {
        return;
      }
      cancelAnimationFrame(flight.current);
      event.currentTarget.setPointerCapture(event.pointerId);
      pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (pointers.current.size === 1) {
        gesture.current = { moved: false, pinch: 0 };
      } else if (pointers.current.size === 2) {
        gesture.current = { moved: true, pinch: spread() };
      }
    };

    const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
      const last = pointers.current.get(event.pointerId);
      if (!last || !view.current) {
        return;
      }
      const dx = event.clientX - last.x;
      const dy = event.clientY - last.y;
      if (pointers.current.size === 1 && !gesture.current.moved && Math.hypot(dx, dy) < 5) {
        return;
      }
      gesture.current.moved = true;
      pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
      const size = measure();
      if (pointers.current.size === 2) {
        const now = spread();
        const [a, b] = [...pointers.current.values()];
        const rect = event.currentTarget.getBoundingClientRect();
        const x = (a.x + b.x) / 2 - rect.left;
        const y = (a.y + b.y) / 2 - rect.top;
        // Each finger reports on its own, so the middle moves by half of one.
        const moved = {
          ...view.current,
          ...unproject(view.current, size, size.w / 2 - dx / 2, size.h / 2 - dy / 2),
        };
        move(zoomAt(moved, size, x, y, gesture.current.pinch ? now / gesture.current.pinch : 1));
        gesture.current.pinch = now;
        return;
      }
      move({ ...view.current, ...unproject(view.current, size, size.w / 2 - dx, size.h / 2 - dy) });
    };

    const onPointerUp = (event: PointerEvent<HTMLDivElement>) => {
      const tapped = pointers.current.size === 1 && !gesture.current.moved;
      pointers.current.delete(event.pointerId);
      gesture.current.pinch = 0;
      if (!tapped || event.type === 'pointercancel' || !view.current) {
        return;
      }
      const rect = event.currentTarget.getBoundingClientRect();
      const x = event.clientX - rect.left;
      const y = event.clientY - rect.top;
      if (view.current.scale < DETAIL_SCALE) {
        // Too far out to mean one well: go closer to where the tap was.
        const closer = zoomAt(view.current, measure(), x, y, 8);
        flyTo(closer);
        return;
      }
      const size = measure();
      const loaded = tilesInView(view.current, size, meta, known.current)
        .map((key) => tiles.current.get(key))
        .filter((t): t is Tile => typeof t === 'object');
      onSelect(pick(loaded, view.current, size, x, y, event.pointerType === 'touch' ? 22 : 10));
    };

    const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
      const steps: Record<string, [number, number]> = {
        ArrowLeft: [-80, 0],
        ArrowRight: [80, 0],
        ArrowUp: [0, -80],
        ArrowDown: [0, 80],
      };
      const step = steps[event.key];
      if (step && view.current) {
        event.preventDefault();
        const size = measure();
        const { w, h } = size;
        move({
          ...view.current,
          ...unproject(view.current, size, w / 2 + step[0], h / 2 + step[1]),
        });
      } else if (event.key === '+' || event.key === '=') {
        zoomCentre(1.6);
      } else if (event.key === '-') {
        zoomCentre(1 / 1.6);
      }
    };

    const canFull = typeof document !== 'undefined' && document.fullscreenEnabled;
    const toggleFull = () => {
      if (document.fullscreenElement) {
        document.exitFullscreen().catch(() => {});
      } else {
        frame.current?.requestFullscreen().catch(() => {});
      }
    };

    return (
      <div ref={frame} className={`${tools.frame} ${classes.frame}`} data-full={full || undefined}>
        {/* A group that takes focus, so the arrow keys can move the map. */}
        {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
        <div
          className={classes.port}
          role="group"
          // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
          aria-label="Map of Alberta's water wells. Arrow keys move it, plus and minus zoom."
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onKeyDown={onKeyDown}
        >
          <canvas ref={canvas} className={classes.canvas} aria-hidden="true" />
        </div>
        {failed && (
          <p className={classes.failed} role="status">
            Part of the map did not load. Move it to try again.
          </p>
        )}
        <div className={tools.tools}>
          <button type="button" onClick={() => zoomCentre(2)} aria-label="Zoom in">
            <IconPlus size={16} />
          </button>
          <button type="button" onClick={() => zoomCentre(0.5)} aria-label="Zoom out">
            <IconMinus size={16} />
          </button>
          <button type="button" onClick={reset} aria-label="Show the whole province">
            <IconZoomReset size={16} />
          </button>
          {canFull && (
            <button
              type="button"
              onClick={toggleFull}
              aria-label={full ? 'Leave full screen' : 'Full screen'}
            >
              {full ? <IconArrowsMinimize size={16} /> : <IconArrowsMaximize size={16} />}
            </button>
          )}
        </div>
      </div>
    );
  }
);
