import { useEffect, useState } from 'react';
import { pingHealth } from '@/API/client';

// checking: first ping in flight. waking: no answer yet, the free tier is
// starting the service. ready: it answered. down: gave up after ~90 seconds.
export type ApiStatus = 'checking' | 'waking' | 'ready' | 'down';

const SLOW_AFTER_MS = 2500;
const GIVE_UP_AFTER_MS = 90_000;
const RETRY_EVERY_MS = 4000;

export function useApiStatus(): ApiStatus {
  const [status, setStatus] = useState<ApiStatus>('checking');

  useEffect(() => {
    const controller = new AbortController();
    const started = Date.now();
    let timer: ReturnType<typeof setTimeout>;
    let done = false;

    const slow = setTimeout(() => {
      if (!done) {
        setStatus('waking');
      }
    }, SLOW_AFTER_MS);

    const attempt = async () => {
      const ok = await pingHealth(controller.signal);
      if (controller.signal.aborted) {
        return;
      }
      if (ok) {
        done = true;
        setStatus('ready');
      } else if (Date.now() - started > GIVE_UP_AFTER_MS) {
        done = true;
        setStatus('down');
      } else {
        setStatus('waking');
        timer = setTimeout(attempt, RETRY_EVERY_MS);
      }
    };
    void attempt();

    return () => {
      controller.abort();
      clearTimeout(slow);
      clearTimeout(timer);
    };
  }, []);

  return status;
}
