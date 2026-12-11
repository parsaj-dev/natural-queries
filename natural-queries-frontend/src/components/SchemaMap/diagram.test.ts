import { describe, expect, it } from 'vitest';
import { TABLES } from '@/components/SchemaViewer/schema';
import {
  CARD_W,
  DIAGRAM_BY_NAME,
  DIAGRAM_H,
  DIAGRAM_NODES,
  DIAGRAM_W,
  HEAD_H,
  MAX_ROWS,
  rowY,
} from './diagram';
import { EDGES } from './layout';

describe('the entity diagram', () => {
  it('draws every table once', () => {
    expect(DIAGRAM_NODES.map((node) => node.name).sort()).toEqual(
      TABLES.map((table) => table.name).sort()
    );
  });

  it('keeps every card inside the canvas and clear of the others', () => {
    for (const node of DIAGRAM_NODES) {
      expect(node.x).toBeGreaterThanOrEqual(0);
      expect(node.y).toBeGreaterThanOrEqual(0);
      expect(node.x + CARD_W).toBeLessThanOrEqual(DIAGRAM_W);
      expect(node.y + node.h).toBeLessThanOrEqual(DIAGRAM_H);
      for (const other of DIAGRAM_NODES) {
        if (other !== node && other.x === node.x) {
          expect(node.y + node.h <= other.y || other.y + other.h <= node.y).toBe(true);
        }
      }
    }
  });

  it('shows the column at each end of every join, so no line stops at a card head', () => {
    for (const edge of EDGES) {
      const from = DIAGRAM_BY_NAME.get(edge.from)!;
      const to = DIAGRAM_BY_NAME.get(edge.to)!;
      expect(rowY(from, edge.column)).toBeGreaterThan(from.y + HEAD_H);
      expect(rowY(to, edge.toColumn)).toBeGreaterThan(to.y + HEAD_H);
    }
  });

  it('lists keys first and counts what it leaves out', () => {
    const wells = DIAGRAM_BY_NAME.get('Wells')!;
    expect(wells.rows[0].column.name).toBe('Well_ID');
    expect(wells.rows[0].role).toBe('key');
    expect(wells.rows.find((row) => row.column.name === 'Drilling_Company_ID')?.role).toBe('join');
    expect(wells.rows.length).toBe(MAX_ROWS);
    expect(wells.rows.length + wells.more).toBe(wells.columns);
  });
});
