// Turn the JS values DuckDB-WASM hands back (via Arrow) into display strings.
// Arrow gives BigInt for 64-bit ints, epoch numbers for timestamps, and typed
// arrays for the odd column, none of which React can render directly.

const isTimestamp = (type: string) => type.startsWith('Timestamp');
const isDate = (type: string) => type.startsWith('Date');

function formatTemporal(value: unknown): string {
  const ms = typeof value === 'bigint' ? Number(value) : (value as number);
  const date = value instanceof Date ? value : new Date(ms);
  if (Number.isNaN(date.getTime())) {
    return String(value);
  }
  // Date-only and midnight timestamps read better without a time component.
  const iso = date.toISOString();
  return iso.endsWith('T00:00:00.000Z') ? iso.slice(0, 10) : iso.replace('T', ' ').slice(0, 19);
}

// Averages and ratios come back with a long binary tail (213.91212121212124).
// On screen four decimals is plenty; very small values keep three significant
// digits so they do not round to zero.
function roundForDisplay(value: number): string {
  if (Number.isInteger(value)) {
    return String(value);
  }
  const magnitude = Math.abs(value);
  if (magnitude < 0.001) {
    return String(Number(value.toPrecision(3)));
  }
  return String(Number(value.toFixed(4)));
}

export interface FormatOptions {
  // Keep every digit of a float, for example in a CSV export.
  exact?: boolean;
  // Group the digits of an integer (175,498). For counts, not for ids or years.
  grouped?: boolean;
}

const grouping = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });

// An aggregate that adds things up: its integer result reads better with
// grouped digits (175,498). Unaliased, DuckDB names the column after the call.
const aggregateName = /^(count|count_star|sum)\(/i;
const aggregateCall = /\b(count|sum)\s*\(/gi;
const notAlias = new Set(
  (
    'from where group order having limit offset union except intersect join on and or ' +
    'not is in between like when then else end asc desc nulls window qualify'
  ).split(' ')
);

// Index just past the parenthesis that closes the one at `open`, skipping
// quoted text. Returns -1 when the SQL ends first.
function closeParen(sql: string, open: number): number {
  let depth = 0;
  for (let i = open; i < sql.length; i += 1) {
    const ch = sql[i];
    if (ch === "'" || ch === '"') {
      const close = sql.indexOf(ch, i + 1);
      if (close === -1) {
        return -1;
      }
      i = close;
    } else if (ch === '(') {
      depth += 1;
    } else if (ch === ')') {
      depth -= 1;
      if (depth === 0) {
        return i + 1;
      }
    }
  }
  return -1;
}

const word = /^\s*("([^"]+)"|[A-Za-z_][A-Za-z0-9_]*)/;

// The output names the SQL gives to count(...) and sum(...) calls, as in
// `count(*) AS wells` or `sum(n) total`, lower-cased. A FILTER or OVER clause
// after the call is allowed; arithmetic on the result is not (it is no longer
// a plain count).
export function aggregateAliases(sql: string): Set<string> {
  const aliases = new Set<string>();
  for (const match of sql.matchAll(aggregateCall)) {
    let at = closeParen(sql, match.index + match[0].length - 1);
    for (const clause of ['filter', 'over']) {
      if (at === -1) {
        break;
      }
      const next = word.exec(sql.slice(at));
      if (next?.[1].toLowerCase() !== clause) {
        continue;
      }
      at += next[0].length;
      const rest = sql.slice(at);
      const paren = rest.search(/\S/);
      if (rest[paren] === '(') {
        at = closeParen(sql, at + paren);
      } else {
        const windowName = word.exec(rest);
        at = windowName ? at + windowName[0].length : -1;
      }
    }
    if (at === -1) {
      continue;
    }
    let next = word.exec(sql.slice(at));
    if (next?.[1].toLowerCase() === 'as') {
      next = word.exec(sql.slice(at + next[0].length));
    } else if (next && next[2] === undefined && notAlias.has(next[1].toLowerCase())) {
      next = null;
    }
    if (next) {
      aliases.add((next[2] ?? next[1]).toLowerCase());
    }
  }
  return aliases;
}

// Does an integer result column hold a count or a total that reads better with
// grouped digits? Only when the SQL that made it shows it comes from count()
// or sum(): a computed integer with any other origin (a year, an id, an
// elevation band) is shown as is.
export function isCountColumn(name: string, type: string, sql: string): boolean {
  if (!/^(Int|Uint)/.test(type)) {
    return false;
  }
  return aggregateName.test(name) || aggregateAliases(sql).has(name.toLowerCase());
}

export function formatCell(value: unknown, type: string, options: FormatOptions = {}): string {
  if (value === null || value === undefined) {
    return 'NULL';
  }
  if (isTimestamp(type) || isDate(type)) {
    return formatTemporal(value);
  }
  if (typeof value === 'bigint') {
    return options.grouped ? grouping.format(value) : value.toString();
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      return 'NULL';
    }
    if (options.grouped && Number.isInteger(value)) {
      return grouping.format(value);
    }
    return options.exact ? String(value) : roundForDisplay(value);
  }
  if (typeof value === 'boolean') {
    return value ? 'true' : 'false';
  }
  if (typeof value === 'object') {
    return JSON.stringify(value, (_key, val) => (typeof val === 'bigint' ? val.toString() : val));
  }
  return String(value);
}

// Numbers are right-aligned so their digits line up.
export const isNumericType = (type: string) => /^(Int|Uint|Float|Decimal)/.test(type);
