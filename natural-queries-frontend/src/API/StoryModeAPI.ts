import { ApiError, getJSON, postJSON } from './client';

// Core Types
export type Difficulty = 'beginner' | 'intermediate' | 'advanced';

export interface QueryExplanation {
  overview: string;
  steps: {
    sql: string;
    explanation: string;
    key_concept?: string;
  }[];
}

export interface StoryStep {
  context: string;
  task: string;
  hint: string;
  solution: string;
  explanation: QueryExplanation;
}

export interface Chapter {
  title: string;
  introduction: string;
  learning_objectives: string[];
  steps: StoryStep[];
  conclusion: string;
}

export interface Story {
  title: string;
  context: string;
  difficulty: Difficulty;
  elements: string[];
  skills: string[];
  steps: StoryStep[];
}

export interface MultiChapterStory {
  title: string;
  overall_context: string;
  difficulty: Difficulty;
  elements: string[];
  skills: string[];
  chapters: Chapter[];
}

// Story generators. A lesson takes about a minute to write, so it goes through
// the API's job queue: POST /story/jobs answers at once with a job id, a worker
// writes the lesson, and this module polls the job until it is done. The worker
// retries a failed attempt by itself, and a job cut off by a restart is picked
// up again, which a single long request could not survive.
//
// Two cases use the direct POST /story instead: a bring-your-own-key model
// (the key must never be stored in the queue), and an API without a queue (503).
// Either way the backend validates every solution as runnable SQL. Answer
// checking is not string-based: the browser executes the student's query and
// the reference solution and compares results (see src/db/grade.ts).
export interface StoryOptions {
  model?: string;
  apiKey?: string;
  signal?: AbortSignal;
  // Called when the job changes state, so the page can say what is happening.
  onProgress?: (progress: StoryProgress) => void;
}

export type StoryJobState = 'queued' | 'running' | 'retrying' | 'succeeded' | 'dead';

export interface StoryProgress {
  state: StoryJobState;
  attempts: number;
}

interface JobAccepted {
  job_id: string;
  status: StoryJobState;
}

interface JobStatus<T> {
  job_id: string;
  status: StoryJobState;
  attempts: number;
  error: string | null;
  result: T | null;
}

export const POLL_INTERVAL_MS = 1500;
// Four attempts with backoff fit well inside this; past it something is stuck.
export const JOB_TIMEOUT_MS = 6 * 60 * 1000;

function wait(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException('Aborted', 'AbortError'));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

async function generateStory<T>(
  mode: 'single' | 'multi',
  elements: string[],
  skills: string[],
  difficulty: Difficulty,
  options: StoryOptions
): Promise<T> {
  const { signal, onProgress } = options;
  const body = { mode, elements, skills, difficulty, model: options.model, apiKey: options.apiKey };
  const direct = () => postJSON<T>('/story', body, { signal });

  if (options.apiKey) {
    return direct();
  }

  let accepted: JobAccepted;
  try {
    // One key per click: a repeated send of this request maps to the same job,
    // while asking again later starts a new lesson.
    accepted = await postJSON<JobAccepted>(
      '/story/jobs',
      { ...body, apiKey: undefined },
      { headers: { 'Idempotency-Key': crypto.randomUUID() }, signal }
    );
  } catch (error) {
    if (error instanceof ApiError && error.status === 503) {
      return direct();
    }
    throw error;
  }

  const deadline = Date.now() + JOB_TIMEOUT_MS;
  let last = '';
  let misses = 0;
  for (;;) {
    let job: JobStatus<T>;
    try {
      job = await getJSON<JobStatus<T>>(`/story/jobs/${accepted.job_id}`, signal);
      misses = 0;
    } catch (error) {
      // The job lives in Redis, not in this request, so a failed poll loses
      // nothing. Give up only when the API keeps failing.
      const aborted = error instanceof DOMException && error.name === 'AbortError';
      const gone = error instanceof ApiError && error.status === 404;
      misses += 1;
      if (aborted || gone || misses >= 5) {
        throw gone ? new Error('The lesson job expired. Try again.') : error;
      }
      await wait(POLL_INTERVAL_MS * 2, signal);
      continue;
    }
    const seen = `${job.status}:${job.attempts}`;
    if (seen !== last) {
      last = seen;
      onProgress?.({ state: job.status, attempts: job.attempts });
    }
    if (job.status === 'succeeded' && job.result) {
      return job.result;
    }
    if (job.status === 'dead') {
      throw new Error(job.error || 'The lesson could not be written. Try again.');
    }
    if (Date.now() > deadline) {
      throw new Error('The lesson is taking too long. Try again.');
    }
    await wait(POLL_INTERVAL_MS, signal);
  }
}

export function generateSingleStory(
  elements: string[],
  skills: string[],
  difficulty: Difficulty,
  options: StoryOptions = {}
): Promise<Story> {
  return generateStory<Story>('single', elements, skills, difficulty, options);
}

export function generateMultiChapterStory(
  elements: string[],
  skills: string[],
  difficulty: Difficulty,
  options: StoryOptions = {}
): Promise<MultiChapterStory> {
  return generateStory<MultiChapterStory>('multi', elements, skills, difficulty, options);
}
