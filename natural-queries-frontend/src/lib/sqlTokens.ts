// A small SQL tokenizer for display only. It colours keywords, strings,
// numbers and comments; it does not validate anything (the API and DuckDB do).
export type TokenKind = 'keyword' | 'string' | 'number' | 'comment' | 'function' | 'plain';

export interface Token {
  kind: TokenKind;
  text: string;
}

const KEYWORDS = new Set(
  `select from where group by order having limit offset join left right inner outer full cross on
   as and or not in is null like ilike between case when then else end distinct union all with
   asc desc using exists interval cast over partition filter true false`
    .split(/\s+/)
    .filter(Boolean)
);

const PATTERN =
  /(--[^\n]*|\/\*[\s\S]*?\*\/)|('(?:[^']|'')*'?)|("(?:[^"]|"")*"?)|(\b\d+(?:\.\d+)?\b)|([A-Za-z_][A-Za-z0-9_]*)|(\s+|.)/g;

export function tokenize(sql: string): Token[] {
  const tokens: Token[] = [];
  for (const match of sql.matchAll(PATTERN)) {
    const [text, comment, str, ident, num, word] = match;
    if (comment) {
      tokens.push({ kind: 'comment', text });
    } else if (str) {
      tokens.push({ kind: 'string', text });
    } else if (ident) {
      tokens.push({ kind: 'plain', text });
    } else if (num) {
      tokens.push({ kind: 'number', text });
    } else if (word) {
      const rest = sql.slice((match.index ?? 0) + text.length);
      const kind = KEYWORDS.has(word.toLowerCase())
        ? 'keyword'
        : /^\s*\(/.test(rest)
          ? 'function'
          : 'plain';
      tokens.push({ kind, text });
    } else {
      tokens.push({ kind: 'plain', text });
    }
  }
  return tokens;
}
