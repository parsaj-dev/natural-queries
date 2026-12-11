import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { IconCopy, IconDownload, IconLink, IconPlayerPlay, IconTable } from '@tabler/icons-react';
import { useOutletContext, useSearchParams } from 'react-router-dom';
import { Button, PasswordInput, Select } from '@mantine/core';
import { useClipboard } from '@mantine/hooks';
import {
  fetchProviders,
  generateQuery,
  streamGenerate,
  type GenerateResponse,
  type ModelInfo,
} from '@/API/client';
import { IDLE_LOG, QueryLog, type LogEntry } from '@/components/QueryLog/QueryLog';
import { ResultsColumn, ResultsPanel } from '@/components/Results/ResultsPanel';
import SchemaViewer from '@/components/SchemaViewer/SchemaViewer';
import { SqlEditor } from '@/components/SqlEditor/SqlEditor';
import { useSchemaViewer } from '@/contexts/SchemaContext';
import { QueryResult, runQuery, warmUp } from '@/db/duckdb';
import { formatCell, isCountColumn, isNumericType } from '@/db/format';
import type { ApiStatus } from '@/hooks/useApiStatus';
import { downloadCSV, toCSV } from '@/lib/csv';
import { formatSql } from '@/lib/formatSql';
import { addToHistory, loadHistory, saveHistory, type HistoryItem } from '@/lib/history';
import { applyEvent, failActive, upsert } from '@/lib/pipelineLog';
import classes from './Ask.module.css';

// Rows pulled into the page per query. The cap is applied inside DuckDB.
const MAX_ROWS = 1000;

const EXAMPLES = [
  'Which 10 drilling companies drilled the most wells?',
  'How many wells were drilled in each decade?',
  'What are the 15 most common materials recorded in lithology logs?',
  'What is the average finished well depth for each drilling method?',
  'Which wells have iron above 5 mg/L in a chemical analysis?',
];

const PROVIDER_GROUPS: Record<string, string> = {
  groq: 'Groq',
  google: 'Google Gemini',
  anthropic: 'Anthropic (your own key)',
};

const isNumeric = isNumericType;
const errorText = (error: unknown) => (error instanceof Error ? error.message : 'Unknown error');

type ResultRow = Record<string, unknown>;

// The largest value in a count column, for sizing its bars. Counts can arrive
// as bigint; at these sizes Number is exact.
const largestCount = (rows: ResultRow[], key: string) =>
  rows.reduce<number>((most, row) => Math.max(most, Number(row[key] ?? 0)), 0);

export function AskPage() {
  const apiStatus = useOutletContext<ApiStatus>();
  const { isOpen, openSchema, closeSchema } = useSchemaViewer();
  const [searchParams, setSearchParams] = useSearchParams();
  const clipboard = useClipboard({ timeout: 1600 });
  const linkClipboard = useClipboard({ timeout: 1600 });

  const [question, setQuestion] = useState(searchParams.get('q') ?? '');
  const [sql, setSql] = useState('');
  const [answer, setAnswer] = useState<GenerateResponse | null>(null);
  const [results, setResults] = useState<QueryResult | null>(null);
  const [entries, setEntries] = useState<LogEntry[]>(IDLE_LOG);
  const [isAsking, setIsAsking] = useState(false);
  const [isRunning, setIsRunning] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const [history, setHistory] = useState<HistoryItem[]>(loadHistory);

  const [models, setModels] = useState<ModelInfo[]>([]);
  const [model, setModel] = useState<string | null>(null);
  const [apiKey, setApiKey] = useState('');

  const inFlight = useRef<AbortController | null>(null);
  const apiStatusRef = useRef(apiStatus);
  apiStatusRef.current = apiStatus;

  const modelInfo = useMemo(() => models.find((item) => item.id === model) ?? null, [models, model]);
  const needsKey = modelInfo?.byok_only ?? false;
  const started = entries !== IDLE_LOG;

  const modelOptions = useMemo(() => {
    const groups = new Map<string, { value: string; label: string }[]>();
    for (const item of models) {
      const group = PROVIDER_GROUPS[item.provider] ?? item.provider;
      groups.set(group, [...(groups.get(group) ?? []), { value: item.id, label: item.label }]);
    }
    return Array.from(groups, ([group, items]) => ({ group, items }));
  }, [models]);

  const columns = useMemo<ResultsColumn<ResultRow>[]>(
    () =>
      (results?.columns ?? []).map((column) => {
        const grouped = isCountColumn(column.name, column.type, results?.sql ?? '');
        const largest = grouped && (results?.rows.length ?? 0) > 1 ? largestCount(results?.rows ?? [], column.name) : 0;
        return {
          key: column.name,
          header: column.name,
          numeric: isNumeric(column.type),
          render: (row) => formatCell(row[column.name], column.type, { grouped }),
          bar: largest > 0 ? (row) => Math.max(0, Number(row[column.name] ?? 0)) / largest : undefined,
        };
      }),
    [results]
  );

  const run = useCallback(async (statement: string) => {
    if (!statement.trim()) {
      return;
    }
    setIsRunning(true);
    setRunError(null);
    setEntries((current) =>
      upsert(current === IDLE_LOG ? [] : current, {
        id: 'run',
        label: 'Run in your browser',
        detail: 'DuckDB is reading the Parquet files',
        ms: undefined,
        state: 'active',
      })
    );
    try {
      const result = await runQuery(statement, { maxRows: MAX_ROWS });
      setResults(result);
      const count = result.rows.length.toLocaleString('en-CA');
      setEntries((current) =>
        upsert(current, {
          id: 'run',
          label: 'Run in your browser',
          detail: result.truncated ? `First ${count} rows shown` : `${count} ${result.rows.length === 1 ? 'row' : 'rows'}`,
          ms: result.ms,
          state: 'pass',
        })
      );
    } catch (error) {
      setResults(null);
      setRunError(errorText(error));
      setEntries((current) =>
        upsert(current, {
          id: 'run',
          label: 'Run in your browser',
          detail: 'DuckDB rejected the query',
          ms: undefined,
          state: 'fail',
        })
      );
    } finally {
      setIsRunning(false);
    }
  }, []);

  const ask = useCallback(
    async (text: string) => {
      const asked = text.trim();
      if (!asked) {
        return;
      }
      inFlight.current?.abort();
      const controller = new AbortController();
      inFlight.current = controller;

      setQuestion(asked);
      setSearchParams({ q: asked }, { replace: true });
      setIsAsking(true);
      setAskError(null);
      setRunError(null);
      setResults(null);
      setAnswer(null);
      setEntries(
        apiStatusRef.current === 'ready'
          ? []
          : [
              {
                id: 'wake',
                label: 'Waking the API',
                detail: 'It runs on a free tier that sleeps when idle. This can take up to a minute.',
                state: 'active',
              },
            ]
      );

      const params = { question: asked, model: model ?? undefined, apiKey: needsKey ? apiKey.trim() : undefined };
      try {
        let output: GenerateResponse;
        try {
          output = await streamGenerate(
            params,
            (event) => setEntries((current) => applyEvent(current, event)),
            controller.signal
          );
        } catch (error) {
          // An API without the streaming endpoint answers 404: use the plain one.
          if (errorText(error) !== 'Not Found') {
            throw error;
          }
          output = await generateQuery(params);
          setEntries([{ id: 'checks', label: 'Passed all three checks', state: 'pass' }]);
        }
        if (controller.signal.aborted) {
          return;
        }
        const formatted = formatSql(output.sql);
        setAnswer(output);
        setSql(formatted);
        setHistory((current) => {
          const next = addToHistory(current, { question: asked, sql: formatted, at: Date.now() });
          saveHistory(next);
          return next;
        });
        setIsAsking(false);
        await run(formatted);
      } catch (error) {
        if (controller.signal.aborted) {
          return;
        }
        const message = errorText(error);
        setAskError(message);
        setEntries((current) => failActive(current, message));
      } finally {
        if (inFlight.current === controller) {
          setIsAsking(false);
        }
      }
    },
    [apiKey, model, needsKey, run, setSearchParams]
  );

  // Start the wasm engine and load the model list while the visitor reads. A
  // question in the URL (a shared link) is asked straight away.
  const askRef = useRef(ask);
  askRef.current = ask;
  useEffect(() => {
    warmUp();
    fetchProviders()
      .then((data) => {
        setModels(data.models);
        setModel((current) => current ?? data.default);
      })
      .catch(() => {
        // The header already reports the API state; the picker just stays empty.
      });
    const shared = new URLSearchParams(window.location.search).get('q');
    if (shared) {
      void askRef.current(shared);
    }
    return () => inFlight.current?.abort();
  }, []);

  const exportCSV = () => {
    if (!results) {
      return;
    }
    const headers = results.columns.map((column) => column.name);
    const rows = results.rows.map((row) =>
      results.columns.map((column) => formatCell(row[column.name], column.type, { exact: true }))
    );
    downloadCSV('natural-queries-results.csv', toCSV(headers, rows));
  };

  const explanation = answer?.explanation;
  const drafts = answer?.attempts ?? 0;

  return (
    <div className={classes.page}>
      <section className={classes.ask}>
        <h1 className={classes.headline}>Ask Alberta&rsquo;s groundwater records a question</h1>
        <p className={classes.lede}>
          9.9 million rows from the province&rsquo;s water well reports. Your question becomes SQL,
          the SQL is checked three ways, and your own browser runs it on the data.
        </p>

        <form
          className={classes.form}
          onSubmit={(event) => {
            event.preventDefault();
            void ask(question);
          }}
        >
          <input
            className={classes.question}
            value={question}
            onChange={(event) => setQuestion(event.currentTarget.value)}
            placeholder="For example: how many wells were drilled in each decade?"
            aria-label="Your question"
            maxLength={1000}
          />
          <Button type="submit" size="lg" loading={isAsking} disabled={!question.trim() || (needsKey && !apiKey.trim())}>
            Ask
          </Button>
        </form>

        <div className={classes.options}>
          <Select
            aria-label="Model"
            data={modelOptions}
            value={model}
            onChange={setModel}
            allowDeselect={false}
            disabled={models.length === 0}
            placeholder={models.length === 0 ? 'Loading models' : undefined}
            size="xs"
            w={220}
          />
          {needsKey && (
            <PasswordInput
              aria-label={`${modelInfo?.label} API key`}
              placeholder="Your API key, used for this request only"
              value={apiKey}
              onChange={(event) => setApiKey(event.currentTarget.value)}
              size="xs"
              w={280}
            />
          )}
          <button type="button" className={classes.textButton} onClick={openSchema}>
            <IconTable size={15} aria-hidden="true" />
            Browse the tables
          </button>
        </div>
      </section>

      {/* While a question is in flight the log is the progress, so on a phone it
          leads; before and after, the examples or the answer lead. */}
      <div className={classes.workspace} data-asking={isAsking || undefined}>
        <aside className={classes.side}>
          <QueryLog entries={entries} title={started ? 'What happened to your question' : 'What happens to a question'} />

          {history.length > 0 && (
            <section className={classes.history} aria-label="Recent questions">
              <h2 className={classes.sideTitle}>Recent, kept in this browser</h2>
              <ul>
                {history.slice(0, 6).map((item) => (
                  <li key={item.at}>
                    <button type="button" className={classes.historyItem} onClick={() => void ask(item.question)}>
                      {item.question}
                    </button>
                  </li>
                ))}
              </ul>
              <button
                type="button"
                className={classes.textButton}
                onClick={() => {
                  setHistory([]);
                  saveHistory([]);
                }}
              >
                Clear
              </button>
            </section>
          )}
        </aside>

        <div className={classes.content}>
          {!started && (
            <section aria-label="Example questions">
              <h2 className={classes.sectionTitle}>Try one of these</h2>
              <ul className={classes.examples}>
                {EXAMPLES.map((example) => (
                  <li key={example}>
                    <button type="button" className={classes.example} onClick={() => void ask(example)}>
                      {example}
                    </button>
                  </li>
                ))}
              </ul>
              <p className={classes.aside}>
                Or write SQL yourself: open any example, edit the query, and run it again. Nothing
                you run leaves your browser.
              </p>
            </section>
          )}

          {askError && (
            <div className={classes.error} role="alert">
              <strong>No query was produced.</strong>
              <span>{askError}</span>
              <span>Try rewording the question, or pick another model.</span>
            </div>
          )}

          {started && !askError && (sql || isAsking) && (
            <section aria-label="The query">
              <div className={classes.sectionHead}>
                <h2 className={classes.sectionTitle}>The query</h2>
                {answer && (
                  <p className={classes.provenance}>
                    {answer.cached ? 'Reused from an earlier answer. ' : ''}
                    Written by {answer.model} in {drafts} {drafts === 1 ? 'draft' : 'drafts'}, then
                    checked.
                  </p>
                )}
              </div>
              <SqlEditor
                label="SQL query, editable"
                value={sql}
                onChange={setSql}
                onRun={() => void run(sql)}
                placeholder={isAsking ? 'Writing the query' : 'SELECT count(*) FROM Wells'}
              />
              <div className={classes.toolbar}>
                <Button
                  size="xs"
                  variant="default"
                  leftSection={<IconPlayerPlay size={14} />}
                  loading={isRunning}
                  disabled={!sql.trim()}
                  onClick={() => void run(sql)}
                >
                  Run query
                </Button>
                <Button size="xs" variant="subtle" color="gray" leftSection={<IconCopy size={14} />} onClick={() => clipboard.copy(sql)}>
                  {clipboard.copied ? 'Copied' : 'Copy SQL'}
                </Button>
                <Button
                  size="xs"
                  variant="subtle"
                  color="gray"
                  leftSection={<IconLink size={14} />}
                  onClick={() => linkClipboard.copy(window.location.href)}
                >
                  {linkClipboard.copied ? 'Link copied' : 'Copy link to this question'}
                </Button>
                <span className={classes.hint}>Edit the SQL and press Ctrl+Enter to run it again.</span>
              </div>
            </section>
          )}

          {runError && (
            <div className={classes.error} role="alert">
              <strong>DuckDB could not run this query.</strong>
              <span className={classes.errorDetail}>{runError}</span>
            </div>
          )}

          {results && (
            <ResultsPanel
              rows={results.rows}
              columns={columns}
              height={440}
              meta={[
                results.truncated ? `first ${MAX_ROWS.toLocaleString('en-CA')} shown, the query matched more` : '',
                `${results.columns.length} ${results.columns.length === 1 ? 'column' : 'columns'}`,
              ]
                .filter(Boolean)
                .join(', ')}
              actions={
                <Button size="compact-xs" variant="subtle" color="gray" leftSection={<IconDownload size={14} />} onClick={exportCSV}>
                  Download CSV
                </Button>
              }
            />
          )}

          {explanation && explanation.reasoning.length + explanation.sqlBreakdown.length > 0 && (
            <section className={classes.explain} aria-label="How the query works">
              <h2 className={classes.sectionTitle}>How the query works</h2>
              <p className={classes.aside}>
                Written by the model alongside the SQL. Read it as a guide, and check it against the
                query.
              </p>
              {explanation.reasoning.length > 0 && (
                <ol className={classes.reasoning}>
                  {explanation.reasoning.map((step) => (
                    <li key={step}>{step}</li>
                  ))}
                </ol>
              )}
              {explanation.sqlBreakdown.length > 0 && (
                <dl className={classes.clauses}>
                  {explanation.sqlBreakdown.map((item) => (
                    <div key={item.part}>
                      <dt>{item.part}</dt>
                      <dd>{item.explanation}</dd>
                    </div>
                  ))}
                </dl>
              )}
              {explanation.concepts.length > 0 && (
                <p className={classes.aside}>Concepts used: {explanation.concepts.join(', ')}.</p>
              )}
            </section>
          )}
        </div>
      </div>

      <SchemaViewer opened={isOpen} onClose={closeSchema} />
    </div>
  );
}
