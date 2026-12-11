// Result-based grading for the Learn page. Instead of comparing SQL text, we run the
// student's query and the reference solution in DuckDB-WASM and compare their
// result sets. The comparison happens inside the engine (set difference both
// ways) so we never pull large results into JS just to grade them.
import { runQuery, type ResultColumn } from './duckdb';

export interface GradeResult {
  correct: boolean;
  feedback: string;
}

const stripTrailing = (sql: string) => sql.trim().replace(/;\s*$/, '');

const errorMessage = (error: unknown) => (error instanceof Error ? error.message : 'Unknown error');

// Column names and types via a zero-row wrap, cheap and avoids fetching data.
// The wrapped SQL goes on its own line so a trailing line comment (-- ...)
// cannot swallow the closing paren that follows it.
async function columnsOf(sql: string): Promise<ResultColumn[]> {
  const result = await runQuery(`SELECT * FROM (\n${sql}\n) AS _q LIMIT 0`);
  return result.columns;
}

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`;
const quote = (name: string) => `"${name.replace(/"/g, '""')}"`;

// Two correct queries can average in a different order and disagree in the last
// digits, so float columns are compared at two decimals: the same 0.005 the
// accuracy eval allows (natural-queries-backend/evals/compare.py).
const DECIMALS = 2;
const isFloat = (type: string) => /^(Float|Decimal)/.test(type);

// The student's columns in reference order. When every reference column
// appears by name, those columns are taken and any extras are ignored, in
// whatever order they come. Otherwise the two results line up position by
// position, which needs the same number of columns. Null when neither works.
function matchColumns(student: string[], solution: string[]): string[] | 'position' | null {
  const byName = new Map<string, string[]>();
  for (const name of student) {
    const key = name.toLowerCase();
    byName.set(key, [...(byName.get(key) ?? []), name]);
  }
  const matched = solution.map((name) => byName.get(name.toLowerCase()));
  const distinct = new Set(solution.map((name) => name.toLowerCase())).size === solution.length;
  if (distinct && matched.every((names) => names?.length === 1)) {
    return matched.map((names) => names![0]);
  }
  return student.length === solution.length ? 'position' : null;
}

// The select list for the student's side: named columns, or * by position.
export function alignColumns(student: string[], solution: string[]): string | null {
  const match = matchColumns(student, solution);
  return match === null ? null : match === 'position' ? '*' : match.map(quote).join(', ');
}

// A select list that rounds the reference's float columns. Null when a name
// repeats, since a repeated name cannot be picked out; those compare exactly.
function roundedList(names: string[], types: string[]): string | null {
  if (new Set(names.map((name) => name.toLowerCase())).size !== names.length) {
    return null;
  }
  return names
    .map((name, i) => (isFloat(types[i]) ? `round(${quote(name)}, ${DECIMALS}) AS ${quote(name)}` : quote(name)))
    .join(', ');
}

export async function gradeQuery(studentSQL: string, solutionSQL: string): Promise<GradeResult> {
  const student = stripTrailing(studentSQL);
  const solution = stripTrailing(solutionSQL);

  // Does the student's query run at all?
  let studentColumns: ResultColumn[];
  try {
    studentColumns = await columnsOf(student);
  } catch (error) {
    return { correct: false, feedback: `Your query did not run: ${errorMessage(error)}` };
  }

  // The reference query is validated server-side, but guard anyway.
  let solutionColumns: ResultColumn[];
  try {
    solutionColumns = await columnsOf(solution);
  } catch {
    return { correct: false, feedback: 'The reference query could not be run, so this answer was not checked.' };
  }

  const studentNames = studentColumns.map((column) => column.name);
  const solutionNames = solutionColumns.map((column) => column.name);
  const match = matchColumns(studentNames, solutionNames);
  if (match === null) {
    return {
      correct: false,
      feedback: `Your query returns ${plural(studentNames.length, 'column')} and the reference query returns ${solutionNames.length} (${solutionNames.join(', ')}). Extra columns are fine when these are among them by name.`,
    };
  }

  // Rows are compared as written unless the reference has float columns.
  let answerList = match === 'position' ? '*' : match.map(quote).join(', ');
  let solutionList = '*';
  const types = solutionColumns.map((column) => column.type);
  if (types.some(isFloat)) {
    const answerRounded = roundedList(match === 'position' ? studentNames : match, types);
    const solutionRounded = roundedList(solutionNames, types);
    if (answerRounded && solutionRounded) {
      answerList = answerRounded;
      solutionList = solutionRounded;
    }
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
      SELECT ${answerList} FROM _student
    ), _reference AS (
      SELECT ${solutionList} FROM _solution
    )
    SELECT
      (SELECT count(*) FROM (SELECT * FROM _answer EXCEPT ALL SELECT * FROM _reference)) AS only_student,
      (SELECT count(*) FROM (SELECT * FROM _reference EXCEPT ALL SELECT * FROM _answer)) AS only_solution,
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
