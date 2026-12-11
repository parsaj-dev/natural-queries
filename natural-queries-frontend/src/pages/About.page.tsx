import type { CSSProperties } from 'react';
import { Link } from 'react-router-dom';
import evalRun from '@/data/eval.json';
import { DATA_DATE } from '@/data/freshness';
import classes from './About.module.css';

// Typed here because the list is empty in a perfect run, and an empty JSON
// array has no element type to infer.
const MISSES: { question: string; status: string }[] = evalRun.misses;

// The path of one question, split by where each step runs.
const path = [
  { where: 'browser', title: 'You type a question', text: 'Plain English, up to 1,000 characters.' },
  { where: 'api', title: 'The API reads the schema', text: 'Table and column descriptions go into the prompt. The data never does.' },
  { where: 'api', title: 'A model writes one query', text: 'Groq, Gemini or Claude, with a fallback chain if a provider is down.' },
  { where: 'api', title: 'Three checks', text: 'It parses as DuckDB SQL. It is a single read-only SELECT. It binds against the real schema. A failure goes back to the model with the exact error, up to three drafts.' },
  { where: 'browser', title: 'Your browser runs it', text: 'DuckDB compiled to WebAssembly reads the Parquet files over HTTP and fetches only the columns the query touches.' },
  { where: 'browser', title: 'Rows, next to the SQL', text: 'So the answer can be checked instead of trusted.' },
] as const;

const facts = [
  { value: '9.9 million', label: 'rows of well records' },
  { value: '17', label: 'tables, 13 foreign keys kept intact' },
  { value: '2 GB to 84 MB', label: 'Access database to Parquet' },
  { value: '0', label: 'database servers' },
];

const EVAL_SOURCE = 'https://github.com/parsaj-dev/natural-queries/tree/main/natural-queries-backend/evals';

const CATEGORY_LABELS: Record<string, string> = {
  basic: 'One table, one filter or count',
  aggregate: 'Grouping and ratios',
  join: 'Two or more tables',
  date: 'Dates and decades',
  domain: 'Water chemistry and awkward column names',
  advanced: 'Medians, subqueries, per-group shares',
};

const MISS_LABELS: Record<string, string> = {
  wrong_result: 'ran, wrong answer',
  runtime_error: 'failed on the real data',
  no_valid_sql: 'no valid query after three drafts',
  api_error: 'no answer from the API',
};

export function AboutPage() {
  const categories = Object.entries(evalRun.by_category);
  const answeredBy = Object.entries(evalRun.by_model);

  return (
    <article className={classes.page}>
      <p className={classes.eyebrow}>How it works</p>
      <h1 className={classes.headline}>From a 2 GB Access file to answers you can check</h1>
      <p className={classes.lede}>
        Alberta publishes its water well records as a 2 GB Microsoft Access file. Natural Queries
        makes that file answerable: you ask in English, a model writes SQL, the SQL is checked, and
        your own browser runs it.
      </p>

      <dl className={classes.facts}>
        {facts.map((fact) => (
          <div key={fact.label}>
            <dt>{fact.value}</dt>
            <dd>{fact.label}</dd>
          </div>
        ))}
      </dl>

      <section className={classes.section}>
        <h2>The path of a question</h2>
        <div className={classes.body}>
          <div className={classes.lanes}>
            <div className={classes.laneHead} data-where="browser">In your browser</div>
            <div className={classes.laneHead} data-where="api">The API</div>
            {path.map((step, index) => (
              <div key={step.title} className={classes.step} data-where={step.where} style={{ gridRow: index + 2 }}>
                <strong>
                  <span className={classes.stepNumber} aria-hidden="true">
                    {index + 1}
                  </span>
                  {step.title}
                </strong>
                <span>{step.text}</span>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className={classes.section}>
        <h2>Why the database is in your browser</h2>
        <div className={classes.body}>
          <p>
            The usual design puts a database behind the API. This one does not have a database server
            at all. The records are public and read-only, so they are served as static Parquet files
            and queried by DuckDB running in the page. The API only ever sees your question and the
            schema, so it has no data to leak and nothing to damage, and the whole thing runs on free
            hosting.
          </p>
          <p>
            The cost of that choice is size: the data has to be small enough to serve as files. The
            build converts the Access database into 17 compressed Parquet files, 84 MB in total, and
            the browser downloads only the parts a query needs.
          </p>
        </div>
      </section>

      <section className={classes.section}>
        <h2>What the checks prove, and what they do not</h2>
        <div className={classes.body}>
          <p>
            The three checks prove that a query is valid DuckDB SQL, that it cannot change anything, and
            that every table and column it names exists. They do not prove that it answers the question
            you meant. That is why the SQL and a plain explanation are always shown beside the rows, and
            why you can edit the query and run it again.
          </p>
        </div>
      </section>

      <section className={classes.section}>
        <h2>How often it is right</h2>
        <div className={classes.body}>
          <p>
            Measured, not estimated. A fixed set of {evalRun.total} questions each has a hand-written
            reference query. The live API writes SQL for every question, both queries run on the full
            data, and a question counts only if the two results hold the same rows.
          </p>
          <p className={classes.score}>
            <strong>
              {evalRun.correct} of {evalRun.total}
            </strong>
            <span>
              correct on {evalRun.run_at}, through the same endpoint this page uses.{' '}
              {evalRun.needed_repair === 0
                ? 'No query needed a second draft.'
                : `${evalRun.needed_repair} needed a second draft to pass the checks.`}
            </span>
          </p>
          <table className={classes.scores}>
            <thead>
              <tr>
                <th scope="col">Kind of question</th>
                <th scope="col">Correct</th>
              </tr>
            </thead>
            <tbody>
              {categories.map(([category, tally]) => (
                <tr key={category}>
                  <td>{CATEGORY_LABELS[category] ?? category}</td>
                  <td>
                    <span
                      className={classes.tally}
                      style={{ '--nq-share': `${((tally.correct / tally.total) * 100).toFixed(1)}%` } as CSSProperties}
                    >
                      {tally.correct} of {tally.total}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>
            The first run scored {evalRun.baseline.correct} of {evalRun.baseline.total}. The misses
            shared four habits: decimal division where whole decades were wanted, exact matching on
            text the data stores in upper case, filters on empty values that quietly changed a count,
            and a ranked list where one row was asked for. Each became a rule in the prompt. To check
            the rules were not just memorising the test, {evalRun.holdout.total} of the questions were
            written before any change and never used for tuning. The API gets{' '}
            {evalRun.holdout.correct} of those right.
          </p>
          {MISSES.length > 0 && (
            <>
              <p>What it still gets wrong:</p>
              <ul>
                {MISSES.map((miss) => (
                  <li key={miss.question}>
                    {miss.question} ({MISS_LABELS[miss.status] ?? miss.status})
                  </li>
                ))}
              </ul>
            </>
          )}
          <p>
            Two cautions. The questions are written to have one right answer, so they are cleaner than
            what people really type, and a vague question can still get a confident wrong query. And
            the free model quotas are small, so this run was answered by{' '}
            {answeredBy.map(([model, tally], index) => (
              <span key={model}>
                {index > 0 && (index === answeredBy.length - 1 ? ' and ' : ', ')}
                {model} ({tally.total})
              </span>
            ))}
            . <a href={EVAL_SOURCE}>The questions, the runner and every saved run are in the repository.</a>
          </p>
        </div>
      </section>

      <section className={classes.section}>
        <h2>Limits</h2>
        <div className={classes.body}>
          <ul>
            <li>The API runs on a free tier that sleeps when idle. The first question after a quiet spell waits for it to wake, usually under a minute.</li>
            <li>Results are capped at 1,000 rows in the page. Add your own LIMIT or aggregate to see a different slice.</li>
            <li>
              {DATA_DATE
                ? `The data is the province’s download of ${DATA_DATE}, not live. A weekly job downloads it again, rebuilds the Parquet and ships it only if its row counts and joins check out against the last build.`
                : 'The data is a snapshot of the province’s download, not live.'}
            </li>
            <li>Free model quotas are shared by everyone using the page. If one provider is exhausted the API falls back to the next.</li>
          </ul>
        </div>
      </section>

      <section className={classes.section}>
        <h2>The rest of the project</h2>
        <div className={classes.body}>
          <p>
            The repository also holds the Access to Parquet build, a container image scanned in CI, a
            Helm chart tested on a kind cluster, Terraform for Azure Container Apps, Prometheus metrics
            with a Grafana dashboard, and a Redis Streams job queue with retries and a dead-letter
            queue. Those are built and tested but are not part of this live page, which uses only the
            static site and the small API.
          </p>
          <p>
            <a href="https://github.com/parsaj-dev/natural-queries">Read the source on GitHub</a>, or{' '}
            <Link to="/">go back and ask something</Link>.
          </p>
        </div>
      </section>
    </article>
  );
}
