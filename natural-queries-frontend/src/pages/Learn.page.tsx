import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  IconArrowLeft,
  IconArrowRight,
  IconBulb,
  IconCheck,
  IconPlayerPlay,
  IconTable,
} from '@tabler/icons-react';
import { useOutletContext } from 'react-router-dom';
import { Button, PasswordInput, Select } from '@mantine/core';
import { fetchProviders, type ModelInfo } from '@/API/client';
import {
  generateMultiChapterStory,
  generateSingleStory,
  type Difficulty,
  type MultiChapterStory,
  type Story,
  type StoryProgress,
} from '@/API/StoryModeAPI';
import { ResultsColumn, ResultsPanel } from '@/components/Results/ResultsPanel';
import SchemaViewer from '@/components/SchemaViewer/SchemaViewer';
import { SqlEditor } from '@/components/SqlEditor/SqlEditor';
import { useSchemaViewer } from '@/contexts/SchemaContext';
import { QueryResult, runQuery, warmUp } from '@/db/duckdb';
import { formatCell, isCountColumn, isNumericType } from '@/db/format';
import { gradeQuery } from '@/db/grade';
import type { ApiStatus } from '@/hooks/useApiStatus';
import { formatSql } from '@/lib/formatSql';
import {
  DATA_OPTIONS,
  DIFFICULTIES,
  pickSelection,
  SKILL_OPTIONS,
  toLesson,
  type LessonOption,
} from '@/lib/lessons';
import { clearSavedLesson, loadSavedLesson, saveLesson, type TaskWork } from '@/lib/lessonStore';
import { tokenize } from '@/lib/sqlTokens';
import editorClasses from '@/components/SqlEditor/SqlEditor.module.css';
import classes from './Learn.module.css';

// Rows shown for a learner's query. Grading compares the full results inside
// DuckDB, so this cap only limits what is drawn.
const MAX_ROWS = 200;

const PROVIDER_GROUPS: Record<string, string> = {
  groq: 'Groq',
  google: 'Google Gemini',
  anthropic: 'Anthropic (your own key)',
};

type Length = 'single' | 'multi';

type Verdict =
  | { kind: 'correct'; text: string }
  | { kind: 'wrong'; text: string }
  | { kind: 'error'; text: string };

const EMPTY_WORK: TaskWork = { query: '', solved: false, hint: false, reference: false };

const isNumeric = isNumericType;
const errorText = (error: unknown) => (error instanceof Error ? error.message : 'Unknown error');
const toggle = (values: string[], value: string) =>
  values.includes(value) ? values.filter((item) => item !== value) : [...values, value];
const paragraphs = (text: string) => text.split(/\n+/).filter((part) => part.trim());

// What the status line says while a lesson is being written. Before the queue
// reports anything, the request is still on its way (or the API is waking up).
const writingLabel = (progress: StoryProgress | null, apiReady: boolean) => {
  if (!progress) {
    return apiReady ? 'Writing the lesson' : 'Waking the API, then writing the lesson';
  }
  if (progress.state === 'queued') {
    return 'In the queue';
  }
  if (progress.state === 'retrying' || progress.attempts > 0) {
    return `Writing the lesson again, attempt ${progress.attempts + 1}`;
  }
  return 'Writing the lesson';
};

function Choices({
  legend,
  options,
  selected,
  onToggle,
}: {
  legend: string;
  options: LessonOption[];
  selected: string[];
  onToggle: (value: string) => void;
}) {
  return (
    <fieldset className={classes.group}>
      <legend className={classes.legend}>{legend}</legend>
      {options.map((option) => (
        <label key={option.value} className={classes.choice}>
          <input
            type="checkbox"
            checked={selected.includes(option.value)}
            onChange={() => onToggle(option.value)}
          />
          <span>
            <span className={classes.choiceLabel}>{option.label}</span>
            <span className={classes.choiceDetail}>{option.detail}</span>
          </span>
        </label>
      ))}
    </fieldset>
  );
}

function Sql({ text }: { text: string }) {
  return (
    <pre className={classes.sql}>
      {tokenize(text).map((token, index) => (
        <span key={index} className={editorClasses[token.kind]}>
          {token.text}
        </span>
      ))}
    </pre>
  );
}

export function LearnPage() {
  const apiStatus = useOutletContext<ApiStatus>();
  const { isOpen, openSchema, closeSchema } = useSchemaViewer();
  const saved = useMemo(loadSavedLesson, []);

  // What the lesson should cover.
  const [elements, setElements] = useState<string[]>([]);
  const [skills, setSkills] = useState<string[]>([]);
  const [difficulty, setDifficulty] = useState<Difficulty>('beginner');
  const [length, setLength] = useState<Length>('single');
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [model, setModel] = useState<string | null>(null);
  const [apiKey, setApiKey] = useState('');

  // Writing the lesson.
  const [isWriting, setIsWriting] = useState(false);
  // Where the lesson job is in the queue; null until the API reports it.
  const [progress, setProgress] = useState<StoryProgress | null>(null);
  const abort = useRef<AbortController | null>(null);
  const [seconds, setSeconds] = useState(0);
  const [writeError, setWriteError] = useState<string | null>(null);
  const request = useRef(0);

  // The lesson and the learner's work in it.
  const [story, setStory] = useState<Story | MultiChapterStory | null>(saved?.story ?? null);
  const [work, setWork] = useState<Record<string, TaskWork>>(saved?.work ?? {});
  const [position, setPosition] = useState(saved?.position ?? 0);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [results, setResults] = useState<QueryResult | null>(null);
  const [isChecking, setIsChecking] = useState(false);
  const taskHeading = useRef<HTMLHeadingElement>(null);

  const lesson = useMemo(() => (story ? toLesson(story) : null), [story]);
  const task = lesson?.tasks[Math.min(position, lesson.tasks.length - 1)] ?? null;
  const chapter = lesson && task ? lesson.chapters[task.chapter] : null;
  const current = task ? (work[task.key] ?? EMPTY_WORK) : EMPTY_WORK;
  const solvedCount = lesson ? lesson.tasks.filter((item) => work[item.key]?.solved).length : 0;

  const modelInfo = useMemo(() => models.find((item) => item.id === model) ?? null, [models, model]);
  const needsKey = modelInfo?.byok_only ?? false;
  const modelOptions = useMemo(() => {
    const groups = new Map<string, { value: string; label: string }[]>();
    for (const item of models) {
      const group = PROVIDER_GROUPS[item.provider] ?? item.provider;
      groups.set(group, [...(groups.get(group) ?? []), { value: item.id, label: item.label }]);
    }
    return Array.from(groups, ([group, items]) => ({ group, items }));
  }, [models]);

  const columns = useMemo<ResultsColumn<Record<string, unknown>>[]>(
    () =>
      (results?.columns ?? []).map((column) => {
        const grouped = isCountColumn(column.name, column.type, results?.sql ?? '');
        return {
          key: column.name,
          header: column.name,
          numeric: isNumeric(column.type),
          render: (row) => formatCell(row[column.name], column.type, { grouped }),
        };
      }),
    [results]
  );

  useEffect(() => {
    warmUp();
    fetchProviders()
      .then((data) => {
        setModels(data.models);
        setModel((value) => value ?? data.default);
      })
      .catch(() => {
        // The header reports the API state; the picker stays empty until it answers.
      });
    return () => {
      request.current += 1;
      abort.current?.abort();
    };
  }, []);

  // A lesson takes a minute to write, so it survives a reload.
  useEffect(() => {
    if (story) {
      saveLesson({ story, work, position });
    }
  }, [story, work, position]);

  useEffect(() => {
    if (!isWriting) {
      return undefined;
    }
    const started = Date.now();
    setSeconds(0);
    const timer = setInterval(() => setSeconds(Math.round((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [isWriting]);

  const missing = [
    elements.length === 0 ? 'one part of the data' : '',
    skills.length === 0 ? 'one skill' : '',
    needsKey && !apiKey.trim() ? 'your API key for this model' : '',
  ].filter(Boolean);

  const writeLesson = async () => {
    if (missing.length > 0 || isWriting) {
      return;
    }
    const id = ++request.current;
    setIsWriting(true);
    setWriteError(null);
    setProgress(null);
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    try {
      const options = {
        model: model ?? undefined,
        apiKey: needsKey ? apiKey.trim() : undefined,
        signal: controller.signal,
        onProgress: (next: StoryProgress) => {
          if (request.current === id) {
            setProgress(next);
          }
        },
      };
      const written =
        length === 'single'
          ? await generateSingleStory(elements, skills, difficulty, options)
          : await generateMultiChapterStory(elements, skills, difficulty, options);
      if (request.current !== id) {
        return;
      }
      if (toLesson(written).tasks.length === 0) {
        throw new Error('The model returned a lesson with no tasks. Try again.');
      }
      setStory(written);
      setWork({});
      setPosition(0);
      setVerdict(null);
      setResults(null);
    } catch (error) {
      if (request.current === id) {
        setWriteError(errorText(error));
      }
    } finally {
      if (request.current === id) {
        setIsWriting(false);
      }
    }
  };

  const stopWriting = () => {
    request.current += 1;
    abort.current?.abort();
    setIsWriting(false);
  };

  const patchWork = useCallback((key: string, patch: Partial<TaskWork>) => {
    setWork((all) => ({ ...all, [key]: { ...(all[key] ?? EMPTY_WORK), ...patch } }));
  }, []);

  const goTo = (next: number) => {
    setPosition(next);
    setVerdict(null);
    setResults(null);
    // Move focus with the content so keyboard and screen reader users follow.
    requestAnimationFrame(() => taskHeading.current?.focus());
  };

  const check = async () => {
    if (!task || !current.query.trim() || isChecking) {
      return;
    }
    const { key, step } = task;
    setIsChecking(true);
    setVerdict(null);
    try {
      let result: QueryResult;
      try {
        result = await runQuery(current.query, { maxRows: MAX_ROWS });
      } catch (error) {
        setResults(null);
        setVerdict({ kind: 'error', text: errorText(error) });
        return;
      }
      setResults(result);
      const grade = await gradeQuery(current.query, step.solution);
      setVerdict({ kind: grade.correct ? 'correct' : 'wrong', text: grade.feedback });
      if (grade.correct) {
        patchWork(key, { solved: true });
      }
    } finally {
      setIsChecking(false);
    }
  };

  const startOver = () => {
    clearSavedLesson();
    setStory(null);
    setWork({});
    setPosition(0);
    setVerdict(null);
    setResults(null);
  };

  if (!lesson || !task || !chapter) {
    return (
      <div className={classes.page}>
        <section className={classes.intro}>
          <p className={classes.eyebrow}>Learn</p>
          <h1 className={classes.headline}>Learn SQL on the real records</h1>
          <p className={classes.lede}>
            Choose what to practise. A model writes a short lesson about Alberta&rsquo;s water
            wells, and each answer is checked by running your query and a reference query in your
            browser and comparing the rows.
          </p>
        </section>

        <form
          className={classes.setup}
          onSubmit={(event) => {
            event.preventDefault();
            void writeLesson();
          }}
        >
          <div className={classes.columns}>
            <Choices
              legend="Part of the data"
              options={DATA_OPTIONS}
              selected={elements}
              onToggle={(value) => setElements((values) => toggle(values, value))}
            />
            <Choices
              legend="SQL to practise"
              options={SKILL_OPTIONS}
              selected={skills}
              onToggle={(value) => setSkills((values) => toggle(values, value))}
            />
          </div>

          <div className={classes.columns}>
            <fieldset className={classes.group}>
              <legend className={classes.legend}>Level</legend>
              <div className={classes.radios}>
                {DIFFICULTIES.map((option) => (
                  <label key={option.value} className={classes.radio}>
                    <input
                      type="radio"
                      name="difficulty"
                      checked={difficulty === option.value}
                      onChange={() => setDifficulty(option.value)}
                    />
                    {option.label}
                  </label>
                ))}
              </div>
            </fieldset>
            <fieldset className={classes.group}>
              <legend className={classes.legend}>Length</legend>
              <div className={classes.radios}>
                <label className={classes.radio}>
                  <input type="radio" name="length" checked={length === 'single'} onChange={() => setLength('single')} />
                  One lesson, 2 to 4 tasks
                </label>
                <label className={classes.radio}>
                  <input type="radio" name="length" checked={length === 'multi'} onChange={() => setLength('multi')} />
                  A course in chapters
                </label>
              </div>
            </fieldset>
          </div>

          <div className={classes.options}>
            <Select
              aria-label="Model that writes the lesson"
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
            <button
              type="button"
              className={classes.textButton}
              onClick={() => {
                const picked = pickSelection(difficulty);
                setElements(picked.elements);
                setSkills(picked.skills);
              }}
            >
              Pick for me
            </button>
          </div>

          <div className={classes.submit}>
            <Button type="submit" size="md" loading={isWriting} disabled={missing.length > 0}>
              Write the lesson
            </Button>
            {isWriting ? (
              <p className={classes.status} role="status">
                <span>
                  {writingLabel(progress, apiStatus === 'ready')}
                  <span className={classes.seconds}> {seconds} s</span>
                </span>
                <span className={classes.statusDetail}>
                  The model drafts it, then the API checks every reference query against the schema.
                  {length === 'multi' ? ' A course can take a couple of minutes.' : ' This can take a minute.'}
                </span>
                <button type="button" className={classes.textButton} onClick={stopWriting}>
                  Stop waiting
                </button>
              </p>
            ) : (
              missing.length > 0 && <p className={classes.statusDetail}>Choose {missing.join(' and ')}.</p>
            )}
          </div>

          {writeError && (
            <div className={classes.error} role="alert">
              <strong>No lesson was written.</strong>
              <span>{writeError}</span>
              <span>Try again, or pick another model.</span>
            </div>
          )}
        </form>
      </div>
    );
  }

  const total = lesson.tasks.length;
  const isFirst = task.position === 0;
  const isLast = task.position === total - 1;
  const startsChapter = chapter.tasks[0].key === task.key;
  const endsChapter = chapter.tasks[chapter.tasks.length - 1].key === task.key;
  const reference = formatSql(task.step.solution);
  const explanation = task.step.explanation as typeof task.step.explanation | undefined;
  const explanationSteps = explanation?.steps ?? [];
  const level = DIFFICULTIES.find((option) => option.value === story?.difficulty)?.label;
  const shape =
    lesson.chapters.length > 1
      ? `${lesson.chapters.length} chapters, ${total} tasks`
      : `${total} ${total === 1 ? 'task' : 'tasks'}`;

  return (
    <div className={classes.page}>
      <section className={classes.lessonHead}>
        <p className={classes.eyebrow}>{[level ? `${level} lesson` : 'Lesson', shape].join(' \u00b7 ')}</p>
        <h1 className={classes.lessonTitle}>{lesson.title}</h1>
        {isFirst && paragraphs(lesson.context).map((text) => <p key={text} className={classes.prose}>{text}</p>)}
        <button type="button" className={classes.textButton} onClick={startOver}>
          Leave this lesson and set up another
        </button>
      </section>

      <div className={classes.workspace}>
        <nav className={classes.outline} aria-label="Tasks in this lesson">
          <h2 className={classes.sideTitle}>
            {solvedCount} of {total} solved
          </h2>
          {lesson.chapters.map((part, index) => (
            <div key={part.tasks[0]?.key ?? index} className={classes.part}>
              {part.title && (
                <p className={classes.partTitle}>
                  Chapter {index + 1}: {part.title}
                </p>
              )}
              <ol className={classes.track}>
                {part.tasks.map((item) => {
                  const state = work[item.key]?.solved ? 'pass' : item.key === task.key ? 'active' : 'pending';
                  return (
                    <li key={item.key} className={classes.entry} data-state={state}>
                      <span className={classes.mark} aria-hidden="true" />
                      <button
                        type="button"
                        className={classes.entryButton}
                        aria-current={item.key === task.key ? 'step' : undefined}
                        onClick={() => goTo(item.position)}
                      >
                        <span className={classes.entryLabel}>
                          {work[item.key]?.solved && (
                            <IconCheck size={14} stroke={2.5} className={classes.chipCheck} aria-hidden="true" />
                          )}
                          Task {item.position + 1}
                          {work[item.key]?.solved && <span className={classes.srOnly}>, solved</span>}
                        </span>
                        <span className={classes.entryDetail}>{item.step.task}</span>
                      </button>
                    </li>
                  );
                })}
              </ol>
            </div>
          ))}
        </nav>

        <div className={classes.content}>
          {chapter.title && startsChapter && (
            <section className={classes.chapter} aria-label="About this chapter">
              <h2 className={classes.sectionTitle}>
                Chapter {task.chapter + 1}: {chapter.title}
              </h2>
              {chapter.introduction &&
                paragraphs(chapter.introduction).map((text) => <p key={text} className={classes.prose}>{text}</p>)}
              {chapter.objectives.length > 0 && (
                <p className={classes.objectivesLabel}>In this chapter</p>
              )}
              {chapter.objectives.length > 0 && (
                <ul className={classes.objectives}>
                  {chapter.objectives.map((objective) => (
                    <li key={objective}>{objective}</li>
                  ))}
                </ul>
              )}
            </section>
          )}

          <section aria-labelledby="task-heading">
            <h2 id="task-heading" ref={taskHeading} tabIndex={-1} className={classes.count}>
              Task {task.position + 1} of {total}
            </h2>
            <p className={classes.prose}>{task.step.context}</p>
            <p className={classes.task}>{task.step.task}</p>

            <SqlEditor
              label="Your SQL query"
              value={current.query}
              onChange={(value) => patchWork(task.key, { query: value })}
              onRun={() => void check()}
              placeholder="Write your query here"
            />
            <div className={classes.toolbar}>
              <Button
                size="xs"
                leftSection={<IconPlayerPlay size={14} />}
                loading={isChecking}
                disabled={!current.query.trim()}
                onClick={() => void check()}
              >
                Run and check
              </Button>
              <Button
                size="xs"
                variant="subtle"
                color="gray"
                aria-expanded={current.hint}
                onClick={() => patchWork(task.key, { hint: !current.hint })}
              >
                {current.hint ? 'Hide the hint' : 'Show a hint'}
              </Button>
              <Button
                size="xs"
                variant="subtle"
                color="gray"
                aria-expanded={current.reference}
                onClick={() => patchWork(task.key, { reference: !current.reference })}
              >
                {current.reference ? 'Hide the reference query' : 'Show the reference query'}
              </Button>
              <Button size="xs" variant="subtle" color="gray" leftSection={<IconTable size={14} />} onClick={openSchema}>
                Browse the tables
              </Button>
              <span className={classes.keys}>Ctrl+Enter runs and checks.</span>
            </div>
          </section>

          {current.hint && (
            <p className={classes.hint}>
              <IconBulb size={18} className={classes.hintIcon} aria-hidden="true" />
              <span>
                <strong>Hint.</strong> {task.step.hint}
              </span>
            </p>
          )}

          <div aria-live="polite">
            {verdict?.kind === 'correct' && (
              <div className={classes.verdict} data-kind="correct">
                <strong>Correct.</strong>
                <span>{verdict.text}</span>
              </div>
            )}
            {verdict?.kind === 'wrong' && (
              <div className={classes.verdict} data-kind="wrong">
                <strong>Not yet.</strong>
                <span>{verdict.text}</span>
              </div>
            )}
            {verdict?.kind === 'error' && (
              <div className={classes.verdict} data-kind="error">
                <strong>DuckDB could not run this query.</strong>
                <span className={classes.errorDetail}>{verdict.text}</span>
              </div>
            )}
          </div>

          {results && (
            <ResultsPanel
              rows={results.rows}
              columns={columns}
              title="Your results"
              height={320}
              meta={results.truncated ? `first ${MAX_ROWS} shown, the query matched more` : undefined}
            />
          )}

          {current.reference && (
            <section className={classes.reference} aria-label="Reference query">
              <h2 className={classes.sectionTitle}>Reference query</h2>
              <p className={classes.aside}>
                One correct answer, written by the model and checked by the API. Yours can look
                different and still return the same rows.
              </p>
              <Sql text={reference} />
              {explanation?.overview && <p className={classes.prose}>{explanation.overview}</p>}
              {explanationSteps.length > 0 && (
                <dl className={classes.clauses}>
                  {explanationSteps.map((part) => (
                    <div key={part.sql}>
                      <dt>{part.sql}</dt>
                      <dd>{part.explanation}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </section>
          )}

          {chapter.conclusion && endsChapter && current.solved && (
            <p className={classes.note}>
              <strong>End of chapter {task.chapter + 1}.</strong> {chapter.conclusion}
            </p>
          )}

          <div className={classes.pager}>
            <Button
              size="xs"
              variant="default"
              leftSection={<IconArrowLeft size={14} />}
              disabled={isFirst}
              onClick={() => goTo(task.position - 1)}
            >
              Previous task
            </Button>
            {isLast ? (
              solvedCount === total && (
                <span className={classes.done}>
                  That was the last task.{' '}
                  <button type="button" className={classes.textButton} onClick={startOver}>
                    Set up another lesson
                  </button>
                </span>
              )
            ) : (
              <Button
                size="xs"
                variant={current.solved ? 'filled' : 'default'}
                rightSection={<IconArrowRight size={14} />}
                onClick={() => goTo(task.position + 1)}
              >
                Next task
              </Button>
            )}
          </div>
        </div>
      </div>

      <SchemaViewer opened={isOpen} onClose={closeSchema} />
    </div>
  );
}
