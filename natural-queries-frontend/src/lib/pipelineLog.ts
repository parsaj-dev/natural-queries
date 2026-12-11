// Turns the API's pipeline events into the entries the query log draws.
import type { PipelineEvent } from '@/API/client';
import type { LogEntry } from '@/components/QueryLog/QueryLog';

const CHECK_LABEL: Record<string, string> = {
  json: 'Reply is readable',
  parse: 'It parses',
  read_only: 'It only reads',
  bind: 'It fits the schema',
};

const replace = (entries: LogEntry[], id: string, patch: Partial<LogEntry>) =>
  entries.map((entry) => (entry.id === id ? { ...entry, ...patch } : entry));

// Entries that were waiting on something are settled once real progress shows.
const settle = (entries: LogEntry[]) =>
  entries.filter((entry) => !(entry.id === 'wake' && entry.state === 'active'));

const RETRIEVAL_LABELS: Record<string, string> = {
  keyword: 'keyword match',
  vector: 'vector search',
  hybrid: 'keyword and vector search',
};

/** "11 tables sent to the model, picked by keyword and vector search". */
export function retrievalDetail(mode: string, tables: number): string {
  const sent = `${tables} ${tables === 1 ? 'table' : 'tables'} sent to the model`;
  const how = RETRIEVAL_LABELS[mode];
  return how ? `${sent}, picked by ${how}` : sent;
}

export function applyEvent(entries: LogEntry[], event: PipelineEvent): LogEntry[] {
  const current = settle(entries);
  switch (event.type) {
    case 'cached':
      return [
        ...current,
        { id: 'cached', label: 'Answer reused', detail: 'This question was asked recently', state: 'pass' },
      ];
    case 'retrieval':
      return [
        ...current,
        {
          id: 'schema',
          label: 'Schema read',
          detail: retrievalDetail(event.mode, event.tables),
          ms: event.ms,
          state: 'pass',
        },
      ];
    case 'draft_started':
      return [
        ...current,
        {
          id: `draft-${event.attempt}`,
          label: event.attempt === 1 ? 'SQL drafted' : `SQL redrafted (try ${event.attempt})`,
          detail: 'Waiting for the model',
          state: 'active',
        },
      ];
    case 'draft':
      return replace(current, `draft-${event.attempt}`, {
        detail: `${event.model} on ${event.provider}`,
        ms: event.ms,
        state: 'pass',
      });
    case 'check':
      // A readable reply is the normal case, so only a failure is worth a line.
      if (event.name === 'json' && event.ok) {
        return current;
      }
      return [
        ...current,
        {
          id: `check-${event.attempt}-${event.name}`,
          label: CHECK_LABEL[event.name] ?? event.name,
          detail: event.ok ? undefined : (event.error ?? 'Check failed'),
          state: event.ok ? 'pass' : 'fail',
        },
      ];
    case 'repair':
      return [
        ...current,
        {
          id: `repair-${event.attempt}`,
          label: 'Sent back for repair',
          detail: 'The model gets the exact error and tries again',
          state: 'note',
        },
      ];
    case 'error':
      return failActive(current, event.detail);
    default:
      return current;
  }
}

// Mark whatever was in flight as failed, or add a failure line if nothing was.
export function failActive(entries: LogEntry[], detail: string): LogEntry[] {
  const settled = settle(entries);
  if (settled.some((entry) => entry.state === 'active')) {
    return settled.map((entry) =>
      entry.state === 'active' ? { ...entry, state: 'fail' as const, detail } : entry
    );
  }
  return [...settled, { id: 'failed', label: 'No query produced', detail, state: 'fail' }];
}

export function upsert(entries: LogEntry[], entry: LogEntry): LogEntry[] {
  return entries.some((item) => item.id === entry.id)
    ? replace(entries, entry.id, entry)
    : [...entries, entry];
}
