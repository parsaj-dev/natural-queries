import { useEffect, useMemo } from 'react';
import { IconSearch, IconX } from '@tabler/icons-react';
import { useSearchParams } from 'react-router-dom';
import { Drawer } from '@mantine/core';
import { useMediaQuery } from '@mantine/hooks';
import {
  EDGES,
  FAMILIES,
  FAMILY_ORDER,
  NODES,
  rowShare,
  shortCount,
} from '@/components/SchemaMap/layout';
import { SchemaMap } from '@/components/SchemaMap/SchemaMap';
import { TableDetail } from '@/components/SchemaMap/TableDetail';
import { searchTables, TABLES, TOTAL_ROWS } from '@/components/SchemaViewer/schema';
import { warmUp } from '@/db/duckdb';
import classes from './Tables.module.css';

const JOINS = EDGES.filter((edge) => !edge.implied).length;

export function TablesPage() {
  const [params, setParams] = useSearchParams();
  const isPhone = useMediaQuery('(max-width: 48em)');
  const selected = TABLES.some((table) => table.name === params.get('t')) ? params.get('t') : null;
  const search = params.get('find') ?? '';

  // Start DuckDB while the reader looks at the map, so sample rows come quickly.
  useEffect(() => {
    warmUp();
  }, []);

  const update = (changes: Record<string, string | null>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(changes)) {
          if (value) {
            next.set(key, value);
          } else {
            next.delete(key);
          }
        }
        return next;
      },
      { replace: true }
    );

  const open = (name: string | null) => update({ t: name });

  const matches = useMemo(() => {
    if (!search.trim()) {
      return null;
    }
    return new Map(searchTables(TABLES, search).map((match) => [match.table.name, match.columns]));
  }, [search]);

  return (
    <div className={classes.page}>
      <header className={classes.intro}>
        <p className={classes.eyebrow}>The data</p>
        <h1 className={classes.title}>Seventeen tables, one well at the centre</h1>
        <p className={classes.lede}>
          {TOTAL_ROWS.toLocaleString('en-CA')} rows from Alberta&rsquo;s water well reports, with{' '}
          {JOINS} joins between the tables. Pick a table to see its columns, follow a join, or read
          its first rows straight from the Parquet file.
        </p>

        <div className={classes.controls}>
          <label className={classes.search}>
            <IconSearch size={16} aria-hidden="true" />
            <input
              type="search"
              value={search}
              onChange={(event) => update({ find: event.currentTarget.value || null })}
              placeholder="Find a column, like Elevation or Lab"
              aria-label="Find a table or column"
            />
            {search && (
              <button
                type="button"
                onClick={() => update({ find: null })}
                aria-label="Clear the search"
              >
                <IconX size={14} />
              </button>
            )}
          </label>
          <ul className={classes.legend} aria-label="Kinds of table">
            {FAMILY_ORDER.map((family) => (
              <li key={family} data-family={family}>
                {FAMILIES[family].label}
              </li>
            ))}
          </ul>
        </div>
        {matches && (
          <p className={classes.found} role="status">
            {matches.size === 0
              ? 'No table or column has that in its name.'
              : `${matches.size} ${matches.size === 1 ? 'table has' : 'tables have'} a match.`}
          </p>
        )}
      </header>

      {isPhone ? (
        <>
          <PhoneList matches={matches} selected={selected} onSelect={open} />
          <Drawer
            opened={selected !== null}
            onClose={() => open(null)}
            position="bottom"
            size="92%"
            radius={12}
            title={<span className={classes.drawerTitle}>Table</span>}
            classNames={{ body: classes.drawerBody }}
          >
            {selected && <TableDetail name={selected} onOpen={open} />}
          </Drawer>
        </>
      ) : (
        <div className={classes.workspace}>
          <div className={classes.mapFrame}>
            <SchemaMap
              selected={selected}
              onSelect={open}
              matches={matches ? new Set(matches.keys()) : null}
            />
            <p className={classes.mapNote}>
              Lines point from a key to the table it names. Dashed lines match by value; the source
              does not declare them as keys.
            </p>
          </div>
          <aside className={classes.panel} aria-live="polite">
            {selected ? (
              <>
                <button
                  type="button"
                  className={classes.closePanel}
                  onClick={() => open(null)}
                  aria-label="Close the table"
                >
                  <IconX size={16} />
                </button>
                <TableDetail name={selected} onOpen={open} />
              </>
            ) : (
              <StartHere onSelect={open} />
            )}
          </aside>
        </div>
      )}
    </div>
  );
}

function StartHere({ onSelect }: { onSelect: (name: string) => void }) {
  return (
    <div className={classes.start}>
      <h2 className={classes.startTitle}>Where to start</h2>
      <p>
        Most questions begin at{' '}
        <button type="button" className={classes.textLink} onClick={() => onSelect('Wells')}>
          Wells
        </button>
        , one row per well and where it is, or{' '}
        <button type="button" className={classes.textLink} onClick={() => onSelect('Well_Reports')}>
          Well_Reports
        </button>
        , how each well was drilled and built. Everything the driller logged hangs off a report.
      </p>
      <dl className={classes.families}>
        {FAMILY_ORDER.map((family) => (
          <div key={family} data-family={family}>
            <dt>{FAMILIES[family].label}</dt>
            <dd>{FAMILIES[family].blurb}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

interface PhoneListProps {
  matches: Map<string, string[]> | null;
  selected: string | null;
  onSelect: (name: string) => void;
}

// On a phone the map would be too small to read, so the same tables stack by
// kind, each with its size bar and what it joins to.
function PhoneList({ matches, selected, onSelect }: PhoneListProps) {
  return (
    <div className={classes.phoneList}>
      {FAMILY_ORDER.map((family) => {
        const nodes = NODES.filter(
          (node) => node.family === family && (!matches || matches.has(node.table.name))
        ).sort((a, b) => a.x - b.x || a.y - b.y);
        if (nodes.length === 0) {
          return null;
        }
        return (
          <section
            key={family}
            data-family={family}
            className={classes.stratum}
            aria-label={FAMILIES[family].label}
          >
            <h2 className={classes.stratumTitle}>{FAMILIES[family].label}</h2>
            <ul>
              {nodes.map(({ table }) => {
                const targets = EDGES.filter((edge) => edge.from === table.name).map(
                  (edge) => edge.to
                );
                const found = matches?.get(table.name) ?? [];
                return (
                  <li key={table.name}>
                    <button
                      type="button"
                      className={classes.phoneCard}
                      aria-current={selected === table.name ? 'true' : undefined}
                      onClick={() => onSelect(table.name)}
                    >
                      <span className={classes.phoneName}>{table.name}</span>
                      <span className={classes.phoneFacts}>
                        {shortCount(table.rows ?? 0)} rows · {table.columns.length} cols
                      </span>
                      <span className={classes.phoneBar} aria-hidden="true">
                        <span style={{ width: `${rowShare(table.rows) * 100}%` }} />
                      </span>
                      {found.length > 0 ? (
                        <span className={classes.phoneJoins}>
                          Has {found.slice(0, 3).join(', ')}
                        </span>
                      ) : (
                        targets.length > 0 && (
                          <span className={classes.phoneJoins}>Joins {targets.join(', ')}</span>
                        )
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
