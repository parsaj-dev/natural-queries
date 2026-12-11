import { describe, expect, it } from 'vitest';
import { formatCell, isCountColumn } from './format';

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

  it('treats computed integer columns as counts, but not ids, years or stored columns', () => {
    expect(isCountColumn('well_count', 'Int64')).toBe(true);
    expect(isCountColumn('count_star()', 'Int64')).toBe(true);
    expect(isCountColumn('total_wells', 'Int64')).toBe(true);
    expect(isCountColumn('Well_ID', 'Int32')).toBe(false);
    expect(isCountColumn('Chemical_Analysis_ID', 'Int32')).toBe(false);
    expect(isCountColumn('Decimal_Places', 'Int32')).toBe(false);
    expect(isCountColumn('drill_year', 'Int64')).toBe(false);
    expect(isCountColumn('decade', 'Int64')).toBe(false);
    expect(isCountColumn('well_count', 'Float64')).toBe(false);
  });
});
