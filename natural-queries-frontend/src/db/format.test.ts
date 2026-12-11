import { describe, expect, it } from 'vitest';
import { aggregateAliases, formatCell, isCountColumn } from './format';

describe('formatCell', () => {
  it('renders null and undefined as NULL', () => {
    expect(formatCell(null, 'Int32')).toBe('NULL');
    expect(formatCell(undefined, 'Utf8')).toBe('NULL');
  });

  it('stringifies BigInt (Arrow 64-bit ints)', () => {
    expect(formatCell(836589n, 'Int64')).toBe('836589');
  });

  it('formats a date-only timestamp without the time part', () => {
    const midnight = new Date('2023-10-15T00:00:00.000Z').getTime();
    expect(formatCell(midnight, 'Timestamp<MILLISECOND>')).toBe('2023-10-15');
  });

  it('formats a timestamp with a time component', () => {
    const ms = new Date('2023-10-15T13:45:30.000Z').getTime();
    expect(formatCell(ms, 'Timestamp<MILLISECOND>')).toBe('2023-10-15 13:45:30');
  });

  it('renders booleans as words', () => {
    expect(formatCell(true, 'Bool')).toBe('true');
    expect(formatCell(false, 'Bool')).toBe('false');
  });

  it('keeps finite numbers and nulls non-finite ones', () => {
    expect(formatCell(1.7, 'Float64')).toBe('1.7');
    expect(formatCell(Infinity, 'Float64')).toBe('NULL');
  });

  it('serializes objects, converting nested BigInt', () => {
    expect(formatCell({ n: 5n }, 'Struct')).toBe('{"n":"5"}');
  });

  it('rounds float tails for display and keeps them when asked for exact values', () => {
    expect(formatCell(213.91212121212124, 'Float64')).toBe('213.9121');
    expect(formatCell(0.30000000000000004, 'Float64')).toBe('0.3');
    expect(formatCell(0.000012345, 'Float64')).toBe('0.0000123');
    expect(formatCell(42, 'Float64')).toBe('42');
    expect(formatCell(213.91212121212124, 'Float64', { exact: true })).toBe('213.91212121212124');
  });
});

describe('counts', () => {
  it('groups the digits of an integer when asked', () => {
    expect(formatCell(175498n, 'Int64', { grouped: true })).toBe('175,498');
    expect(formatCell(9878058, 'Int32', { grouped: true })).toBe('9,878,058');
    expect(formatCell(-1200, 'Int32', { grouped: true })).toBe('-1,200');
    expect(formatCell(175498n, 'Int64')).toBe('175498');
  });

  it('groups only integers that come from count() or sum()', () => {
    const sql = `SELECT Drilling_Company, count(*) AS well_count, sum(n) total_wells,
      count(DISTINCT year) AS "Years", count(*) FILTER (WHERE x > 1) AS deep,
      sum(n) OVER (PARTITION BY y) AS running, count(*) + 1 AS shifted,
      floor(Elevation / 500) * 500 AS elevation_band, max(year) AS drill_year
      FROM wells GROUP BY 1`;
    expect(isCountColumn('well_count', 'Int64', sql)).toBe(true);
    expect(isCountColumn('total_wells', 'Int64', sql)).toBe(true);
    expect(isCountColumn('Years', 'Int64', sql)).toBe(true);
    expect(isCountColumn('deep', 'Int64', sql)).toBe(true);
    expect(isCountColumn('running', 'Int64', sql)).toBe(true);
    expect(isCountColumn('count_star()', 'Int64', 'SELECT count(*) FROM wells')).toBe(true);
    expect(isCountColumn('shifted', 'Int64', sql)).toBe(false);
    expect(isCountColumn('elevation_band', 'Int64', sql)).toBe(false);
    expect(isCountColumn('drill_year', 'Int64', sql)).toBe(false);
    expect(isCountColumn('Well_ID', 'Int32', 'SELECT Well_ID FROM wells')).toBe(false);
    expect(isCountColumn('well_count', 'Float64', sql)).toBe(false);
  });

  it('does not take a keyword after an unaliased count for its name', () => {
    expect(aggregateAliases('SELECT count(*) FROM wells')).toEqual(new Set());
    expect(aggregateAliases("SELECT count(*) as n, sum(depth) FROM t WHERE note = ')'")).toEqual(
      new Set(['n'])
    );
  });
});
