// Where each table sits on the map, which family it belongs to, and the lines
// between them. Positions are hand-placed in four columns that read left to
// right: who drilled and owns the well, the well and its report, what the
// report recorded, and the readings under a test or sample.
import { TABLES, type SchemaTable } from '@/components/SchemaViewer/schema';

export type Family = 'people' | 'core' | 'construction' | 'samples';

export const FAMILIES: Record<Family, { label: string; blurb: string }> = {
  core: {
    label: 'Wells and reports',
    blurb: 'One row per well, and the report filed when it was drilled.',
  },
  people: {
    label: 'Drillers and owners',
    blurb: 'Who drilled the well, for which company, and who owns it.',
  },
  construction: {
    label: 'What the driller logged',
    blurb: 'Rock layers, hole sizes and the parts built into the well.',
  },
  samples: {
    label: 'Tests and water chemistry',
    blurb: 'Pump tests, lab samples, and the readings under each.',
  },
};

export const FAMILY_ORDER: Family[] = ['core', 'people', 'construction', 'samples'];

export const NODE_W = 222;
export const NODE_H = 66;
export const MAP_W = 1066;
export const MAP_H = 762;

const COL = [40, 304, 568, 832];
const rowY = (index: number) => 16 + index * 94;

interface Placement {
  x: number;
  y: number;
  family: Family;
}

const PLACES: Record<string, Placement> = {
  Drilling_Companies: { x: COL[0], y: rowY(0), family: 'people' },
  Driller_Drilling_Company: { x: COL[0], y: rowY(1.6), family: 'people' },
  Drillers: { x: COL[0], y: rowY(3.2), family: 'people' },
  Well_Owners: { x: COL[0], y: rowY(5.4), family: 'people' },

  Wells: { x: COL[1], y: rowY(0.9), family: 'core' },
  Well_Reports: { x: COL[1], y: rowY(3.9), family: 'core' },

  Chemical_Analysis: { x: COL[2], y: rowY(0), family: 'samples' },
  Pump_Tests: { x: COL[2], y: rowY(1), family: 'samples' },
  Lithologies: { x: COL[2], y: rowY(2), family: 'construction' },
  Boreholes: { x: COL[2], y: rowY(3), family: 'construction' },
  Geophysical_Logs: { x: COL[2], y: rowY(4), family: 'construction' },
  Perforations: { x: COL[2], y: rowY(5), family: 'construction' },
  Screens: { x: COL[2], y: rowY(6), family: 'construction' },
  Other_Seals: { x: COL[2], y: rowY(7), family: 'construction' },

  Analysis_Items: { x: COL[3], y: rowY(0), family: 'samples' },
  Pump_Test_Items: { x: COL[3], y: rowY(1), family: 'samples' },
  Elements: { x: COL[3], y: rowY(2.4), family: 'samples' },
};

export interface MapNode {
  table: SchemaTable;
  x: number;
  y: number;
  family: Family;
}

export interface MapEdge {
  id: string;
  from: string; // the table holding the column
  column: string;
  to: string; // the table it points at
  toColumn: string;
  // Declared in the schema as a key, or only matched by value.
  implied: boolean;
}

export const NODES: MapNode[] = TABLES.map((table) => {
  const place = PLACES[table.name] ?? { x: COL[3], y: rowY(5), family: 'construction' as Family };
  return { table, ...place };
});

export const NODE_BY_NAME = new Map(NODES.map((node) => [node.table.name, node]));

// Two links the source does not declare as keys but that hold by value: an
// analysis reading names its element by symbol, and the driller link table
// carries the driller's id.
const IMPLIED: Omit<MapEdge, 'id' | 'implied'>[] = [
  { from: 'Analysis_Items', column: 'Element_Symbol', to: 'Elements', toColumn: 'Element_Symbol' },
  {
    from: 'Driller_Drilling_Company',
    column: 'Driller_ID',
    to: 'Drillers',
    toColumn: 'Driller_ID',
  },
];

export const EDGES: MapEdge[] = [
  ...TABLES.flatMap((table) =>
    table.columns
      .filter((column) => column.joins && column.joins.table !== table.name)
      .map((column) => ({
        id: `${table.name}.${column.name}`,
        from: table.name,
        column: column.name,
        to: column.joins!.table,
        toColumn: column.joins!.column,
        implied: false,
      }))
  ),
  ...IMPLIED.filter((edge) => NODE_BY_NAME.has(edge.from) && NODE_BY_NAME.has(edge.to)).map(
    (edge) => ({
      ...edge,
      id: `${edge.from}.${edge.column}`,
      implied: true,
    })
  ),
];

// Tables one join away from `name`, in either direction.
export function neighbours(name: string): Set<string> {
  const near = new Set<string>();
  for (const edge of EDGES) {
    if (edge.from === name) {
      near.add(edge.to);
    }
    if (edge.to === name) {
      near.add(edge.from);
    }
  }
  return near;
}

export const edgesOf = (name: string) =>
  EDGES.filter((edge) => edge.from === name || edge.to === name);

type Side = 'left' | 'right';

interface Port {
  x: number;
  y: number;
}

// Which side of each card a line leaves from. Cards in the same column both
// use the left side, and the line loops out around their neighbours.
function sides(edge: MapEdge): [Side, Side] {
  const a = NODE_BY_NAME.get(edge.from)!;
  const b = NODE_BY_NAME.get(edge.to)!;
  if (a.x === b.x) {
    return ['left', 'left'];
  }
  return a.x < b.x ? ['right', 'left'] : ['left', 'right'];
}

// Lines that meet one side of a card are spread along it, ordered by where
// the other end is, so a busy table like Well_Reports does not gather every
// line into one point.
const PORTS: Map<string, [Port, Port]> = (() => {
  const bySide = new Map<string, { edge: MapEdge; end: 0 | 1; otherY: number }[]>();
  for (const edge of EDGES) {
    const [sa, sb] = sides(edge);
    const ends: [string, Side, 0 | 1, string][] = [
      [edge.from, sa, 0, edge.to],
      [edge.to, sb, 1, edge.from],
    ];
    for (const [name, side, end, other] of ends) {
      const key = `${name}:${side}`;
      const list = bySide.get(key) ?? [];
      list.push({ edge, end, otherY: NODE_BY_NAME.get(other)!.y });
      bySide.set(key, list);
    }
  }
  const ports = new Map<string, [Port, Port]>();
  for (const [key, list] of bySide) {
    const [name, side] = key.split(':') as [string, Side];
    const node = NODE_BY_NAME.get(name)!;
    list.sort((p, q) => p.otherY - q.otherY);
    list.forEach((item, index) => {
      const pair = ports.get(item.edge.id) ?? [
        { x: 0, y: 0 },
        { x: 0, y: 0 },
      ];
      const spread = Math.min(NODE_H - 20, (list.length - 1) * 9);
      const y =
        node.y +
        NODE_H / 2 -
        spread / 2 +
        (list.length > 1 ? (spread * index) / (list.length - 1) : 0);
      pair[item.end] = { x: side === 'left' ? node.x : node.x + NODE_W, y };
      ports.set(item.edge.id, pair);
    });
  }
  return ports;
})();

// The path of a line between two cards: a smooth S between columns, or a loop
// out to the left within one.
export function edgePath(edge: MapEdge): string {
  const [a, b] = PORTS.get(edge.id)!;
  if (a.x === b.x) {
    const bend = 30;
    return `M ${a.x} ${a.y} C ${a.x - bend} ${a.y}, ${b.x - bend} ${b.y}, ${b.x} ${b.y}`;
  }
  const mid = (a.x + b.x) / 2;
  return `M ${a.x} ${a.y} C ${mid} ${a.y}, ${mid} ${b.y}, ${b.x} ${b.y}`;
}

// Row counts span 65 to 2.6 million, so the bar on each card is on a log scale.
const MAX_ROWS = Math.max(...TABLES.map((table) => table.rows ?? 0));
export const rowShare = (rows: number | null) =>
  rows && rows > 0 ? Math.max(0.04, Math.log10(rows) / Math.log10(MAX_ROWS)) : 0;

export function shortCount(value: number): string {
  if (value >= 1_000_000) {
    return `${(value / 1_000_000).toFixed(1).replace(/\.0$/, '')}M`;
  }
  if (value >= 10_000) {
    return `${Math.round(value / 1000)}k`;
  }
  if (value >= 1000) {
    return `${(value / 1000).toFixed(1).replace(/\.0$/, '')}k`;
  }
  return String(value);
}
