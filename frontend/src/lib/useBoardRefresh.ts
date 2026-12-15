import { useEffect, useRef } from 'react';

// Live updates for retro boards (docs/spec.md, 6.6). Change these to trade freshness for cost.
export const ACTIVE_REFRESH_MS = 5_000;
export const IDLE_REFRESH_MS = 60_000;
export const IDLE_AFTER_MS = 2 * 60_000;

const ACTIVITY_EVENTS = ['pointerdown', 'keydown', 'scroll', 'focusin'] as const;

/**
 * Call `refresh` every 5 s while the user is active, every 60 s once they've been idle for
 * 2 minutes, never while the tab is hidden, and straight away when the tab comes back.
 */
export function useBoardRefresh(refresh: () => unknown, enabled: boolean): void {
  const saved = useRef(refresh);
  useEffect(() => {
    saved.current = refresh;
  }, [refresh]);

  useEffect(() => {
    if (!enabled) return undefined;
    let lastActivity = Date.now();
    let lastRefresh = Date.now();

    const run = () => {
      lastRefresh = Date.now();
      saved.current();
    };
    const onActivity = () => {
      const wasIdle = Date.now() - lastActivity >= IDLE_AFTER_MS;
      lastActivity = Date.now();
      // Coming back from idle: don't make them wait up to a minute for the latest.
      if (wasIdle && Date.now() - lastRefresh >= ACTIVE_REFRESH_MS) run();
    };
    const onVisibility = () => {
      if (document.visibilityState === 'visible') run();
    };

    const id = setInterval(() => {
      if (document.visibilityState === 'hidden') return;
      const now = Date.now();
      const idle = now - lastActivity >= IDLE_AFTER_MS;
      const interval = idle ? IDLE_REFRESH_MS : ACTIVE_REFRESH_MS;
      if (now - lastRefresh >= interval - 50) run();
    }, ACTIVE_REFRESH_MS);

    for (const event of ACTIVITY_EVENTS) document.addEventListener(event, onActivity, { passive: true });
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      clearInterval(id);
      for (const event of ACTIVITY_EVENTS) document.removeEventListener(event, onActivity);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [enabled]);
}
