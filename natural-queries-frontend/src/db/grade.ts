// Result-based grading for the Learn page. Instead of comparing SQL text, we run the
// student's query and the reference solution in DuckDB-WASM and compare their
// result sets. The comparison happens inside the engine (set difference both
// ways) so we never pull large results into JS just to grade them.
import { runQuery } from './duckdb';

export interface GradeResult {
  correct: boolean;
  feedback: string;
}

const stripTrailing = (sql: string) => sql.trim().replace(/;\s*$/, '');

const errorMessage = (error: unknown) => (error instanceof Error ? error.message : 'Unknown error');

// Column names via a zero-row wrap, cheap and avoids fetching data. The wrapped
// SQL goes on its own line so a trailing line comment (-- ...) cannot swallow the
// closing paren that follows it.
async function columnNames(sql: string): Promise<string[]> {
  const result = await runQuery(`SELECT * FROM (\n${sql}\n) AS _q LIMIT 0`);
  return result.columns.map((column) => column.name);
}

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`;
const quote = (name: string) => `"${name.replace(/"/g, '""')}"`;

// How to read the student's result so it lines up with the reference. When
// every reference column appears by name, those columns are compared and any
// extras are ignored, in whatever order they come. Otherwise the two results
// are compared position by position, which needs the same number of columns.
// Returns null when neither works.
export function alignColumns(student: string[], solution: string[]): string | null {
  const byName = new Map<string, string[]>();
  for (const name of student) {
    const key = name.toLowerCase();
    byName.set(key, [...(byName.get(key) ?? []), name]);
  }
  const matched = solution.map((name) => byName.get(name.toLowerCase()));
  const distinct = new Set(solution.map((name) => name.toLowerCase())).size === solution.length;
  if (distinct && matched.every((names) => names?.length === 1)) {
    return matched.map((names) => quote(names![0])).join(', ');
  }
  return student.length === solution.length ? '*' : null;
}

export async function gradeQuery(studentSQL: string, solutionSQL: string): Promise<GradeResult> {
  const student = stripTrailing(studentSQL);
  const solution = stripTrailing(solutionSQL);

  // Does the student's query run at all?
  let studentColumns: string[];
  try {
    studentColumns = await columnNames(student);
  } catch (error) {
    return { correct: false, feedback: `Your query did not run: ${errorMessage(error)}` };
  }

  // The reference query is validated server-side, but guard anyway.
  let solutionColumns: string[];
  try {
    solutionColumns = await columnNames(solution);
  } catch {
    return { correct: false, feedback: 'The reference query could not be run, so this answer was not checked.' };
  }

  const projection = alignColumns(studentColumns, solutionColumns);
  if (projection === null) {
    return {
      correct: false,
      feedback: `Your query returns ${plural(studentColumns.length, 'column')} and the reference query returns ${solutionColumns.length} (${solutionColumns.join(', ')}). Extra columns are fine when these are among them by name.`,
    };
  }

  // EXCEPT ALL compares rows as a multiset and ignores ordering, so a different
  // ORDER BY still grades as correct as long as the rows match. Each embedded
  // query sits on its own line so a trailing line comment cannot break the CTE.
  const compare = `
    WITH _student AS (
${student}
    ), _solution AS (
${solution}
    ), _answer AS (
      SELECT ${projection} FROM _student
    )
    SELECT
      (SELECT count(*) FROM (SELECT * FROM _answer EXCEPT ALL SELECT * FROM _solution)) AS only_student,
      (SELECT count(*) FROM (SELECT * FROM _solution EXCEPT ALL SELECT * FROM _answer)) AS only_solution,
      (SELECT count(*) FROM _student) AS n_student,
      (SELECT count(*) FROM _solution) AS n_solution`;

  try {
    const { rows } = await runQuery(compare);
    const row = rows[0] ?? {};
    const onlyStudent = Number(row.only_student);
    const onlySolution = Number(row.only_solution);
    const nStudent = Number(row.n_student);
    const nSolution = Number(row.n_solution);

    if (onlyStudent === 0 && onlySolution === 0) {
      return { correct: true, feedback: 'Your query returns the same rows as the reference query.' };
    }
    if (nStudent === 0) {
      return { correct: false, feedback: 'Your query ran and returned no rows. Check the filters and joins.' };
    }
    if (nStudent === nSolution) {
      return {
        correct: false,
        feedback: `Right number of rows (${nStudent}), but some values differ. Compare your columns and filters with the task.`,
      };
    }
    return {
      correct: false,
      feedback: `The reference query returns ${plural(nSolution, 'row')} and yours returns ${nStudent}.`,
    };
  } catch {
    // Columns line up in count but not in type, so EXCEPT could not compare them.
    return {
      correct: false,
      feedback: 'Your columns could not be compared with the reference query. Check the type of each column you select.',
    };
  }
}
