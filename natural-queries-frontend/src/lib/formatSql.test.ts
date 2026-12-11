import { describe, expect, it } from 'vitest';
import { formatSql } from './formatSql';

// Whatever the layout, the characters other than whitespace must not change.
const squash = (sql: string) => sql.replace(/\s+/g, '');

describe('formatSql', () => {
  it('puts each clause of a one-line query on its own line', () => {
    const sql =
      'SELECT c.Company_Name, count(*) AS wells FROM Well_Reports r JOIN Drilling_Companies c ON c.Company_ID = r.Company_ID WHERE r.Total_Depth > 100 AND c.Company_Name IS NOT NULL GROUP BY c.Company_Name ORDER BY wells DESC LIMIT 10';
    expect(formatSql(sql)).toBe(
      [
        'SELECT c.Company_Name, count(*) AS wells',
        'FROM Well_Reports r',
        'JOIN Drilling_Companies c ON c.Company_ID = r.Company_ID',
        'WHERE r.Total_Depth > 100',
        '  AND c.Company_Name IS NOT NULL',
        'GROUP BY c.Company_Name',
        'ORDER BY wells DESC',
        'LIMIT 10',
      ].join('\n')
    );
  });

  it('leaves SQL that already has line breaks alone', () => {
    const sql = 'SELECT 1\nFROM Wells';
    expect(formatSql(sql)).toBe(sql);
  });

  it('does not break inside function calls, BETWEEN or CASE', () => {
    const sql =
      "SELECT extract(year FROM d) AS y, count(*) FILTER (WHERE a AND b), CASE WHEN x > 1 AND y < 2 THEN 'a' ELSE 'b' END FROM t WHERE n BETWEEN 1 AND 5 AND m = 2";
    const lines = formatSql(sql).split('\n');
    expect(lines[lines.length - 3]).toBe('FROM t');
    expect(lines[lines.length - 2]).toBe('WHERE n BETWEEN 1 AND 5');
    expect(lines[lines.length - 1]).toBe('  AND m = 2');
    expect(formatSql(sql)).toContain('extract(year FROM d)');
    expect(formatSql(sql)).toContain('FILTER (WHERE a AND b)');
    expect(formatSql(sql)).toContain("CASE WHEN x > 1 AND y < 2 THEN 'a' ELSE 'b' END");
  });

  it('indents subqueries and common table expressions', () => {
    const sql =
      'WITH deep AS (SELECT Well_ID FROM Well_Reports WHERE Total_Depth > 500) SELECT count(*) FROM Wells WHERE Well_ID IN (SELECT Well_ID FROM deep)';
    expect(formatSql(sql)).toBe(
      [
        'WITH deep AS (',
        '  SELECT Well_ID',
        '  FROM Well_Reports',
        '  WHERE Total_Depth > 500',
        ')',
        'SELECT count(*)',
        'FROM Wells',
        'WHERE Well_ID IN (',
        '  SELECT Well_ID',
        '  FROM deep',
        ')',
      ].join('\n')
    );
  });

  it('keeps multi-word joins together and leaves left() the function alone', () => {
    const sql = "SELECT left(a.Name, 3) FROM a LEFT OUTER JOIN b ON a.id = b.id INNER JOIN c ON c.id = b.id";
    expect(formatSql(sql)).toBe(
      ['SELECT left(a.Name, 3)', 'FROM a', 'LEFT OUTER JOIN b ON a.id = b.id', 'INNER JOIN c ON c.id = b.id'].join('\n')
    );
  });

  it('gives a long SELECT list one column per line', () => {
    const sql =
      'SELECT w.Well_ID, w.Latitude, w.Longitude, round(avg(r.Total_Depth), 1) AS average_depth, count(r.Well_Report_ID) AS reports FROM Wells w';
    expect(formatSql(sql)).toBe(
      [
        'SELECT',
        '  w.Well_ID,',
        '  w.Latitude,',
        '  w.Longitude,',
        '  round(avg(r.Total_Depth), 1) AS average_depth,',
        '  count(r.Well_Report_ID) AS reports',
        'FROM Wells w',
      ].join('\n')
    );
  });

  it('changes nothing but whitespace', () => {
    const queries = [
      `SELECT "From", "To" FROM Lithologies WHERE Material = 'sand AND gravel' OR Material LIKE '%from%'`,
      'SELECT a FROM t UNION ALL SELECT b FROM u ORDER BY 1',
      'SELECT x::INTEGER, percentile_cont(0.5) WITHIN GROUP (ORDER BY y) FROM t GROUP BY ALL;',
      'SELECT a IS NOT DISTINCT FROM b FROM t',
    ];
    for (const sql of queries) {
      expect(squash(formatSql(sql))).toBe(squash(sql));
    }
    expect(formatSql(queries[0])).toContain("'sand AND gravel'");
  });
});
