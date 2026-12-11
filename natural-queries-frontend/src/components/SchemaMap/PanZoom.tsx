import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import {
  IconArrowsMaximize,
  IconArrowsMinimize,
  IconMinus,
  IconPlus,
  IconZoomReset,
} from '@tabler/icons-react';
import classes from './PanZoom.module.css';

interface View {
  x: number;
  y: number;
  k: number;
}

interface PanZoomProps {
  // The size the content is drawn at, in pixels at scale 1.
  width: number;
  height: number;
  // On a small screen the whole drawing would be unreadable, so it opens no
  // smaller than this and centred on `focus`.
  minStart?: number;
  focus?: { x: number; y: number };
  label: string;
  children: ReactNode;
}

const MIN = 0.2;
const MAX = 2.5;
const clamp = (k: number) => Math.min(MAX, Math.max(MIN, k));

// A window onto a drawing larger than the space it has: drag to move, pinch
// or ctrl-scroll to zoom, buttons for both, and a full screen switch where
// the browser has one.
export function PanZoom({ width, height, minStart = 0, focus, label, children }: PanZoomProps) {
  const frame = useRef<HTMLDivElement>(null);
  const port = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<View>({ x: 0, y: 0, k: 1 });
  const [ready, setReady] = useState(false);
  const [full, setFull] = useState(false);
  const touched = useRef(false);
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const drag = useRef<{ moved: boolean; pinch: number | null }>({ moved: false, pinch: null });

  const fit = useCallback(() => {
    const box = port.current;
    if (!box || box.clientWidth === 0) {
      return;
    }
    const { clientWidth: w, clientHeight: h } = box;
    const whole = Math.min(w / width, h / height);
    if (whole >= minStart || !focus) {
      const k = clamp(whole);
      setView({ k, x: (w - width * k) / 2, y: (h - height * k) / 2 });
    } else {
      const k = clamp(minStart);
      // Centre an axis that fits; otherwise aim at the focus without leaving
      // empty space past either edge.
      const along = (space: number, size: number, at: number) =>
        size * k <= space
          ? (space - size * k) / 2
          : Math.min(12, Math.max(space - size * k - 12, space / 2 - at * k));
      setView({ k, x: along(w, width, focus.x), y: along(h, height, focus.y) });
    }
    setReady(true);
  }, [width, height, minStart, focus]);

  // Fit on first layout, and again when the space changes, until the reader
  // has moved the drawing themselves.
  useLayoutEffect(() => {
    fit();
    const box = port.current;
    if (!box || typeof ResizeObserver === 'undefined') {
      return undefined;
    }
    const observer = new ResizeObserver(() => {
      if (!touched.current) {
        fit();
      }
    });
    observer.observe(box);
    return () => observer.disconnect();
  }, [fit]);

  useEffect(() => {
    const onChange = () => {
      setFull(document.fullscreenElement === frame.current);
      touched.current = false;
    };
    document.addEventListener('fullscreenchange', onChange);
    return () => document.removeEventListener('fullscreenchange', onChange);
  }, []);

  const zoomAt = useCallback((px: number, py: number, factor: number) => {
    touched.current = true;
    setView((current) => {
      const k = clamp(current.k * factor);
      const ratio = k / current.k;
      return { k, x: px - (px - current.x) * ratio, y: py - (py - current.y) * ratio };
    });
  }, []);

  const zoomCentre = (factor: number) => {
    const box = port.current!;
    zoomAt(box.clientWidth / 2, box.clientHeight / 2, factor);
  };

  // React's wheel listener is passive, so this one is attached by hand. A plain
  // scroll still scrolls the page; ctrl or a trackpad pinch zooms.
  useEffect(() => {
    const box = port.current;
    if (!box) {
      return undefined;
    }
    const onWheel = (event: WheelEvent) => {
      if (!event.ctrlKey && !event.metaKey && document.fullscreenElement !== frame.current) {
        return;
      }
      event.preventDefault();
      const rect = box.getBoundingClientRect();
      zoomAt(event.clientX - rect.left, event.clientY - rect.top, Math.exp(-event.deltaY * 0.004));
    };
    box.addEventListener('wheel', onWheel, { passive: false });
    return () => box.removeEventListener('wheel', onWheel);
  }, [zoomAt]);

  const spread = () => {
    const [a, b] = [...pointers.current.values()];
    return Math.hypot(a.x - b.x, a.y - b.y);
  };

  const onPointerDown = (event: React.PointerEvent) => {
    if (event.pointerType === 'mouse' && event.button !== 0) {
      return;
    }
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (pointers.current.size === 1) {
      drag.current = { moved: false, pinch: null };
    } else if (pointers.current.size === 2) {
      drag.current.pinch = spread();
      drag.current.moved = true;
    }
  };

  const onPointerMove = (event: React.PointerEvent) => {
    const last = pointers.current.get(event.pointerId);
    if (!last) {
      return;
    }
    const dx = event.clientX - last.x;
    const dy = event.clientY - last.y;
    if (pointers.current.size === 2) {
      pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
      const now = spread();
      const [a, b] = [...pointers.current.values()];
      const rect = port.current!.getBoundingClientRect();
      if (drag.current.pinch) {
        zoomAt(
          (a.x + b.x) / 2 - rect.left,
          (a.y + b.y) / 2 - rect.top,
          now / drag.current.pinch
        );
      }
      drag.current.pinch = now;
      return;
    }
    // A small wobble is still a click on whatever is under the pointer.
    if (!drag.current.moved && Math.hypot(dx, dy) < 5) {
      return;
    }
    if (!drag.current.moved) {
      drag.current.moved = true;
      port.current?.setPointerCapture(event.pointerId);
    }
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    touched.current = true;
    setView((current) => ({ ...current, x: current.x + dx, y: current.y + dy }));
  };

  const onPointerUp = (event: React.PointerEvent) => {
    pointers.current.delete(event.pointerId);
    drag.current.pinch = null;
  };

  // The click that ends a drag must not open the card it ended on.
  const onClickCapture = (event: React.MouseEvent) => {
    if (drag.current.moved) {
      event.stopPropagation();
      event.preventDefault();
      drag.current.moved = false;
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
    <div ref={frame} className={classes.frame} data-full={full || undefined}>
      <div
        ref={port}
        className={classes.port}
        role="group"
        aria-label={label}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        onClickCapture={onClickCapture}
      >
        <div
          className={classes.sheet}
          style={{
            width,
            height,
            transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})`,
            visibility: ready ? 'visible' : 'hidden',
          }}
        >
          {children}
        </div>
      </div>
      <div className={classes.tools}>
        <button type="button" onClick={() => zoomCentre(1.25)} aria-label="Zoom in">
          <IconPlus size={16} />
        </button>
        <button type="button" onClick={() => zoomCentre(0.8)} aria-label="Zoom out">
          <IconMinus size={16} />
        </button>
        <button
          type="button"
          onClick={() => {
            touched.current = false;
            fit();
          }}
          aria-label="Reset the view"
        >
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
