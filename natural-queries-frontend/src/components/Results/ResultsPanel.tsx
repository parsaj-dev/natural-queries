import type { CSSProperties, ReactNode } from 'react';
import { IconX } from '@tabler/icons-react';
import classes from './ResultsPanel.module.css';

export interface ResultsColumn<T> {
  key: string;
  header: string;
  // Custom cell renderer. Falls back to the row value at `key` when omitted.
  render?: (row: T) => ReactNode;
  // Right-align numeric columns so digits line up.
  numeric?: boolean;
  // Share of the column's largest value, 0 to 1, drawn as a bar behind the
  // cell. Only for counts, where the length of the bar means something.
  bar?: (row: T) => number;
}

interface ResultsPanelProps<T> {
  rows: T[];
  columns: ResultsColumn<T>[];
  title?: string;
  // Scroll area height. Leave undefined to let the table grow with its content.
  height?: number | string;
  // When provided, renders a close button in the header.
  onClose?: () => void;
  // Extra text after the row count, for example the query time.
  meta?: string;
  // Buttons shown on the right of the header.
  actions?: ReactNode;
}

const countLabel = (count: number) => `${count.toLocaleString('en-CA')} ${count === 1 ? 'row' : 'rows'}`;

// Shared query-results table used by the Ask and Learn pages.
export function ResultsPanel<T>({
  rows,
  columns,
  title = 'Results',
  height,
  onClose,
  meta,
  actions,
}: ResultsPanelProps<T>) {
  return (
    <section className={classes.panel} aria-label={title}>
      <div className={classes.header}>
        <p className={classes.summary}>
          <strong>{countLabel(rows.length)}</strong>
          {meta && <span>{meta}</span>}
        </p>
        <div className={classes.actions}>
          {actions}
          {onClose && (
            <button type="button" className={classes.close} onClick={onClose} aria-label="Hide results">
              <IconX size={16} />
            </button>
          )}
        </div>
      </div>
      <div className={classes.scroll} style={{ maxHeight: height }}>
        <table className={classes.table}>
          <thead>
            <tr>
              {columns.map((column) => (
                <th key={column.key} scope="col" data-numeric={column.numeric || undefined}>
                  {column.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, rowIndex) => (
              <tr key={rowIndex}>
                {columns.map((column) => (
                  <td
                    key={column.key}
                    data-numeric={column.numeric || undefined}
                    data-bar={column.bar ? true : undefined}
                    style={column.bar ? ({ '--nq-bar': `${(column.bar(row) * 100).toFixed(1)}%` } as CSSProperties) : undefined}
                  >
                    {column.render
                      ? column.render(row)
                      : ((row[column.key as keyof T] as ReactNode) ?? 'NULL')}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <p className={classes.empty}>The query ran and matched no rows.</p>}
      </div>
    </section>
  );
}
