/**
 * Cold-start resilient Demo Visitor status probing and login brokering utilities.
 * Kept free of React/DOM dependencies for direct Node ESM unit testing.
 */
const DEFAULT_ENV = typeof import.meta !== 'undefined' && import.meta.env ? import.meta.env : {};
/** Delay before optimistically revealing Demo UI when backend is slow/asleep. */
export const OPTIMISTIC_REVEAL_DELAY_MS = 250;
/** Delay before displaying a cold-start wake-up notice to the visitor. */
export const WAKE_NOTICE_DELAY_MS = 2500;
const PER_ATTEMPT_TIMEOUT_MS = 15_000;
const STATUS_RETRY_DELAYS_MS = [2000, 3000, 4000, 5000, 5000, 5000, 5000, 5000, 5000, 5000];
const TRANSIENT_HTTP_STATUSES = new Set([408, 502, 503, 504]);

const createAbortError = () => Object.assign(new Error('The operation was aborted.'), { name: 'AbortError' });

/**
 * Abortable delay helper that cleans up timers and listeners on completion.
 * @param {number} ms - Milliseconds to sleep.
 * @param {AbortSignal} [signal] - Optional abort signal.
 * @returns {Promise<void>}
 */
export function defaultSleep(ms, signal) {
  if (signal?.aborted) return Promise.reject(createAbortError());
  return new Promise((resolve, reject) => {
    const onAbort = () => { clearTimeout(timer); reject(createAbortError()); };
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

/**
 * Parses optional `VITE_DEMO_LOGIN_ENABLED` non-secret UI visibility hint.
 * @param {Record<string, unknown>} [env=DEFAULT_ENV] - Environment dictionary.
 * @returns {boolean|null} Explicit boolean override, or `null` when unset.
 */
export function resolveDemoEnvOverride(env = DEFAULT_ENV) {
  const raw = String(env?.VITE_DEMO_LOGIN_ENABLED ?? '').trim().toLowerCase();
  if (raw === 'true' || raw === '1') return true;
  if (raw === 'false' || raw === '0') return false;
  return null;
}

/**
 * Returns true when `err` reflects a transient cold-start/gateway blip rather than
 * an authoritative policy rejection (403 suspended, 404 disabled, 429 rate-limited).
 * @param {unknown} err - Caught error from fetch/apiRequest.
 * @returns {boolean}
 */
export function isTransientColdStartError(err) {
  if (!err || typeof err !== 'object') return false;
  if (err.isTimeoutError || err.isNetworkError || err instanceof TypeError) return true;
  if (err.name === 'AbortError') return false;
  return typeof err.status === 'number' && TRANSIENT_HTTP_STATUSES.has(err.status);
}

/**
 * Wraps an async request callback with a per-attempt timeout linked to `parentSignal`.
 * @template T
 * @param {(signal: AbortSignal) => Promise<T>} fn - Request callback accepting an AbortSignal.
 * @param {number} timeoutMs - Per-attempt timeout in milliseconds.
 * @param {AbortSignal} [parentSignal] - Caller lifecycle abort signal.
 * @returns {Promise<T>}
 */
async function withAttemptTimeout(fn, timeoutMs, parentSignal) {
  if (parentSignal?.aborted) throw createAbortError();
  const ctrl = new AbortController();
  let timedOut = false;
  const onParentAbort = () => ctrl.abort();
  const timer = setTimeout(() => { timedOut = true; ctrl.abort(); }, timeoutMs);
  parentSignal?.addEventListener('abort', onParentAbort, { once: true });
  try {
    return await fn(ctrl.signal);
  } catch (err) {
    if (timedOut && !parentSignal?.aborted) {
      const timeoutErr = new Error('שרת ההדגמה עדיין מתעורר ממצב המתנה. נסה שוב בעוד מספר שניות.');
      timeoutErr.isTimeoutError = true;
      throw timeoutErr;
    }
    throw err;
  } finally {
    clearTimeout(timer);
    parentSignal?.removeEventListener('abort', onParentAbort);
  }
}

/**
 * Probes `GET /api/auth/demo-status` across cold-start gateway blips to pre-warm
 * the backend and resolve authoritative `enabled` status once awake.
 * @param {object} options - Probe dependencies (`fetchStatusFn`, `signal`, `sleepFn`, `retryDelaysMs`, `attemptTimeoutMs`).
 * @returns {Promise<{ enabled: boolean, awake: boolean }>}
 */
export async function probeDemoStatusWithRetry({
  fetchStatusFn, signal, sleepFn = defaultSleep,
  retryDelaysMs = STATUS_RETRY_DELAYS_MS, attemptTimeoutMs = PER_ATTEMPT_TIMEOUT_MS,
}) {
  for (let attempt = 0; attempt <= retryDelaysMs.length; attempt += 1) {
    try {
      const data = await withAttemptTimeout(fetchStatusFn, attemptTimeoutMs, signal);
      return { enabled: Boolean(data?.enabled), awake: true };
    } catch (err) {
      if (signal?.aborted || err?.name === 'AbortError') throw err;
      if (err?.status === 404) return { enabled: false, awake: true };
      if (!isTransientColdStartError(err) || attempt === retryDelaysMs.length) {
        return { enabled: true, awake: false };
      }
      await sleepFn(retryDelaysMs[attempt], signal);
    }
  }
  return { enabled: true, awake: false };
}

/**
 * Brokers a Demo Visitor session, recovering automatically if clicked while the
 * backend container is mid-boot by waiting for `/api/auth/demo-status` readiness.
 * @param {object} options - Session broker callbacks (`postDemoLoginFn`, `fetchStatusFn`, `signal`, `onSlowWakeup`, `sleepFn`).
 * @returns {Promise<any>} Authenticated Demo Visitor session payload.
 */
export async function brokerDemoSessionWithWakeup({
  postDemoLoginFn, fetchStatusFn, signal, onSlowWakeup,
  sleepFn = defaultSleep, slowThresholdMs = WAKE_NOTICE_DELAY_MS, attemptTimeoutMs = PER_ATTEMPT_TIMEOUT_MS,
}) {
  let slowNotified = false;
  const notifySlow = () => { if (!slowNotified) { slowNotified = true; onSlowWakeup?.(); } };
  const slowTimer = setTimeout(notifySlow, slowThresholdMs);
  try {
    try {
      return await withAttemptTimeout(postDemoLoginFn, attemptTimeoutMs, signal);
    } catch (firstErr) {
      if (!isTransientColdStartError(firstErr)) throw firstErr;
      notifySlow();
      const status = await probeDemoStatusWithRetry({ fetchStatusFn, signal, sleepFn, attemptTimeoutMs });
      if (status.awake && !status.enabled) {
        throw Object.assign(new Error('כניסת דמו אינה פעילה בסביבה זו'), { status: 404 });
      }
      try {
        return await withAttemptTimeout(postDemoLoginFn, attemptTimeoutMs, signal);
      } catch (retryErr) {
        if (!isTransientColdStartError(retryErr)) throw retryErr;
        await sleepFn(1500, signal);
        return await withAttemptTimeout(postDemoLoginFn, attemptTimeoutMs, signal);
      }
    }
  } finally {
    clearTimeout(slowTimer);
  }
}
