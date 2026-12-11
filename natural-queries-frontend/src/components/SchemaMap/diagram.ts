// The entity diagram: the same tables and joins as the map, but each card
// lists its columns and every line runs from the column that holds a key to
// the column it names. Built from the generated schema, so it cannot drift.
import type { SchemaColumn } from '@/components/SchemaViewer/schema';
import { EDGES, NODES, type Family, type MapEdge, type MapNode } from './layout';

export const CARD_W = 264;
export const HEAD_H = 42;
export const ROW_H = 20;
// A card shows its keys and join columns first, then fills up to this many.
export const MAX_ROWS = 8;

const GAP_X = 78;
const GAP_Y = 26;
const PAD = 28;

export type Role = 'key' | 'join' | null;

export interface DiagramRow {
  column: SchemaColumn;
  role: Role;
}

export interface DiagramNode {
  name: string;
  family: Family;
  columns: number;
  rows: DiagramRow[];
  // Columns the card leaves out.
  more: number;
  x: number;
  y: number;
  h: number;
}

// Columns at either end of a join, per table.
const JOINED = new Map<string, Set<string>>();
for (const edge of EDGES) {
  for (const [table, column] of [
    [edge.from, edge.column],
    [edge.to, edge.toColumn],
  ]) {
    JOINED.set(table, (JOINED.get(table) ?? new Set()).add(column));
  }
}
const SOURCES = new Set(EDGES.map((edge) => edge.id));

export function pickRows(node: MapNode, limit = MAX_ROWS): { rows: DiagramRow[]; more: number } {
  const { table } = node;
  const joined = JOINED.get(table.name) ?? new Set<string>();
  const role = (column: SchemaColumn): Role => {
    if (column.key) {
      return 'key';
    }
    return SOURCES.has(`${table.name}.${column.name}`) ? 'join' : null;
  };
  const rank = (column: SchemaColumn) => {
    if (column.key) {
      return 0;
    }
    return joined.has(column.name) ? 1 : 2;
  };
  const sorted = table.columns
    .map((column, index) => ({ column, index }))
    .sort((a, b) => rank(a.column) - rank(b.column) || a.index - b.index);
  // Never cut a column a line has to reach.
  const needed = sorted.filter((item) => rank(item.column) < 2).length;
  const shown = sorted.slice(0, Math.max(limit, needed));
  return {
    rows: shown.map(({ column }) => ({ column, role: role(column) })),
    more: table.columns.length - shown.length,
  };
}

// The map's four columns, each stacked top to bottom in the map's order.
function place(): DiagramNode[] {
  const columns = [...new Set(NODES.map((node) => node.x))].sort((a, b) => a - b);
  const placed: DiagramNode[] = [];
  const heights: number[] = [];
  columns.forEach((mapX, index) => {
    let y = PAD;
    for (const node of NODES.filter((item) => item.x === mapX).sort((a, b) => a.y - b.y)) {
      const { rows, more } = pickRows(node);
      const h = HEAD_H + rows.length * ROW_H + (more > 0 ? ROW_H : 0) + 8;
      placed.push({
        name: node.table.name,
        family: node.family,
        columns: node.table.columns.length,
        rows,
        more,
        x: PAD + index * (CARD_W + GAP_X),
        y,
        h,
      });
      y += h + GAP_Y;
    }
    heights[index] = y - GAP_Y;
  });
  // Shorter columns sit centred against the tallest, so lines run flatter.
  const tallest = Math.max(...heights);
  for (const node of placed) {
    const index = Math.round((node.x - PAD) / (CARD_W + GAP_X));
    node.y += Math.round((tallest - heights[index]) / 2);
  }
  return placed;
}

export const DIAGRAM_NODES = place();
export const DIAGRAM_BY_NAME = new Map(DIAGRAM_NODES.map((node) => [node.name, node]));
export const DIAGRAM_W =
  Math.max(...DIAGRAM_NODES.map((node) => node.x)) + CARD_W + PAD;
export const DIAGRAM_H = Math.max(...DIAGRAM_NODES.map((node) => node.y + node.h)) + PAD;

// The middle of a column's row, or of the card's head if the row is cut.
export function rowY(node: DiagramNode, column: string): number {
  const index = node.rows.findIndex((row) => row.column.name === column);
  return index < 0 ? node.y + HEAD_H / 2 : node.y + HEAD_H + index * ROW_H + ROW_H / 2;
}

// A line from the column holding the key to the column it names: an S between
// columns of cards, a loop out to the left within one.
export function diagramPath(edge: MapEdge): string {
  const a = DIAGRAM_BY_NAME.get(edge.from)!;
  const b = DIAGRAM_BY_NAME.get(edge.to)!;
  const ay = rowY(a, edge.column);
  const by = rowY(b, edge.toColumn);
  if (a.x === b.x) {
    const bend = 20 + Math.min(34, Math.abs(ay - by) / 8);
    return `M ${a.x} ${ay} C ${a.x - bend} ${ay}, ${b.x - bend} ${by}, ${b.x} ${by}`;
  }
  const ax = a.x < b.x ? a.x + CARD_W : a.x;
  const bx = a.x < b.x ? b.x : b.x + CARD_W;
  const mid = (ax + bx) / 2;
  return `M ${ax} ${ay} C ${mid} ${ay}, ${mid} ${by}, ${bx} ${by}`;
}
