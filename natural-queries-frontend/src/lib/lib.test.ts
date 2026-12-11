import { describe, expect, it } from 'vitest';
import { parseSSE, type PipelineEvent } from '@/API/client';
import { IDLE_LOG, type LogEntry } from '@/components/QueryLog/QueryLog';
import { toCSV } from './csv';
import { addToHistory } from './history';
import { applyEvent, failActive, retrievalDetail } from './pipelineLog';
import { tokenize } from './sqlTokens';

describe('parseSSE', () => {
  it('returns complete messages and keeps the unfinished tail', () => {
    const { events, rest } = parseSSE(
      'event: draft_started\ndata: {"attempt": 1}\n\nevent: draft\ndata: {"att'
    );
    expect(events).toEqual([{ type: 'draft_started', attempt: 1 }]);
    expect(rest).toBe('event: draft\ndata: {"att');
  });

  it('skips a message whose data is not JSON', () => {
    expect(parseSSE('event: draft\ndata: nope\n\n').events).toEqual([]);
  });
});

describe('retrievalDetail', () => {
  it('names how the tables were picked, except for the whole schema', () => {
    expect(retrievalDetail('whole', 17)).toBe('17 tables sent to the model');
    expect(retrievalDetail('hybrid', 11)).toBe(
      '11 tables sent to the model, picked by keyword and vector search'
    );
    expect(retrievalDetail('vector', 1)).toBe('1 table sent to the model, picked by vector search');
  });
});

describe('pipeline log', () => {
  const run = (events: PipelineEvent[]) =>
    events.reduce<LogEntry[]>((entries, event) => applyEvent(entries, event), []);

  it('shows a repair as a failed check, a note, and a second draft', () => {
    const entries = run([
      { type: 'retrieval', mode: 'whole', tables: 17, ms: 2 },
      { type: 'draft_started', attempt: 1 },
      { type: 'draft', attempt: 1, model: 'm', provider: 'groq', ms: 800 },
      { type: 'check', attempt: 1, name: 'json', ok: true, error: null },
      { type: 'check', attempt: 1, name: 'parse', ok: true, error: null },
      { type: 'check', attempt: 1, name: 'read_only', ok: true, error: null },
      { type: 'check', attempt: 1, name: 'bind', ok: false, error: 'unknown column' },
      { type: 'repair', attempt: 1, error: 'unknown column' },
      { type: 'draft_started', attempt: 2 },
    ]);
    expect(entries.map((entry) => [entry.label, entry.state])).toEqual([
      ['Schema read', 'pass'],
      ['SQL drafted', 'pass'],
      ['It parses', 'pass'],
      ['It only reads', 'pass'],
      ['It fits the schema', 'fail'],
      ['Sent back for repair', 'note'],
      ['SQL redrafted (try 2)', 'active'],
    ]);
  });

  it('drops the wake-up line once the API answers', () => {
    const waking: LogEntry[] = [{ id: 'wake', label: 'Waking the API', state: 'active' }];
    const entries = applyEvent(waking, { type: 'retrieval', mode: 'whole', tables: 17, ms: 1 });
    expect(entries.map((entry) => entry.id)).toEqual(['schema']);
  });

  it('marks the stage in flight as failed, or adds a failure line', () => {
    const drafting = run([{ type: 'draft_started', attempt: 1 }]);
    expect(failActive(drafting, 'provider down')[0]).toMatchObject({ state: 'fail', detail: 'provider down' });
    expect(failActive([], 'boom').at(-1)).toMatchObject({ label: 'No query produced', state: 'fail' });
  });

  it('starts from six pending stages', () => {
    expect(IDLE_LOG.every((entry) => entry.state === 'pending')).toBe(true);
    expect(IDLE_LOG).toHaveLength(6);
  });
});

describe('history', () => {
  it('moves a repeated question to the top instead of duplicating it', () => {
    const first = addToHistory([], { question: 'How many wells?', sql: 'a', at: 1 });
    const second = addToHistory(first, { question: 'Deepest well?', sql: 'b', at: 2 });
    const third = addToHistory(second, { question: 'how many wells? ', sql: 'c', at: 3 });
    expect(third.map((item) => item.sql)).toEqual(['c', 'b']);
  });
});

describe('toCSV', () => {
  it('quotes cells with commas, quotes and newlines', () => {
    expect(toCSV(['a', 'b'], [['x,y', 'say "hi"']])).toBe('a,b\r\n"x,y","say ""hi"""');
  });
});

describe('tokenize', () => {
  it('classifies keywords, functions, strings, numbers and comments', () => {
    const kinds = (sql: string) =>
      tokenize(sql)
        .filter((token) => token.text.trim())
        .map((token) => `${token.kind}:${token.text}`);
    expect(kinds("SELECT count(*) FROM Wells WHERE x = 'FE' LIMIT 5 -- top")).toEqual([
      'keyword:SELECT',
      'function:count',
      'plain:(',
      'plain:*',
      'plain:)',
      'keyword:FROM',
      'plain:Wells',
      'keyword:WHERE',
      'plain:x',
      'plain:=',
      "string:'FE'",
      'keyword:LIMIT',
      'number:5',
      'comment:-- top',
    ]);
  });

  it('round-trips the text exactly', () => {
    const sql = 'SELECT "From", 1.5\n  FROM t /* note */;';
    expect(tokenize(sql).map((token) => token.text).join('')).toBe(sql);
  });
});
