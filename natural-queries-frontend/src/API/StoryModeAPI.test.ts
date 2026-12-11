import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  generateMultiChapterStory,
  generateSingleStory,
  JOB_TIMEOUT_MS,
  type StoryProgress,
} from './StoryModeAPI';

type Reply = { status: number; body: unknown };

// Answers each fetch from a list, in order; the last reply repeats.
function mockFetch(replies: Reply[]) {
  let call = 0;
  const fetchMock = vi.fn().mockImplementation(async () => {
    const reply = replies[Math.min(call, replies.length - 1)];
    call += 1;
    return {
      ok: reply.status < 400,
      status: reply.status,
      statusText: 'x',
      json: async () => reply.body,
    };
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

const job = (status: string, extra: object = {}) => ({
  status: 200,
  body: { job_id: 'j1', status, attempts: 0, error: null, result: null, ...extra },
});
const accepted: Reply = { status: 202, body: { job_id: 'j1', status: 'queued' } };

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('StoryModeAPI', () => {
  it('queues the lesson, polls the job and returns its result', async () => {
    const fetchMock = mockFetch([
      accepted,
      job('queued'),
      job('running'),
      job('succeeded', { result: { title: 'X' } }),
    ]);
    const seen: StoryProgress[] = [];

    const pending = generateSingleStory(['well_locations'], ['joins'], 'beginner', {
      model: 'm',
      onProgress: (p) => seen.push(p),
    });
    await vi.runAllTimersAsync();

    expect(await pending).toEqual({ title: 'X' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toMatch(/\/story\/jobs$/);
    expect(init.headers['Idempotency-Key']).toBeTruthy();
    expect(JSON.parse(init.body)).toEqual({
      mode: 'single',
      elements: ['well_locations'],
      skills: ['joins'],
      difficulty: 'beginner',
      model: 'm',
    });
    expect(fetchMock.mock.calls[1][0]).toMatch(/\/story\/jobs\/j1$/);
    expect(seen.map((p) => p.state)).toEqual(['queued', 'running', 'succeeded']);
  });

  it('uses a new idempotency key for each lesson asked for', async () => {
    const fetchMock = mockFetch([accepted, job('succeeded', { result: { title: 'X' } })]);
    const first = generateMultiChapterStory(['chemical_analysis'], ['aggregates'], 'advanced');
    await vi.runAllTimersAsync();
    await first;
    const second = generateMultiChapterStory(['chemical_analysis'], ['aggregates'], 'advanced');
    await vi.runAllTimersAsync();
    await second;

    const keys = fetchMock.mock.calls
      .filter(([, init]) => init?.method === 'POST')
      .map(([, init]) => init.headers['Idempotency-Key']);
    expect(keys).toHaveLength(2);
    expect(keys[0]).not.toEqual(keys[1]);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).mode).toBe('multi');
  });

  it('sends a bring-your-own-key request straight to /story, never to the queue', async () => {
    const fetchMock = mockFetch([{ status: 200, body: { title: 'X' } }]);

    await generateSingleStory(['well_locations'], ['joins'], 'beginner', { model: 'm', apiKey: 'k' });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toMatch(/\/story$/);
    expect(JSON.parse(init.body).apiKey).toBe('k');
  });

  it('falls back to /story when the API has no queue', async () => {
    const fetchMock = mockFetch([
      { status: 503, body: { detail: 'job queue is not configured' } },
      { status: 200, body: { title: 'X' } },
    ]);

    expect(await generateSingleStory(['well_locations'], ['joins'], 'beginner')).toEqual({ title: 'X' });
    expect(fetchMock.mock.calls[1][0]).toMatch(/\/story$/);
  });

  it('reports the reason when the job is dead-lettered', async () => {
    mockFetch([accepted, job('retrying', { attempts: 1 }), job('dead', { attempts: 4, error: 'provider down' })]);

    const pending = generateSingleStory(['well_locations'], ['joins'], 'beginner');
    const outcome = expect(pending).rejects.toThrow('provider down');
    await vi.runAllTimersAsync();
    await outcome;
  });

  it('keeps polling through a failed poll', async () => {
    mockFetch([
      accepted,
      { status: 502, body: {} },
      job('succeeded', { result: { title: 'X' } }),
    ]);

    const pending = generateSingleStory(['well_locations'], ['joins'], 'beginner');
    await vi.runAllTimersAsync();
    expect(await pending).toEqual({ title: 'X' });
  });

  it('gives up when the job never finishes', async () => {
    mockFetch([accepted, job('running')]);

    const pending = generateSingleStory(['well_locations'], ['joins'], 'beginner');
    const outcome = expect(pending).rejects.toThrow('taking too long');
    await vi.advanceTimersByTimeAsync(JOB_TIMEOUT_MS + 5000);
    await outcome;
  });

  it('stops polling when the caller aborts', async () => {
    const fetchMock = mockFetch([accepted, job('running')]);
    const controller = new AbortController();

    const pending = generateSingleStory(['well_locations'], ['joins'], 'beginner', {
      signal: controller.signal,
    });
    const outcome = expect(pending).rejects.toThrow();
    await vi.advanceTimersByTimeAsync(2000);
    controller.abort();
    await vi.advanceTimersByTimeAsync(5000);
    await outcome;
    const calls = fetchMock.mock.calls.length;
    await vi.advanceTimersByTimeAsync(10000);
    expect(fetchMock.mock.calls.length).toBe(calls);
  });
});
