import { useEffect, useMemo, useRef, useState } from 'react';
import { IconArrowRight, IconKey, IconLink, IconRefresh } from '@tabler/icons-react';
import { ResultsPanel, type ResultsColumn } from '@/components/Results/ResultsPanel';
import { runQuery, type QueryResult } from '@/db/duckdb';
import { formatCell, isNumericType } from '@/db/format';
import { edgesOf, FAMILIES, NODE_BY_NAME } from './layout';
import classes from './TableDetail.module.css';

const SAMPLE_ROWS = 25;
const count = (value: number) => value.toLocaleString('en-CA');

type Tab = 'columns' | 'rows';
type Row = Record<string, unknown>;

interface TableDetailProps {
  name: string;
  onOpen: (name: string) => void;
}

export function TableDetail({ name, onOpen }: TableDetailProps) {
  const node = NODE_BY_NAME.get(name)!;
  const { table, family } = node;
  const [tab, setTab] = useState<Tab>('columns');
  const heading = useRef<HTMLHeadingElement>(null);

  const joins = useMemo(() => edgesOf(name), [name]);
  const outgoing = joins.filter((edge) => edge.from === name);
  const incoming = joins.filter((edge) => edge.to === name && edge.from !== name);
  const joinColumn = new Map(outgoing.map((edge) => [edge.column, edge]));

  // Following a join keeps the open tab, so you can walk the data from table to
  // table. Focus moves to the new name so a screen reader announces it.
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
  }, [name]);

  return (
    <article className={classes.detail} data-family={family} aria-labelledby="table-detail-name">
      <p className={classes.family}>{FAMILIES[family].label}</p>
      <h2 id="table-detail-name" ref={heading} tabIndex={-1} className={classes.name}>
        {table.name}
      </h2>
      <p className={classes.description}>{table.description}</p>

      <dl className={classes.stats}>
        <div>
          <dt>Rows</dt>
          <dd>{table.rows === null ? 'unknown' : count(table.rows)}</dd>
        </div>
        <div>
          <dt>Columns</dt>
          <dd>{table.columns.length}</dd>
        </div>
        <div>
          <dt>Joins</dt>
          <dd>{joins.length}</dd>
        </div>
      </dl>

      {joins.length > 0 && (
        <section className={classes.joins} aria-label="Joins">
          {outgoing.map((edge) => (
            <button
              key={edge.id}
              type="button"
              className={classes.join}
              onClick={() => onOpen(edge.to)}
            >
              <span className={classes.joinColumn}>{edge.column}</span>
              <IconArrowRight size={13} aria-hidden="true" />
              <span className={classes.joinTable}>{edge.to}</span>
              {edge.implied && <span className={classes.implied}>by value</span>}
            </button>
          ))}
          {incoming.map((edge) => (
            <button
              key={edge.id}
              type="button"
              className={classes.join}
              onClick={() => onOpen(edge.from)}
            >
              <span className={classes.joinTable}>{edge.from}</span>
              <IconArrowRight size={13} aria-hidden="true" />
              <span className={classes.joinColumn}>{edge.toColumn}</span>
              {edge.implied && <span className={classes.implied}>by value</span>}
            </button>
          ))}
        </section>
      )}

      <div className={classes.tabs} role="tablist" aria-label={`${table.name} details`}>
        <button
          type="button"
          role="tab"
          id="tab-columns"
          aria-selected={tab === 'columns'}
          aria-controls="panel-columns"
          className={classes.tab}
          onClick={() => setTab('columns')}
        >
          Columns
        </button>
        <button
          type="button"
          role="tab"
          id="tab-rows"
          aria-selected={tab === 'rows'}
          aria-controls="panel-rows"
          className={classes.tab}
          onClick={() => setTab('rows')}
        >
          Sample rows
        </button>
      </div>

      {tab === 'columns' ? (
        <ul
          className={classes.columns}
          id="panel-columns"
          role="tabpanel"
          aria-labelledby="tab-columns"
        >
          {table.columns.map((column) => {
            const edge = joinColumn.get(column.name);
            return (
              <li key={column.name} className={classes.column}>
                <div className={classes.columnHead}>
                  <span className={classes.columnName}>
                    {column.key && (
                      <IconKey size={13} aria-label="Primary key" className={classes.keyIcon} />
                    )}
                    {column.name}
                  </span>
                  <span className={classes.columnType}>{column.type}</span>
                </div>
                {(edge || column.note) && (
                  <p className={classes.columnNote}>
                    {edge && (
                      <button
                        type="button"
                        className={classes.inlineJoin}
                        onClick={() => onOpen(edge.to)}
                      >
                        <IconLink size={12} aria-hidden="true" />
                        {edge.to}.{edge.toColumn}
                      </button>
                    )}
                    {column.note}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <div id="panel-rows" role="tabpanel" aria-labelledby="tab-rows">
          <SampleRows name={table.name} />
        </div>
      )}
    </article>
  );
}

// The first rows of the table, read from its Parquet file by DuckDB running in
// the page. Nothing goes through the API.
function SampleRows({ name }: { name: string }) {
  const [result, setResult] = useState<QueryResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let live = true;
    setLoading(true);
    setError(null);
    runQuery(`SELECT * FROM "${name}" LIMIT ${SAMPLE_ROWS}`)
      .then((value) => live && setResult(value))
      .catch(
        (cause: unknown) => live && setError(cause instanceof Error ? cause.message : String(cause))
      )
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [name, attempt]);

  const columns = useMemo<ResultsColumn<Row>[]>(
    () =>
      (result?.columns ?? []).map((column) => ({
        key: column.name,
        header: column.name,
        numeric: isNumericType(column.type),
        render: (row) => formatCell(row[column.name], column.type),
      })),
    [result]
  );

  if (error) {
    return (
      <div className={classes.sampleError} role="alert">
        <p>DuckDB could not read this table: {error}</p>
        <button
          type="button"
          className={classes.retry}
          onClick={() => setAttempt((value) => value + 1)}
        >
          <IconRefresh size={14} aria-hidden="true" />
          Try again
        </button>
      </div>
    );
  }

  if (loading || !result) {
    return (
      <div className={classes.sampleLoading} role="status">
        <span className={classes.loadingBar} aria-hidden="true" />
        Reading the first {SAMPLE_ROWS} rows of {name}.parquet in your browser
      </div>
    );
  }

  return (
    <>
      <p className={classes.sampleNote}>
        The first {SAMPLE_ROWS} rows, read from the Parquet file by DuckDB in your browser in{' '}
        {Math.round(result.ms ?? 0)} ms.
      </p>
      <ResultsPanel
        rows={result.rows}
        columns={columns}
        title={`Sample rows of ${name}`}
        height={420}
      />
    </>
  );
}
