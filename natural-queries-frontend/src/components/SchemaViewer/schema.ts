// The tables the browser shows. The JSON is generated from the API's own schema
// (natural-queries-backend: `uv run python -m app.schema.export`), so this is
// the schema the model is given, not a second copy that can drift.
import data from '@/data/schema.json';

export interface SchemaColumn {
  name: string;
  type: string;
  note?: string;
  key?: boolean;
  joins?: { table: string; column: string };
}

export interface SchemaTable {
  name: string;
  description: string;
  rows: number | null;
  columns: SchemaColumn[];
}

export const TABLES: SchemaTable[] = data.tables;

export const TOTAL_ROWS = TABLES.reduce((sum, table) => sum + (table.rows ?? 0), 0);

export interface Reference {
  table: string;
  column: string;
}

// For each table, the columns in other tables that join to it.
export function referencesTo(tables: SchemaTable[]): Map<string, Reference[]> {
  const incoming = new Map<string, Reference[]>();
  for (const table of tables) {
    for (const column of table.columns) {
      if (column.joins && column.joins.table !== table.name) {
        const list = incoming.get(column.joins.table) ?? [];
        list.push({ table: table.name, column: column.name });
        incoming.set(column.joins.table, list);
      }
    }
  }
  return incoming;
}

export interface Match {
  table: SchemaTable;
  // Columns whose name matched, when the table name itself did not.
  columns: string[];
}

// Tables whose name, or one of whose columns, contains the search text.
export function searchTables(tables: SchemaTable[], text: string): Match[] {
  const needle = text.trim().toLowerCase().replace(/\s+/g, '_');
  if (!needle) {
    return tables.map((table) => ({ table, columns: [] }));
  }
  const matches: Match[] = [];
  for (const table of tables) {
    if (table.name.toLowerCase().includes(needle)) {
      matches.push({ table, columns: [] });
      continue;
    }
    const columns = table.columns
      .filter((column) => column.name.toLowerCase().includes(needle))
      .map((column) => column.name);
    if (columns.length > 0) {
      matches.push({ table, columns });
    }
  }
  return matches;
}
