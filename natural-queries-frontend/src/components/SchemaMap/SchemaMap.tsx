import { useMemo, useState } from 'react';
import {
  edgePath,
  EDGES,
  MAP_H,
  MAP_W,
  neighbours,
  NODE_H,
  NODE_W,
  NODES,
  rowShare,
  shortCount,
  type MapNode,
} from './layout';
import classes from './SchemaMap.module.css';

interface SchemaMapProps {
  selected: string | null;
  onSelect: (name: string) => void;
  // Tables a search matched; the rest fade until one is pointed at.
  matches?: Set<string> | null;
}

// The tables as cards and the joins as lines. Pointing at a table (or tabbing
// to it) lights up the tables one join away; choosing it keeps them lit.
export function SchemaMap({ selected, onSelect, matches = null }: SchemaMapProps) {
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
      className={classes.map}
      viewBox={`0 0 ${MAP_W} ${MAP_H}`}
      role="group"
      aria-label="Map of the tables and the joins between them"
      data-focused={focus ? 'true' : undefined}
    >
      <defs>
        <marker
          id="nq-arrow"
          viewBox="0 0 8 8"
          refX="7"
          refY="4"
          markerWidth="5"
          markerHeight="5"
          orient="auto-start-reverse"
        >
          <path d="M 0 0 L 8 4 L 0 8 z" className={classes.arrowHead} />
        </marker>
      </defs>

      <g aria-hidden="true">
        {EDGES.map((edge) => {
          const lit = focus !== null && (edge.from === focus || edge.to === focus);
          const dim = focus !== null ? !lit : matches !== null;
          return (
            <path
              key={edge.id}
              d={edgePath(edge)}
              className={classes.edge}
              data-lit={lit || undefined}
              data-dim={dim || undefined}
              data-implied={edge.implied || undefined}
              markerEnd={lit ? 'url(#nq-arrow)' : undefined}
            />
          );
        })}
      </g>

      {NODES.map((node) => (
        <TableCard
          key={node.table.name}
          node={node}
          state={state(node.table.name)}
          selected={node.table.name === selected}
          onSelect={onSelect}
          onHover={setHovered}
        />
      ))}
    </svg>
  );
}

interface CardProps {
  node: MapNode;
  state: 'focus' | 'near' | 'far' | undefined;
  selected: boolean;
  onSelect: (name: string) => void;
  onHover: (name: string | null) => void;
}

function TableCard({ node, state, selected, onSelect, onHover }: CardProps) {
  const { table, x, y, family } = node;
  const rows = table.rows ?? 0;
  const barWidth = (NODE_W - 28) * rowShare(table.rows);

  return (
    <g
      className={classes.card}
      transform={`translate(${x} ${y})`}
      data-family={family}
      data-state={state}
      data-selected={selected || undefined}
      role="button"
      tabIndex={0}
      aria-pressed={selected}
      aria-label={`${table.name}, ${rows.toLocaleString('en-CA')} rows, ${table.columns.length} columns`}
      onClick={() => onSelect(table.name)}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onSelect(table.name);
        }
      }}
      onPointerEnter={() => onHover(table.name)}
      onPointerLeave={() => onHover(null)}
      onFocus={() => onHover(table.name)}
      onBlur={() => onHover(null)}
    >
      <rect className={classes.cardBox} width={NODE_W} height={NODE_H} rx={6} />
      <rect className={classes.stratum} width={4} height={NODE_H - 12} x={0} y={6} rx={2} />
      <text
        className={classes.cardName}
        x={14}
        y={25}
        style={table.name.length > 20 ? { fontSize: 12.5 } : undefined}
      >
        {table.name}
      </text>
      <text className={classes.cardFacts} x={14} y={44}>
        {shortCount(rows)} rows · {table.columns.length} cols
      </text>
      <rect className={classes.barTrack} x={14} y={53} width={NODE_W - 28} height={3} rx={1.5} />
      <rect className={classes.bar} x={14} y={53} width={barWidth} height={3} rx={1.5} />
    </g>
  );
}
