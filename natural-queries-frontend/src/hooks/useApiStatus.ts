import { useEffect, useState } from 'react';
import { onApiAnswer, pingHealth } from '@/API/client';

// checking: first ping in flight. waking: no answer yet, the free tier is
// starting the service. ready: it answered. down: no answer for a few minutes.
// "down" is never final: pings carry on at a slower pace, and any answer from
// the API (a ping, a lesson, a query) turns the badge back to ready.
export type ApiStatus = 'checking' | 'waking' | 'ready' | 'down';

const SLOW_AFTER_MS = 2500;
// Render's free tier can take two minutes or more to start the service and load
// the model, so give it that long before saying anything worse than "waking".
const GIVE_UP_AFTER_MS = 180_000;
const RETRY_EVERY_MS = 4000;
const RETRY_WHEN_DOWN_MS = 30_000;

export function useApiStatus(): ApiStatus {
  const [status, setStatus] = useState<ApiStatus>('checking');

  useEffect(() => {
    const controller = new AbortController();
    const started = Date.now();
    let timer: ReturnType<typeof setTimeout>;
    let done = false;

    const markReady = () => {
      if (controller.signal.aborted) {
        return;
      }
      done = true;
      clearTimeout(timer);
      setStatus('ready');
    };
    const stopListening = onApiAnswer(markReady);

    const slow = setTimeout(() => {
      if (!done) {
        setStatus('waking');
      }
    }, SLOW_AFTER_MS);

    const attempt = async () => {
      const ok = await pingHealth(controller.signal);
      if (controller.signal.aborted || done) {
        return;
      }
      if (ok) {
        markReady();
      } else if (Date.now() - started > GIVE_UP_AFTER_MS) {
        setStatus('down');
        timer = setTimeout(attempt, RETRY_WHEN_DOWN_MS);
      } else {
        setStatus('waking');
        timer = setTimeout(attempt, RETRY_EVERY_MS);
      }
    };
    void attempt();

    return () => {
      controller.abort();
      stopListening();
      clearTimeout(slow);
      clearTimeout(timer);
    };
  }, []);

  return status;
}
