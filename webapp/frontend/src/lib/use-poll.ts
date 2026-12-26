import { useEffect, useRef } from "react";

const MAX_DELAY = 30000;

/**
 * Repeat `task` while `enabled`. The next run is scheduled only after the previous one
 * finished, so requests never overlap. Failures (a throw or `false`) double the delay up
 * to 30 s; the first success resets it. The signal aborts on unmount or when disabled.
 */
export function usePoll(task: (signal: AbortSignal) => Promise<unknown>, options: { enabled: boolean; interval: number; key?: string }) {
  const { enabled, interval, key } = options;
  const latest = useRef(task);
  latest.current = task;

  useEffect(() => {
    if (!enabled) return;
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let delay = interval;
    const run = async () => {
      try {
        const ok = document.hidden || (await latest.current(abort.signal)) !== false;
        delay = ok ? interval : Math.min(MAX_DELAY, delay * 2);
      } catch {
        delay = Math.min(MAX_DELAY, delay * 2);
      }
      if (!abort.signal.aborted) timer = setTimeout(run, delay);
    };
    void run();
    return () => { abort.abort(); clearTimeout(timer); };
  }, [enabled, interval, key]);
}
