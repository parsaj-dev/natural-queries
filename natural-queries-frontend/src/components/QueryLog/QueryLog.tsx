import type { CSSProperties } from 'react';
import classes from './QueryLog.module.css';

export type LogState = 'pending' | 'active' | 'pass' | 'fail' | 'note';

export interface LogEntry {
  id: string;
  label: string;
  detail?: string;
  ms?: number;
  state: LogState;
}

const STATE_TEXT: Record<LogState, string> = {
  pending: 'not started',
  active: 'in progress',
  pass: 'passed',
  fail: 'failed',
  note: 'note',
};

export function formatMs(ms: number): string {
  if (ms < 1) {
    return '<1 ms';
  }
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

// The stages a question passes through, shown before anything has been asked.
export const IDLE_LOG: LogEntry[] = [
  { id: 'schema', label: 'Schema read', detail: 'The API picks the tables the question needs', state: 'pending' },
  { id: 'draft', label: 'SQL drafted', detail: 'A language model writes one query', state: 'pending' },
  { id: 'parse', label: 'It parses', detail: 'Valid DuckDB SQL', state: 'pending' },
  { id: 'read_only', label: 'It only reads', detail: 'One SELECT, nothing that writes', state: 'pending' },
  { id: 'bind', label: 'It fits the schema', detail: 'Every table and column exists', state: 'pending' },
  { id: 'run', label: 'Run in your browser', detail: 'DuckDB reads the Parquet files directly', state: 'pending' },
];

interface QueryLogProps {
  entries: LogEntry[];
  title: string;
}

// The query log: one line per pipeline stage, drawn down a depth track the way
// a driller's log records what was found at each depth.
export function QueryLog({ entries, title }: QueryLogProps) {
  // Timing bars share one scale, the slowest step, so the eye sees where the
  // time went: almost all of it is the model writing the draft.
  const slowest = Math.max(0, ...entries.map((entry) => entry.ms ?? 0));
  return (
    <section className={classes.log} aria-label={title}>
      <h2 className={classes.title}>{title}</h2>
      <ol className={classes.track} aria-live="polite">
        {entries.map((entry) => (
          <li key={entry.id} className={classes.entry} data-state={entry.state}>
            <span className={classes.mark} aria-hidden="true" />
            <div className={classes.body}>
              <div className={classes.row}>
                <span className={classes.label}>
                  {entry.label}
                  <span className={classes.srOnly}>, {STATE_TEXT[entry.state]}</span>
                </span>
                {entry.ms !== undefined && <span className={classes.ms}>{formatMs(entry.ms)}</span>}
              </div>
              {entry.ms !== undefined && slowest > 0 && (
                <span
                  className={classes.bar}
                  style={{ '--nq-share': `${Math.max(1, (entry.ms / slowest) * 100).toFixed(1)}%` } as CSSProperties}
                  aria-hidden="true"
                />
              )}
              {entry.detail && <p className={classes.detail}>{entry.detail}</p>}
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
