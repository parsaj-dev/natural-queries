import { describe, expect, it } from 'vitest';
import { formatDataDate } from './freshness';

describe('formatDataDate', () => {
  it('spells out the day of the download', () => {
    expect(formatDataDate('2026-12-07')).toBe('December 7, 2026');
  });

  it('shows nothing when the build had no data date', () => {
    expect(formatDataDate(undefined)).toBeNull();
    expect(formatDataDate('')).toBeNull();
    expect(formatDataDate('last week')).toBeNull();
    expect(formatDataDate('2026-13-40')).toBeNull();
  });
});
