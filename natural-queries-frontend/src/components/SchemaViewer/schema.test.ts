import { describe, expect, it } from 'vitest';
import { referencesTo, searchTables, TABLES, TOTAL_ROWS, type SchemaTable } from './schema';

const table = (name: string, columns: SchemaTable['columns']): SchemaTable => ({
  name,
  description: '',
  rows: 1,
  columns,
});

const SAMPLE = [
  table('Wells', [{ name: 'Well_ID', type: 'INTEGER', key: true }]),
  table('Well_Reports', [
    { name: 'Well_Report_ID', type: 'INTEGER', key: true },
    { name: 'Well_ID', type: 'INTEGER', joins: { table: 'Wells', column: 'Well_ID' } },
    { name: 'Total_Depth_Drilled', type: 'DOUBLE' },
  ]),
];

describe('the generated schema', () => {
  it('has the 17 tables and every join points at a real column', () => {
    expect(TABLES).toHaveLength(17);
    expect(TOTAL_ROWS).toBeGreaterThan(9_000_000);
    for (const item of TABLES) {
      for (const column of item.columns) {
        if (column.joins) {
          const target = TABLES.find((other) => other.name === column.joins?.table);
          expect(target?.columns.some((other) => other.name === column.joins?.column)).toBe(true);
        }
      }
    }
  });
});

describe('referencesTo', () => {
  it('lists the columns that join to each table', () => {
    expect(referencesTo(SAMPLE).get('Wells')).toEqual([{ table: 'Well_Reports', column: 'Well_ID' }]);
    expect(referencesTo(SAMPLE).get('Well_Reports')).toBeUndefined();
  });
});

describe('searchTables', () => {
  it('returns everything for an empty search', () => {
    expect(searchTables(SAMPLE, '  ')).toHaveLength(2);
  });

  it('matches table names, and column names when the table name does not match', () => {
    expect(searchTables(SAMPLE, 'report').map((match) => match.table.name)).toEqual(['Well_Reports']);
    expect(searchTables(SAMPLE, 'total depth')).toEqual([
      { table: SAMPLE[1], columns: ['Total_Depth_Drilled'] },
    ]);
    expect(searchTables(SAMPLE, 'nothing')).toEqual([]);
  });
});
