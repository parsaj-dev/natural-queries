import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  loadMeta,
  paramsFromView,
  viewFromParams,
  type MapMeta,
  type MapView,
  type WellPoint,
} from '@/components/WellMap/tiles';
import { WellMap, type WellMapHandle } from '@/components/WellMap/WellMap';
import classes from './Map.module.css';
import tables from './Tables.module.css';

// Close enough that the half-mile square around a point fills a good part of the map.
const CLOSE = 2 ** 14.7;
const count = (n: number) => n.toLocaleString('en-CA');

export function MapPage() {
  const [params, setParams] = useSearchParams();
  const [start] = useState(() => viewFromParams(params));
  const [meta, setMeta] = useState<MapMeta | null>(null);
  const [failed, setFailed] = useState(false);
  const [selected, setSelected] = useState<WellPoint | null>(null);
  const map = useRef<WellMapHandle>(null);

  useEffect(() => {
    loadMeta()
      .then(setMeta)
      .catch(() => setFailed(true));
  }, []);

  // The address follows the map, so any view can be shared.
  const remember = useCallback(
    (view: MapView | null) => setParams(view ? paramsFromView(view) : {}, { replace: true }),
    [setParams]
  );

  const showTop = () => {
    if (meta) {
      setSelected(null);
      map.current?.flyTo({ lon: meta.top.lon, lat: meta.top.lat, scale: CLOSE });
      map.current?.selectAt(meta.top.lon, meta.top.lat);
    }
  };

  return (
    <div className={tables.page}>
      <header className={tables.intro}>
        <p className={tables.eyebrow}>The map</p>
        <h1 className={tables.title}>
          {meta ? `${count(meta.wells)} wells, where the records put them` : 'Where the wells are'}
        </h1>
        <p className={tables.lede}>
          Zoom in and many of the dots line up in a grid. Those records give a piece of the survey,
          like a quarter section, instead of a measured spot, so the wells recorded that way all get
          the same point.
          {meta &&
            ` ${Math.round((100 * meta.sharing) / meta.wells)}% of the wells share their exact coordinates with another.`}
        </p>
        <div className={classes.actions}>
          <button type="button" className={classes.primary} onClick={showTop} disabled={!meta}>
            {meta ? `Show the ${count(meta.top.n)} wells on one point` : 'Loading the map'}
          </button>
          <ul className={classes.key} aria-label="What the dots mean">
            <li>One well</li>
            <li data-stacked>Several wells, one point</li>
          </ul>
        </div>
      </header>

      {failed && (
        <p className={classes.failed} role="alert">
          The map data did not load. Reload the page to try again.
        </p>
      )}

      {meta && (
        <div className={classes.workspace}>
          <div className={tables.mapFrame} data-pannable>
            <WellMap
              ref={map}
              meta={meta}
              start={start}
              selected={selected}
              onSelect={setSelected}
              onSettle={remember}
            />
            <p className={tables.mapNote}>
              Drag to move. Pinch, ctrl and scroll, or the buttons to zoom. Pick a dot to see what
              is there.
            </p>
          </div>
          <aside className={classes.panel} aria-live="polite">
            {selected ? <PointDetail point={selected} /> : <Hint />}
          </aside>
        </div>
      )}
    </div>
  );
}

function Hint() {
  return (
    <>
      <h2 className={classes.panelTitle}>Reading the map</h2>
      <p>
        A coordinate here always has six decimals, which looks accurate to about ten centimetres.
        Often it only means the well is somewhere in a half-mile square.
      </p>
      <p>
        The <code>GPS_Obtained</code> column in the Wells table says how each location was obtained.
        Check it before measuring a distance.
      </p>
    </>
  );
}

function PointDetail({ point }: { point: WellPoint }) {
  return (
    <>
      <h2 className={classes.panelTitle}>
        {count(point.n)} {point.n === 1 ? 'well' : 'wells'} on this point
      </h2>
      <dl className={classes.facts}>
        <div>
          <dt>Latitude, longitude</dt>
          <dd>
            {point.lat.toFixed(6)}, {point.lon.toFixed(6)}
          </dd>
        </div>
        {point.land && (
          <div>
            <dt>Land description</dt>
            <dd>{point.land}</dd>
          </div>
        )}
      </dl>
      {point.quarter && point.n > 1 && (
        <p>
          All of them are recorded in the same quarter section, the half-mile square drawn around
          the point. The coordinates cannot say where in it each one is.
        </p>
      )}
      {!point.land && point.n > 1 && (
        <p>These wells share a point, but their land descriptions differ or are incomplete.</p>
      )}
    </>
  );
}
