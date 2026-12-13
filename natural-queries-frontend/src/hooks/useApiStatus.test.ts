import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getJSON } from '@/API/client';
import { useApiStatus } from './useApiStatus';

describe('useApiStatus', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('keeps pinging after it says unreachable, and turns ready on the next answer', async () => {
    let up = false;
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        if (!up) {
          throw new TypeError('Failed to fetch');
        }
        return new Response('{"status":"ok"}', { status: 200 });
      })
    );
    const { result } = renderHook(() => useApiStatus());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(200_000);
    });
    expect(result.current).toBe('down');

    up = true;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(31_000);
    });
    expect(result.current).toBe('ready');
  });

  it('turns ready when any other API call gets an answer', async () => {
    let healthy = false;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.endsWith('/health') && !healthy) {
          return new Promise<Response>(() => {});
        }
        return new Response('{}', { status: 200 });
      })
    );
    const { result } = renderHook(() => useApiStatus());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(result.current).toBe('waking');

    await act(async () => {
      await getJSON('/providers');
    });
    expect(result.current).toBe('ready');
    healthy = true;
  });
});
