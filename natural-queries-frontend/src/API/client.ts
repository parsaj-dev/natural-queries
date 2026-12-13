// Calls to the FastAPI backend that generates SQL. Execution stays in the
// browser (see src/db/duckdb.ts); this module only asks the backend to turn a
// question into SQL and to list the available models.

export interface SqlBreakdownItem {
  part: string;
  explanation: string;
}

export interface QueryExplanation {
  reasoning: string[];
  sqlBreakdown: SqlBreakdownItem[];
  concepts: string[];
}

export interface GenerateResponse {
  sql: string;
  explanation: QueryExplanation;
  model: string;
  provider: string;
  attempts: number;
  cached?: boolean;
  timings_ms?: Record<string, number>;
}

export interface ModelInfo {
  id: string;
  provider: string;
  label: string;
  byok_only: boolean;
  recommended: boolean;
  notes?: string | null;
}

export interface ProvidersResponse {
  models: ModelInfo[];
  default: string;
}

// Defaults to the local dev backend; set VITE_API_URL for deployed builds.
const API_URL = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/+$/, '');

// FastAPI puts error messages in a `detail` field. Surface that to the caller
// so the UI can show why a request failed (bad input, provider down, etc).
async function readError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.detail === 'string') {
      return body.detail;
    }
  } catch {
    // fall through to the status text
  }
  return `${response.status} ${response.statusText}`;
}

// An error answer from the API, with its status so callers can branch on it.
export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

// Anyone who wants to know the API answered, whatever the call was. The status
// badge listens so a lesson or a query that went through also clears a stale
// "unreachable".
const answerListeners = new Set<() => void>();

export function onApiAnswer(listener: () => void): () => void {
  answerListeners.add(listener);
  return () => {
    answerListeners.delete(listener);
  };
}

function noteAnswer(response: Response) {
  // Render's proxy answers 502/503 while the service is still starting, so
  // only a non-gateway answer means the API itself is up.
  if (response.status < 502 || response.status > 504) {
    answerListeners.forEach((listener) => listener());
  }
}

async function request(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, init);
    noteAnswer(response);
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw error;
    }
    // fetch only rejects on a network-level failure (server down, DNS, CORS).
    throw new Error('Could not reach the server. Is the backend running?');
  }
  if (!response.ok) {
    throw new ApiError(await readError(response), response.status);
  }
  return response;
}

export async function getJSON<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await request(path, { signal });
  return response.json();
}

export async function postJSON<T>(
  path: string,
  body: unknown,
  options: { headers?: Record<string, string>; signal?: AbortSignal } = {}
): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...options.headers },
    body: JSON.stringify(body),
    signal: options.signal,
  });
  return response.json();
}

export function fetchProviders(): Promise<ProvidersResponse> {
  return getJSON<ProvidersResponse>('/providers');
}

export interface GenerateParams {
  question: string;
  model?: string;
  apiKey?: string;
}

export function generateQuery({ question, model, apiKey }: GenerateParams): Promise<GenerateResponse> {
  return postJSON<GenerateResponse>('/generate', { question, model, apiKey });
}

// One message from POST /generate/stream. The backend emits these as the
// question moves through the pipeline, so the UI can show real progress.
export type PipelineEvent =
  | { type: 'cached' }
  | { type: 'retrieval'; mode: string; tables: number; ms: number }
  | { type: 'draft_started'; attempt: number }
  | { type: 'draft'; attempt: number; model: string; provider: string; ms: number }
  | {
      type: 'check';
      attempt: number;
      name: 'json' | 'parse' | 'read_only' | 'bind';
      ok: boolean;
      error: string | null;
    }
  | { type: 'repair'; attempt: number; error: string }
  | { type: 'result'; output: GenerateResponse }
  | { type: 'error'; status: number; detail: string };

// Split a text/event-stream buffer into complete messages, returning the
// unfinished tail so the caller can prepend it to the next chunk.
export function parseSSE(buffer: string): { events: PipelineEvent[]; rest: string } {
  const blocks = buffer.split(/\r?\n\r?\n/);
  const rest = blocks.pop() ?? '';
  const events: PipelineEvent[] = [];
  for (const block of blocks) {
    let type = '';
    const data: string[] = [];
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith('event:')) {
        type = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        data.push(line.slice(5).trim());
      }
    }
    if (!type || data.length === 0) {
      continue;
    }
    try {
      events.push({ ...JSON.parse(data.join('\n')), type } as PipelineEvent);
    } catch {
      // A malformed message is skipped; the final result or error still decides.
    }
  }
  return { events, rest };
}

// Generate SQL while reporting each pipeline stage through onEvent. Resolves
// with the validated result, or rejects with the server's reason.
export async function streamGenerate(
  { question, model, apiKey }: GenerateParams,
  onEvent: (event: PipelineEvent) => void,
  signal?: AbortSignal
): Promise<GenerateResponse> {
  const response = await request('/generate/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify({ question, model, apiKey }),
    signal,
  });
  if (!response.body) {
    throw new Error('The server sent an empty response.');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let result: GenerateResponse | null = null;

  for (;;) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    const parsed = parseSSE(done ? `${buffer}\n\n` : buffer);
    buffer = parsed.rest;
    for (const event of parsed.events) {
      onEvent(event);
      if (event.type === 'result') {
        result = event.output;
      } else if (event.type === 'error') {
        throw new Error(event.detail);
      }
    }
    if (done) {
      break;
    }
  }

  if (!result) {
    throw new Error('The server closed the connection before answering.');
  }
  return result;
}

// The API runs on a free tier that sleeps when idle. Calling this on page load
// starts the wake-up while the visitor is still reading or typing. Each ping
// gives up after `timeoutMs` so one request held open by a waking proxy cannot
// use up the whole wait on its own; the caller simply pings again.
export async function pingHealth(signal?: AbortSignal, timeoutMs = 15_000): Promise<boolean> {
  const controller = new AbortController();
  const stop = () => controller.abort();
  const timer = setTimeout(stop, timeoutMs);
  signal?.addEventListener('abort', stop);
  try {
    const response = await fetch(`${API_URL}/health`, { signal: controller.signal });
    if (response.ok) {
      noteAnswer(response);
    }
    return response.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', stop);
  }
}
