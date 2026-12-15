/**
 * Adaptive authentication storage adapter and session lifecycle metadata manager.
 *
 * Routes Supabase tokens to sessionStorage (ephemeral default) or localStorage
 * ("Remember me"), tracks idle/max-age timestamps, and fails closed on expiry
 * before Supabase can silently renew stale refresh tokens.
 */
import {
  ACTIVITY_WRITE_THROTTLE_MS, LOGOUT_REASON_KEY, PERSISTENCE_MODE_KEY,
  SESSION_META_KEY, evaluateSessionMeta, getLogoutReasonMessage,
} from './sessionPolicy.js';

const DEFAULT_ENV = typeof import.meta !== 'undefined' && import.meta.env ? import.meta.env : {};
const isTokenKey = (k) => typeof k === 'string' && k.startsWith('sb-') && k.endsWith('-auth-token');
const getStore = (name) => { try { return globalThis?.[name] || null; } catch { return null; } };
const safeRead = (s, k) => { try { return s ? s.getItem(k) : null; } catch { return null; } };
const safeWrite = (s, k, v) => { try { if (s) s.setItem(k, v); } catch { /* Ignore storage errors */ } };
const safeRemove = (s, k) => { try { if (s) s.removeItem(k); } catch { /* Ignore storage errors */ } };
const listKeys = (s) => {
  if (!s) return [];
  try {
    return typeof s.key === 'function' && typeof s.length === 'number'
      ? Array.from({ length: s.length }, (_, i) => s.key(i)).filter(Boolean)
      : Object.keys(s);
  } catch { return []; }
};
const purgeAuthKeys = (s, withMode = false) => listKeys(s).forEach((k) => {
  if (k.startsWith('sb-') || k === SESSION_META_KEY || (withMode && k === PERSISTENCE_MODE_KEY)) safeRemove(s, k);
});

/**
 * Builds an isolated auth storage controller (injectable for unit testing).
 * @param {object} [deps] - Optional storage, clock, and env overrides.
 * @returns {object} Storage controller API and Supabase adapter.
 */
export function createAuthStorageController({
  localStore = getStore('localStorage'),
  sessionStore = getStore('sessionStorage'),
  nowFn = () => Date.now(),
  env = DEFAULT_ENV,
} = {}) {
  const getPersistenceMode = () => {
    if (safeRead(sessionStore, PERSISTENCE_MODE_KEY) === 'session') return 'session';
    if (safeRead(localStore, PERSISTENCE_MODE_KEY) === 'local') return 'local';
    return listKeys(localStore).some(isTokenKey) ? 'local' : 'session';
  };
  const activeStore = () => (getPersistenceMode() === 'local' ? localStore : sessionStore);
  const setPersistenceMode = (mode) => {
    const target = mode === 'local' ? 'local' : 'session';
    if (target === 'session') {
      safeWrite(sessionStore, PERSISTENCE_MODE_KEY, 'session');
      safeRemove(localStore, PERSISTENCE_MODE_KEY);
      purgeAuthKeys(localStore);
    } else {
      safeWrite(localStore, PERSISTENCE_MODE_KEY, 'local');
      safeWrite(sessionStore, PERSISTENCE_MODE_KEY, 'local');
      purgeAuthKeys(sessionStore);
    }
    return target;
  };
  const readSessionMeta = () => {
    try { const raw = safeRead(activeStore(), SESSION_META_KEY); return raw ? JSON.parse(raw) : null; }
    catch { return null; }
  };
  const writeMeta = (meta) => safeWrite(activeStore(), SESSION_META_KEY, JSON.stringify(meta));
  const initSessionMeta = ({ userId = null, isDemo = false, now = nowFn() } = {}) => {
    const meta = { userId, startedAt: now, lastActivityAt: now, isDemo: Boolean(isDemo) };
    writeMeta(meta);
    return meta;
  };
  const updateSessionMetaFlags = ({ userId, isDemo } = {}) => {
    const cur = readSessionMeta();
    if (!cur) return initSessionMeta({ userId: userId ?? null, isDemo: Boolean(isDemo) });
    const next = { ...cur, userId: userId ?? cur.userId, isDemo: isDemo !== undefined ? Boolean(isDemo) : Boolean(cur.isDemo) };
    writeMeta(next);
    return next;
  };
  const touchSessionActivity = (now = nowFn(), force = false) => {
    const meta = readSessionMeta();
    if (!meta) return { expired: false, reason: null, showWarning: false, remainingSeconds: 0 };
    // Evaluate expiry BEFORE updating lastActivityAt so stale sleeping tabs cannot self-revive.
    const status = evaluateSessionMeta(meta, now, env);
    if (status.expired) return status;
    const updated = { ...meta, lastActivityAt: now };
    if (force || now - meta.lastActivityAt >= ACTIVITY_WRITE_THROTTLE_MS) writeMeta(updated);
    return evaluateSessionMeta(updated, now, env);
  };
  const clearAllAuthStorage = () => { purgeAuthKeys(sessionStore, true); purgeAuthKeys(localStore, true); };
  const stashLogoutReason = (r) => { if (getLogoutReasonMessage(r)) safeWrite(sessionStore, LOGOUT_REASON_KEY, r); };
  const clearLogoutReason = () => safeRemove(sessionStore, LOGOUT_REASON_KEY);
  const readLogoutReason = () => getLogoutReasonMessage(safeRead(sessionStore, LOGOUT_REASON_KEY));
  const consumeLogoutReason = () => { const msg = readLogoutReason(); clearLogoutReason(); return msg; };

  const adaptiveAuthStorage = {
    getItem(key) {
      const raw = safeRead(activeStore(), key);
      if (!raw || !isTokenKey(key)) return raw;
      let parsed;
      try { parsed = JSON.parse(raw); } catch { clearAllAuthStorage(); return null; }
      let meta = readSessionMeta();
      if (!meta) {
        const ts = Date.parse(parsed?.user?.last_sign_in_at || '');
        const signInMs = Number.isFinite(ts) && ts > 0 ? ts : 0;
        meta = { userId: parsed?.user?.id || null, startedAt: signInMs, lastActivityAt: signInMs, isDemo: Boolean(parsed?.user?.app_metadata?.is_demo) };
        writeMeta(meta);
      }
      const status = evaluateSessionMeta(meta, nowFn(), env);
      if (status.expired) { clearAllAuthStorage(); stashLogoutReason(status.reason); return null; }
      return raw;
    },
    setItem(key, value) {
      safeWrite(activeStore(), key, value);
      if (!isTokenKey(key)) return;
      let parsed = null;
      try { parsed = JSON.parse(value); } catch { parsed = null; }
      const meta = readSessionMeta();
      const incomingId = parsed?.user?.id || null;
      // Preserve startedAt/lastActivityAt on silent background TOKEN_REFRESHED for the same user.
      if (!meta || (incomingId && meta.userId && meta.userId !== incomingId)) {
        initSessionMeta({ userId: incomingId, isDemo: Boolean(parsed?.user?.app_metadata?.is_demo) });
      }
    },
    removeItem(key) { safeRemove(sessionStore, key); safeRemove(localStore, key); },
  };
  const readStoredAccessToken = () => {
    const tokenKey = listKeys(activeStore()).find(isTokenKey);
    const raw = tokenKey ? adaptiveAuthStorage.getItem(tokenKey) : null;
    if (!raw) return null;
    try { return JSON.parse(raw)?.access_token || null; } catch { return null; }
  };

  return {
    getPersistenceMode, setPersistenceMode, initSessionMeta, readSessionMeta,
    updateSessionMetaFlags, touchSessionActivity, clearAllAuthStorage,
    stashLogoutReason, readLogoutReason, consumeLogoutReason, clearLogoutReason,
    adaptiveAuthStorage, readStoredAccessToken,
  };
}

export const {
  getPersistenceMode, setPersistenceMode, initSessionMeta, readSessionMeta,
  updateSessionMetaFlags, touchSessionActivity, clearAllAuthStorage,
  stashLogoutReason, readLogoutReason, consumeLogoutReason, clearLogoutReason,
  adaptiveAuthStorage, readStoredAccessToken,
} = createAuthStorageController();
