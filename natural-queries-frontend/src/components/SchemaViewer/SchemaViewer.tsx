import { useEffect, useMemo, useRef, useState } from 'react';
import { IconArrowLeft } from '@tabler/icons-react';
import { Modal } from '@mantine/core';
import { useMediaQuery } from '@mantine/hooks';
import { Link } from 'react-router-dom';
import { referencesTo, searchTables, TABLES, TOTAL_ROWS, type SchemaTable } from './schema';
import classes from './SchemaViewer.module.css';

interface SchemaViewerProps {
  opened: boolean;
  onClose: () => void;
}

const count = (value: number) => value.toLocaleString('en-CA');
const INCOMING = referencesTo(TABLES);

function TableDetail({ table, onOpen }: { table: SchemaTable; onOpen: (name: string) => void }) {
  const incoming = INCOMING.get(table.name) ?? [];
  const heading = useRef<HTMLHeadingElement>(null);

  // Opening a table moves focus to its name, so the change is announced.
  useEffect(() => {
    heading.current?.focus();
  }, [table.name]);

  return (
    <article className={classes.detail} aria-labelledby="schema-table-name">
      <h3 id="schema-table-name" ref={heading} tabIndex={-1} className={classes.tableName}>
        {table.name}
      </h3>
      <p className={classes.facts}>
        {table.rows !== null && `${count(table.rows)} rows, `}
        {table.columns.length} columns
      </p>
      {table.description && <p className={classes.description}>{table.description}</p>}

      <div className={classes.scroll}>
        <table className={classes.columns}>
          <thead>
            <tr>
              <th scope="col">Column</th>
              <th scope="col">Type</th>
              <th scope="col">Notes</th>
            </tr>
          </thead>
          <tbody>
            {table.columns.map((column) => (
              <tr key={column.name}>
                <th scope="row">{column.name}</th>
                <td className={classes.type}>{column.type}</td>
                <td>
                  {column.key && !/primary key/i.test(column.note ?? '') && (
                    <span className={classes.key}>Primary key. </span>
                  )}
                  {column.joins && (
                    <>
                      Joins to{' '}
                      <button type="button" className={classes.link} onClick={() => onOpen(column.joins!.table)}>
                        {column.joins.table}.{column.joins.column}
                      </button>
                      .{' '}
                    </>
                  )}
                  {column.note}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {incoming.length > 0 && (
        <section className={classes.incoming} aria-label={`Tables that join to ${table.name}`}>
          <h4 className={classes.smallTitle}>Tables that join to this one</h4>
          <ul>
            {incoming.map((reference) => (
              <li key={`${reference.table}.${reference.column}`}>
                <button type="button" className={classes.link} onClick={() => onOpen(reference.table)}>
                  {reference.table}
                </button>{' '}
                through {reference.column}
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}

export default function SchemaViewer({ opened, onClose }: SchemaViewerProps) {
  const isNarrow = useMediaQuery('(max-width: 48em)');
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState<string | null>(null);

  const matches = useMemo(() => searchTables(TABLES, search), [search]);
  const table = TABLES.find((item) => item.name === selected) ?? null;
  // A phone shows one pane at a time: the list, or the table that was opened.
  const showList = !isNarrow || !table;
  const showDetail = !isNarrow || table;

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      fullScreen={isNarrow}
      size="72rem"
      radius={4}
      padding={0}
      title={`The ${TABLES.length} tables`}
      classNames={{ content: classes.content, header: classes.header, title: classes.title, body: classes.body }}
    >
      {showList && (
        <nav className={classes.list} aria-label="Tables">
          <input
            className={classes.search}
            type="search"
            value={search}
            onChange={(event) => setSearch(event.currentTarget.value)}
            placeholder="Find a table or column"
            aria-label="Find a table or column"
          />
          <ul>
            {matches.map(({ table: item, columns }) => (
              <li key={item.name}>
                <button
                  type="button"
                  className={classes.item}
                  aria-current={item.name === selected ? 'true' : undefined}
                  onClick={() => setSelected(item.name)}
                >
                  <span className={classes.itemName}>{item.name}</span>
                  {item.rows !== null && <span className={classes.itemRows}>{count(item.rows)}</span>}
                  {columns.length > 0 && (
                    <span className={classes.itemColumns}>
                      {columns.slice(0, 4).join(', ')}
                      {columns.length > 4 && ` and ${columns.length - 4} more`}
                    </span>
                  )}
                </button>
              </li>
            ))}
          </ul>
          {matches.length === 0 && <p className={classes.none}>No table or column has that in its name.</p>}
        </nav>
      )}

      {showDetail && (
        <div className={classes.pane}>
          {table ? (
            <>
              {isNarrow && (
                <button type="button" className={classes.back} onClick={() => setSelected(null)}>
                  <IconArrowLeft size={15} aria-hidden="true" />
                  All tables
                </button>
              )}
              <TableDetail table={table} onOpen={setSelected} />
            </>
          ) : (
            <div className={classes.welcome}>
              <p>
                {count(TOTAL_ROWS)} rows across {TABLES.length} tables, from Alberta&rsquo;s water well
                reports. Most questions start at one of two tables:
              </p>
              <ul>
                <li>
                  <button type="button" className={classes.link} onClick={() => setSelected('Wells')}>
                    Wells
                  </button>{' '}
                  holds one row per well and where it is.
                </li>
                <li>
                  <button type="button" className={classes.link} onClick={() => setSelected('Well_Reports')}>
                    Well_Reports
                  </button>{' '}
                  holds how each well was drilled and built. Geology, screens, pump tests and seals
                  hang off a report.
                </li>
              </ul>
              <p>
                Pick a table to see its columns and what joins to what. The number beside each table
                is its row count.
              </p>
              <p>
                <Link to="/tables" className={classes.link} onClick={onClose}>
                  See them all on one map, with sample rows
                </Link>
              </p>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
