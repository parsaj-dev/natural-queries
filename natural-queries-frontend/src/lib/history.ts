// Recent questions, kept in this browser only (localStorage). Nothing is sent
// anywhere; clearing site data clears the list.
export interface HistoryItem {
  question: string;
  sql: string;
  at: number;
}

const KEY = 'nq.history.v1';
const MAX_ITEMS = 12;

export function loadHistory(): HistoryItem[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(KEY) ?? '[]');
    if (!Array.isArray(parsed)) {
      return [];
    }
    return parsed.filter(
      (item): item is HistoryItem =>
        typeof item?.question === 'string' && typeof item?.sql === 'string'
    );
  } catch {
    return [];
  }
}

// Newest first, one entry per question (asking again moves it to the top).
export function addToHistory(items: HistoryItem[], entry: HistoryItem): HistoryItem[] {
  const same = (item: HistoryItem) =>
    item.question.trim().toLowerCase() === entry.question.trim().toLowerCase();
  return [entry, ...items.filter((item) => !same(item))].slice(0, MAX_ITEMS);
}

export function saveHistory(items: HistoryItem[]): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(items));
  } catch {
    // Storage can be full or blocked; history is a convenience, so carry on.
  }
}
