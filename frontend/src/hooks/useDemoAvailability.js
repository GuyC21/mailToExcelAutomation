/**
 * Custom hook managing cold-start resilient Demo Visitor Login visibility and pre-warming.
 */
import { useCallback, useEffect, useState } from 'react';
import { fetchDemoStatusPayload } from '../utils/authHelpers';
import {
  OPTIMISTIC_REVEAL_DELAY_MS,
  WAKE_NOTICE_DELAY_MS,
  probeDemoStatusWithRetry,
  resolveDemoEnvOverride,
} from '../utils/demoWakeup';

/**
 * Pre-warms the backend on mount and decouples Demo Visitor card visibility
 * from free-tier container cold-start latency.
 *
 * - If `VITE_DEMO_LOGIN_ENABLED=true`, shows the card immediately at `0 ms`.
 * - If `VITE_DEMO_LOGIN_ENABLED=false`, hides the card immediately and skips probing.
 * - When unset, waits `250 ms` so an awake server with `DEMO_LOGIN_ENABLED=false`
 *   hides cleanly with zero flash, while a sleeping server reveals the card at `250 ms`
 *   and continues pre-warming in the background until ready.
 *
 * @param {{ enabled?: boolean }} [options] - Enables probing when Supabase is configured.
 * @returns {{
 *   demoVisible: boolean,
 *   isWakingBackend: boolean,
 *   markDemoDisabled: () => void,
 * }} Visibility flag, background wake-up indicator, and explicit disable callback.
 */
export function useDemoAvailability({ enabled = true } = {}) {
  const envOverride = resolveDemoEnvOverride();
  const canProbe = Boolean(enabled && envOverride !== false);
  const [resolvedEnabled, setResolvedEnabled] = useState(() => envOverride === true);
  const [waking, setWaking] = useState(false);

  const markDemoDisabled = useCallback(() => {
    setResolvedEnabled(false);
    setWaking(false);
  }, []);

  useEffect(() => {
    if (!canProbe) return undefined;

    let settled = false;
    const controller = new AbortController();

    // Reveal optimistically after 250ms if the backend has not answered yet,
    // preventing cold starts from hiding Guest Login while avoiding a flash on warm disabled servers.
    const revealTimer = envOverride === null
      ? setTimeout(() => {
          if (!settled) setResolvedEnabled(true);
        }, OPTIMISTIC_REVEAL_DELAY_MS)
      : null;

    const wakeNoticeTimer = setTimeout(() => {
      if (!settled) setWaking(true);
    }, WAKE_NOTICE_DELAY_MS);

    probeDemoStatusWithRetry({
      fetchStatusFn: fetchDemoStatusPayload,
      signal: controller.signal,
    })
      .then((result) => {
        settled = true;
        setResolvedEnabled(result.enabled);
        setWaking(false);
      })
      .catch((err) => {
        if (err?.name !== 'AbortError') {
          settled = true;
          setWaking(false);
        }
      })
      .finally(() => {
        if (revealTimer) clearTimeout(revealTimer);
        clearTimeout(wakeNoticeTimer);
      });

    return () => {
      settled = true;
      if (revealTimer) clearTimeout(revealTimer);
      clearTimeout(wakeNoticeTimer);
      controller.abort();
    };
  }, [canProbe, envOverride]);

  return {
    demoVisible: canProbe && resolvedEnabled,
    isWakingBackend: canProbe && waking,
    markDemoDisabled,
  };
}
