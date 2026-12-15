/**
 * Active session timeout monitor hook.
 *
 * Watches user activity, tab focus, visibility, and storage changes to enforce
 * bounded idle and absolute max-age timeouts, surfacing a warning countdown
 * before idle auto-logout.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { evaluateSessionMeta } from '../utils/sessionPolicy';
import { readSessionMeta, touchSessionActivity, updateSessionMetaFlags } from '../utils/authStorage';

const ACTIVITY_EVENTS = ['pointerdown', 'keydown', 'touchstart', 'wheel', 'mousemove'];
const MOUSEMOVE_THROTTLE_MS = 5000;

/**
 * Monitors active session lifecycle and triggers warning/expiry callbacks.
 * @param {{
 *   isAuthenticated: boolean,
 *   isDemo: boolean,
 *   userId: string|null,
 *   onExpire: (reason: string) => void,
 * }} params - Session identity flags and expiration callback.
 * @returns {{ isWarningOpen: boolean, remainingSeconds: number, staySignedIn: () => void }}
 */
export function useSessionMonitor({ isAuthenticated, isDemo, userId, onExpire }) {
  const [isWarningOpen, setIsWarningOpen] = useState(false);
  const [remainingSeconds, setRemainingSeconds] = useState(0);

  const onExpireRef = useRef(onExpire);
  const isWarningOpenRef = useRef(false);
  const expiringRef = useRef(false);
  const lastMouseCheckRef = useRef(0);

  useEffect(() => {
    onExpireRef.current = onExpire;
  }, [onExpire]);

  useEffect(() => {
    isWarningOpenRef.current = isAuthenticated && isWarningOpen;
  }, [isAuthenticated, isWarningOpen]);

  const triggerExpire = useCallback((reason) => {
    if (expiringRef.current) return;
    expiringRef.current = true;
    setIsWarningOpen(false);
    onExpireRef.current?.(reason);
  }, []);

  const checkNow = useCallback(() => {
    const status = evaluateSessionMeta(readSessionMeta());
    if (status.expired) {
      triggerExpire(status.reason);
      return;
    }
    setIsWarningOpen(status.showWarning);
    setRemainingSeconds(status.remainingSeconds);
  }, [triggerExpire]);

  useEffect(() => {
    if (!isAuthenticated) {
      expiringRef.current = false;
      return undefined;
    }

    expiringRef.current = false;
    updateSessionMetaFlags({ userId, isDemo });
    const initialTimer = window.setTimeout(checkNow, 0);

    const onVisibility = () => {
      if (document.visibilityState === 'visible') checkNow();
    };

    const onActivity = (event) => {
      // Require explicit modal confirmation once the idle warning is shown.
      if (isWarningOpenRef.current) return;
      const now = Date.now();
      if (event.type === 'mousemove') {
        if (now - lastMouseCheckRef.current < MOUSEMOVE_THROTTLE_MS) return;
        lastMouseCheckRef.current = now;
      }
      const res = touchSessionActivity(now);
      if (res.expired) triggerExpire(res.reason);
    };

    window.addEventListener('focus', checkNow);
    window.addEventListener('pageshow', checkNow);
    window.addEventListener('storage', checkNow);
    document.addEventListener('visibilitychange', onVisibility);
    ACTIVITY_EVENTS.forEach((evt) => window.addEventListener(evt, onActivity, { passive: true }));

    return () => {
      window.clearTimeout(initialTimer);
      window.removeEventListener('focus', checkNow);
      window.removeEventListener('pageshow', checkNow);
      window.removeEventListener('storage', checkNow);
      document.removeEventListener('visibilitychange', onVisibility);
      ACTIVITY_EVENTS.forEach((evt) => window.removeEventListener(evt, onActivity));
    };
  }, [isAuthenticated, isDemo, userId, checkNow, triggerExpire]);

  useEffect(() => {
    if (!isAuthenticated) return undefined;
    const pollMs = isWarningOpen ? 1000 : 5000;
    const timerId = window.setInterval(checkNow, pollMs);
    return () => window.clearInterval(timerId);
  }, [isAuthenticated, isWarningOpen, checkNow]);

  const staySignedIn = useCallback(() => {
    const res = touchSessionActivity(Date.now(), true);
    if (res.expired) {
      triggerExpire(res.reason);
      return;
    }
    setIsWarningOpen(false);
    setRemainingSeconds(res.remainingSeconds);
  }, [triggerExpire]);

  return {
    isWarningOpen: isAuthenticated && isWarningOpen,
    remainingSeconds: isAuthenticated ? remainingSeconds : 0,
    staySignedIn,
  };
}
