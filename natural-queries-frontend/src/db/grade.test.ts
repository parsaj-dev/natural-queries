import { beforeEach, describe, expect, it, vi } from 'vitest';
import { alignColumns, gradeQuery } from './grade';
import { runQuery } from './duckdb';

// DuckDB-WASM cannot run in jsdom, so we mock the query layer and drive
// gradeQuery's branches by controlling what each call returns. The real engine
// is exercised by the Playwright E2E tests.
vi.mock('./duckdb', () => ({ runQuery: vi.fn() }));

const runQueryMock = vi.mocked(runQuery);

const cols = (n: number) => ({
  columns: Array.from({ length: n }, (_, i) => ({ name: `c${i}`, type: 'x' })),
  rows: [],
});

const compareRow = (only_student: number, only_solution: number, n_student: number, n_solution: number) => ({
  columns: [],
  rows: [
    {
      only_student: BigInt(only_student),
      only_solution: BigInt(only_solution),
      n_student: BigInt(n_student),
      n_solution: BigInt(n_solution),
    },
  ],
});

beforeEach(() => {
  runQueryMock.mockReset();
});

describe('gradeQuery', () => {
  it('marks identical result sets correct', async () => {
    runQueryMock
      .mockResolvedValueOnce(cols(2)) // student column count
      .mockResolvedValueOnce(cols(2)) // solution column count
      .mockResolvedValueOnce(compareRow(0, 0, 5, 5)); // comparison

    const result = await gradeQuery('SELECT a, b FROM Wells', 'SELECT a, b FROM Wells');
    expect(result.correct).toBe(true);
    expect(result.feedback).toMatch(/same rows/i);
  });

  it('reports a column-count mismatch', async () => {
    runQueryMock.mockResolvedValueOnce(cols(1)).mockResolvedValueOnce(cols(2));

    const result = await gradeQuery('SELECT a FROM Wells', 'SELECT a, b FROM Wells');
    expect(result.correct).toBe(false);
    expect(result.feedback).toMatch(/column/i);
  });

  it('reports a query that does not run', async () => {
    runQueryMock.mockRejectedValueOnce(new Error('Catalog Error: no such table'));

    const result = await gradeQuery('SELECT * FROM Nope', 'SELECT a FROM Wells');
    expect(result.correct).toBe(false);
    expect(result.feedback).toMatch(/did not run/i);
  });

  it('flags right row count but wrong values', async () => {
    runQueryMock
      .mockResolvedValueOnce(cols(2))
      .mockResolvedValueOnce(cols(2))
      .mockResolvedValueOnce(compareRow(3, 3, 5, 5));

    const result = await gradeQuery('SELECT a, b FROM Wells', 'SELECT a, b FROM Wells WHERE x');
    expect(result.correct).toBe(false);
    expect(result.feedback).toMatch(/right number of rows/i);
  });

  it('puts embedded SQL on its own line so a trailing comment is safe', async () => {
    runQueryMock
      .mockResolvedValueOnce(cols(1))
      .mockResolvedValueOnce(cols(1))
      .mockResolvedValueOnce(compareRow(0, 0, 3, 3));

    const student = 'SELECT Well_ID FROM Wells LIMIT 3 -- my answer';
    const result = await gradeQuery(student, 'SELECT Well_ID FROM Wells LIMIT 3');

    expect(result.correct).toBe(true);
    // The closing paren of the wrap sits on a new line, not after the comment.
    expect(runQueryMock.mock.calls[0][0]).toContain(`${student}\n)`);
  });

  it('flags an empty result set', async () => {
    runQueryMock
      .mockResolvedValueOnce(cols(1))
      .mockResolvedValueOnce(cols(1))
      .mockResolvedValueOnce(compareRow(0, 4, 0, 4));

    const result = await gradeQuery('SELECT a FROM Wells WHERE false', 'SELECT a FROM Wells');
    expect(result.correct).toBe(false);
    expect(result.feedback).toMatch(/no rows/i);
  });

  it('compares float columns at two decimals, like the eval', async () => {
    const typed = (columns: [string, string][]) => ({
      columns: columns.map(([name, type]) => ({ name, type })),
      rows: [],
    });
    runQueryMock
      .mockResolvedValueOnce(typed([['avg_depth', 'Float64'], ['wells', 'Int64']]))
      .mockResolvedValueOnce(typed([['wells', 'Int64'], ['avg_depth', 'Float64']]))
      .mockResolvedValueOnce(compareRow(0, 0, 2, 2));

    const result = await gradeQuery('SELECT ...', 'SELECT ...');
    expect(result.correct).toBe(true);
    const compare = runQueryMock.mock.calls[2][0];
    expect(compare).toContain('SELECT "wells", round("avg_depth", 2) AS "avg_depth" FROM _student');
    expect(compare).toContain('SELECT "wells", round("avg_depth", 2) AS "avg_depth" FROM _solution');
  });

  it('compares exactly when there are no float columns', async () => {
    runQueryMock
      .mockResolvedValueOnce(cols(1))
      .mockResolvedValueOnce(cols(1))
      .mockResolvedValueOnce(compareRow(0, 0, 3, 3));

    await gradeQuery('SELECT c0 FROM Wells', 'SELECT c0 FROM Wells');
    expect(runQueryMock.mock.calls[2][0]).not.toContain('round(');
  });
});

describe('alignColumns', () => {
  it('compares by name when every reference column is present, ignoring extras and order', () => {
    expect(alignColumns(['Depth', 'note', 'well_id'], ['Well_ID', 'Depth'])).toBe('"well_id", "Depth"');
  });

  it('falls back to position when names differ but the counts agree', () => {
    expect(alignColumns(['total'], ['well_count'])).toBe('*');
  });

  it('gives up when names differ and the counts do not agree', () => {
    expect(alignColumns(['a', 'b', 'c'], ['x', 'y'])).toBeNull();
    expect(alignColumns(['a'], ['a', 'b'])).toBeNull();
  });

  it('does not guess between two student columns with the same name', () => {
    expect(alignColumns(['id', 'ID', 'n'], ['id', 'n'])).toBeNull();
  });
});
