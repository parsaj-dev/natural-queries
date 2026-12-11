// Lays a one-line query out over several lines for reading. Models often send
// the whole statement on one line. Only whitespace changes: a line break goes in
// where a space was (or beside a bracket), so the query means exactly the same.
// SQL that already has line breaks is left alone.
import { tokenize, type Token } from './sqlTokens';

const CLAUSES = new Set(['select', 'from', 'where', 'having', 'limit', 'offset', 'union']);
const JOIN_WORDS = new Set(['left', 'right', 'inner', 'full', 'cross']);
const MAX_SELECT_LINE = 88;

const isSpace = (token: Token) => /^\s+$/.test(token.text);
const word = (token: Token | undefined) => (token?.kind === 'keyword' ? token.text.toLowerCase() : '');

export function formatSql(sql: string): string {
  const source = sql.trim();
  if (!source || source.includes('\n')) {
    return source;
  }

  const tokens = tokenize(source);
  const significant = tokens.filter((token) => !isSpace(token));
  // For each open bracket, whether it holds a subquery.
  const brackets: boolean[] = [];
  let depth = 0;
  let caseDepth = 0;
  let inJoin = false;
  let afterBetween = false;
  let out = '';
  let space = false;
  let index = -1;

  const breakLine = (extra = '') => {
    out = `${out.trimEnd()}\n${'  '.repeat(depth)}${extra}`;
    space = false;
  };

  for (const token of tokens) {
    if (isSpace(token)) {
      space = true;
      continue;
    }
    index += 1;
    const previous = significant[index - 1];
    const next = significant[index + 1];
    const keyword = word(token);
    // Clauses only start a line in a query, not inside a function call such
    // as extract(year FROM d) or count(*) FILTER (WHERE ...).
    const inQuery = brackets.length === 0 || brackets[brackets.length - 1];

    if (token.kind === 'plain' && token.text === ')') {
      if (brackets.pop()) {
        depth = Math.max(depth - 1, 0);
        breakLine();
      }
    } else if (inQuery && out) {
      const startsJoin = JOIN_WORDS.has(keyword) && next?.text !== '(';
      const byClause = (keyword === 'group' || keyword === 'order') && word(next) === 'by';
      const fromClause = keyword === 'from' && word(previous) === 'distinct';
      if (keyword === 'join' || startsJoin) {
        if (!inJoin) {
          breakLine();
        }
        inJoin = keyword !== 'join';
      } else if ((CLAUSES.has(keyword) && !fromClause) || byClause) {
        breakLine();
      } else if ((keyword === 'and' || keyword === 'or') && caseDepth === 0) {
        if (keyword === 'and' && afterBetween) {
          afterBetween = false;
        } else {
          breakLine('  ');
        }
      }
    }

    if (keyword === 'between') {
      afterBetween = true;
    } else if (keyword === 'case') {
      caseDepth += 1;
    } else if (keyword === 'end') {
      caseDepth = Math.max(caseDepth - 1, 0);
    }

    if (space && out && !/\n *$/.test(out)) {
      out += ' ';
    }
    out += token.text;
    space = false;

    if (token.kind === 'plain' && token.text === '(') {
      const subquery = word(next) === 'select' || word(next) === 'with';
      brackets.push(subquery);
      if (subquery) {
        depth += 1;
        if (word(next) === 'with') {
          breakLine();
        }
      }
    }
  }

  return out.split('\n').map(splitLongSelect).join('\n');
}

// A long SELECT list reads better with one column per line.
function splitLongSelect(line: string): string {
  const match = /^(\s*)(select(?:\s+distinct)?)\s+(.*)$/i.exec(line);
  if (!match || line.length <= MAX_SELECT_LINE) {
    return line;
  }
  const [, indent, head, list] = match;
  const items: string[] = [];
  let nesting = 0;
  let current = '';
  for (const token of tokenize(list)) {
    if (token.kind === 'plain' && token.text === '(') {
      nesting += 1;
    } else if (token.kind === 'plain' && token.text === ')') {
      nesting -= 1;
    }
    if (token.kind === 'plain' && token.text === ',' && nesting === 0) {
      items.push(current.trim());
      current = '';
    } else {
      current += token.text;
    }
  }
  items.push(current.trim());
  if (items.length < 2) {
    return line;
  }
  return `${indent}${head}\n${items.map((item) => `${indent}  ${item}`).join(',\n')}`;
}
