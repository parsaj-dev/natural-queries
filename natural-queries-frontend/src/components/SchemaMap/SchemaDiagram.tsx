import { useMemo, useState } from 'react';
import {
  CARD_W,
  DIAGRAM_H,
  DIAGRAM_NODES,
  DIAGRAM_W,
  diagramPath,
  HEAD_H,
  ROW_H,
  type DiagramNode,
} from './diagram';
import { EDGES, NODE_BY_NAME, neighbours, shortCount } from './layout';
import map from './SchemaMap.module.css';
import classes from './SchemaDiagram.module.css';

interface SchemaDiagramProps {
  selected: string | null;
  onSelect: (name: string) => void;
  // Tables a search matched, each with the columns that matched by name.
  matches?: Map<string, string[]> | null;
}

const NAME_FITS = 20;
const clip = (name: string) =>
  name.length > NAME_FITS ? `${name.slice(0, NAME_FITS - 1)}…` : name;

// The tables as an entity diagram: each card lists its keys and first columns,
// and each line runs from the column that holds a key to the column it names.
export function SchemaDiagram({ selected, onSelect, matches = null }: SchemaDiagramProps) {
  const [hovered, setHovered] = useState<string | null>(null);
  const focus = hovered ?? selected;
  const near = useMemo(() => (focus ? neighbours(focus) : null), [focus]);

  const state = (name: string) => {
    if (!focus) {
      if (!matches) {
        return undefined;
      }
      return matches.has(name) ? 'near' : 'far';
    }
    if (name === focus) {
      return 'focus';
    }
    return near?.has(name) ? 'near' : 'far';
  };

  return (
    <svg
      className={classes.diagram}
      width={DIAGRAM_W}
      height={DIAGRAM_H}
      viewBox={`0 0 ${DIAGRAM_W} ${DIAGRAM_H}`}
      role="group"
      aria-label="Entity diagram: every table with its key columns, and the joins between them"
    >
      <defs>
        <marker
          id="nq-diagram-arrow"
          viewBox="0 0 8 8"
          refX="7"
          refY="4"
          markerWidth="5"
          markerHeight="5"
          orient="auto-start-reverse"
        >
          <path d="M 0 0 L 8 4 L 0 8 z" className={map.arrowHead} />
        </marker>
      </defs>

      {DIAGRAM_NODES.map((node) => (
        <Entity
          key={node.name}
          node={node}
          state={state(node.name)}
          selected={node.name === selected}
          found={matches?.get(node.name) ?? null}
          onSelect={onSelect}
          onHover={setHovered}
        />
      ))}

      {/* Lines sit above the cards: they end on rows inside them. */}
      <g aria-hidden="true" className={classes.edges}>
        {EDGES.map((edge) => {
          const lit = focus !== null && (edge.from === focus || edge.to === focus);
          const dim = focus !== null ? !lit : matches !== null;
          return (
            <path
              key={edge.id}
              d={diagramPath(edge)}
              className={map.edge}
              data-lit={lit || undefined}
              data-dim={dim || undefined}
              data-implied={edge.implied || undefined}
              markerEnd={lit ? 'url(#nq-diagram-arrow)' : undefined}
            />
          );
        })}
      </g>
    </svg>
  );
}

interface EntityProps {
  node: DiagramNode;
  state: 'focus' | 'near' | 'far' | undefined;
  selected: boolean;
  found: string[] | null;
  onSelect: (name: string) => void;
  onHover: (name: string | null) => void;
}

function Entity({ node, state, selected, found, onSelect, onHover }: EntityProps) {
  const rows = NODE_BY_NAME.get(node.name)!.table.rows ?? 0;

  return (
    <g
      className={map.card}
      transform={`translate(${node.x} ${node.y})`}
      data-family={node.family}
      data-state={state}
      data-selected={selected || undefined}
      role="button"
      tabIndex={0}
      aria-pressed={selected}
      aria-label={`${node.name}, ${rows.toLocaleString('en-CA')} rows, ${node.columns} columns`}
      onClick={() => onSelect(node.name)}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onSelect(node.name);
        }
      }}
      onPointerEnter={(event) => event.pointerType === 'mouse' && onHover(node.name)}
      onPointerLeave={() => onHover(null)}
      onFocus={() => onHover(node.name)}
      onBlur={() => onHover(null)}
    >
      <rect className={map.cardBox} width={CARD_W} height={node.h} rx={6} />
      <path
        className={classes.head}
        d={`M 0 ${HEAD_H} V 6 a 6 6 0 0 1 6 -6 H ${CARD_W - 6} a 6 6 0 0 1 6 6 V ${HEAD_H} z`}
      />
      <rect className={map.stratum} width={CARD_W} height={3} y={HEAD_H - 3} />
      <text className={classes.name} x={14} y={25}>
        {node.name}
      </text>
      <text className={classes.count} x={CARD_W - 14} y={25} textAnchor="end">
        {shortCount(rows)}
      </text>

      {node.rows.map(({ column, role }, index) => {
        const y = HEAD_H + index * ROW_H;
        return (
          <g key={column.name} data-found={found?.includes(column.name) || undefined}>
            {found?.includes(column.name) && (
              <rect className={classes.foundRow} x={1} y={y + 1} width={CARD_W - 2} height={ROW_H - 2} />
            )}
            {role && (
              <text className={classes.role} data-role={role} x={14} y={y + 14}>
                {role === 'key' ? 'PK' : 'FK'}
              </text>
            )}
            <text className={classes.column} data-role={role ?? undefined} x={40} y={y + 14}>
              {clip(column.name)}
              {column.name.length > NAME_FITS && <title>{column.name}</title>}
            </text>
            <text className={classes.type} x={CARD_W - 14} y={y + 14} textAnchor="end">
              {column.type.toLowerCase()}
            </text>
          </g>
        );
      })}
      {node.more > 0 && (
        <text className={classes.more} x={40} y={HEAD_H + node.rows.length * ROW_H + 14}>
          and {node.more} more
        </text>
      )}
    </g>
  );
}
