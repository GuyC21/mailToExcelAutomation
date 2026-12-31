/**
 * Pure session timeout policy configuration and evaluation utilities.
 *
 * Enforces both an idle (inactivity) timeout and an absolute maximum session
 * lifetime on the client so sessions never stay indefinitely renewable.
 * Kept free of DOM/React dependencies for direct Node ESM unit testing.
 */

const DEFAULT_ENV = typeof import.meta !== 'undefined' && import.meta.env ? import.meta.env : {};

export const PERSISTENCE_MODE_KEY = 'bs_auth_persistence';
export const SESSION_META_KEY = 'bs_session_meta';
export const LOGOUT_REASON_KEY = 'bs_auth_logout_reason';
export const ACTIVITY_WRITE_THROTTLE_MS = 15_000;

const MS_PER_SECOND = 1000;
const MS_PER_MINUTE = 60 * MS_PER_SECOND;
const MS_PER_HOUR = 60 * MS_PER_MINUTE;

const LOGOUT_MESSAGES = {
  idle: 'נותקת אוטומטית עקב חוסר פעילות לשמירה על אבטחת המידע. נא להתחבר מחדש.',
  max_age: 'תוקף החיבור המקסימלי הסתיים. לצורכי אבטחה יש להתחבר מחדש.',
  token_expired: 'פג תוקף החיבור למערכת. נא להתחבר מחדש.',
  account_deleted: 'חשבונך וכל הנתונים המשויכים אליו נמחקו לצמיתות מהמערכת.',
};

/**
 * Parses a positive finite numeric env override with a safe fallback default.
 * @param {Record<string, unknown>} env - Environment dictionary.
 * @param {string} key - Environment variable name.
 * @param {number} fallback - Default positive number if missing or invalid.
 * @returns {number} Positive finite number.
 */
function parsePositiveNumber(env, key, fallback) {
  const raw = env?.[key];
  if (raw === undefined || raw === null || raw === '') return fallback;
  const num = Number(raw);
  return Number.isFinite(num) && num > 0 ? num : fallback;
}

/**
 * Resolves effective idle timeout, max lifetime, and warning lead durations.
 * Demo Visitor sessions receive stricter defaults than regular approved users.
 * @param {boolean} [isDemo=false] - Whether the active account is the Demo Visitor.
 * @param {Record<string, unknown>} [env=DEFAULT_ENV] - Optional env override map.
 * @returns {{ idleTimeoutMs: number, maxAgeMs: number, warningLeadMs: number }}
 */
export function getSessionPolicy(isDemo = false, env = DEFAULT_ENV) {
  const idleMinutes = isDemo
    ? parsePositiveNumber(env, 'VITE_DEMO_SESSION_IDLE_MINUTES', 30)
    : parsePositiveNumber(env, 'VITE_SESSION_IDLE_MINUTES', 60);

  const maxHours = isDemo
    ? parsePositiveNumber(env, 'VITE_DEMO_SESSION_MAX_HOURS', 2)
    : parsePositiveNumber(env, 'VITE_SESSION_MAX_HOURS', 12);

  const warningSeconds = parsePositiveNumber(env, 'VITE_SESSION_WARNING_SECONDS', 120);

  const idleTimeoutMs = Math.round(idleMinutes * MS_PER_MINUTE);
  const maxAgeMs = Math.round(maxHours * MS_PER_HOUR);
  // Cap warning lead time at 1/3 of the idle window so short test timeouts still work.
  const warningLeadMs = Math.min(
    Math.round(warningSeconds * MS_PER_SECOND),
    Math.floor(idleTimeoutMs / 3),
  );

  return { idleTimeoutMs, maxAgeMs, warningLeadMs };
}

/**
 * Evaluates session metadata timestamps against the active idle & max-age policy.
 * Fails closed (marks expired) if metadata is missing or contains invalid numbers.
 * @param {{ startedAt?: number, lastActivityAt?: number, isDemo?: boolean }|null} meta - Session metadata.
 * @param {number} [now=Date.now()] - Current epoch timestamp in milliseconds.
 * @param {Record<string, unknown>} [env=DEFAULT_ENV] - Optional env override map.
 * @returns {{
 *   expired: boolean,
 *   reason: 'idle'|'max_age'|null,
 *   showWarning: boolean,
 *   remainingSeconds: number,
 * }} Evaluation result.
 */
export function evaluateSessionMeta(meta, now = Date.now(), env = DEFAULT_ENV) {
  const validTimestamps =
    meta &&
    Number.isFinite(meta.startedAt) &&
    meta.startedAt > 0 &&
    Number.isFinite(meta.lastActivityAt) &&
    meta.lastActivityAt > 0;

  if (!validTimestamps) {
    return { expired: true, reason: 'max_age', showWarning: false, remainingSeconds: 0 };
  }

  const policy = getSessionPolicy(Boolean(meta.isDemo), env);
  const elapsedTotalMs = Math.max(0, now - meta.startedAt);
  const elapsedIdleMs = Math.max(0, now - meta.lastActivityAt);

  const remainingMaxAgeMs = policy.maxAgeMs - elapsedTotalMs;
  const remainingIdleMs = policy.idleTimeoutMs - elapsedIdleMs;

  if (remainingMaxAgeMs <= 0) {
    return { expired: true, reason: 'max_age', showWarning: false, remainingSeconds: 0 };
  }
  if (remainingIdleMs <= 0) {
    return { expired: true, reason: 'idle', showWarning: false, remainingSeconds: 0 };
  }

  // Only show the interactive warning for idle timeouts where "Stay signed in" helps.
  const showWarning = remainingIdleMs <= policy.warningLeadMs;
  const remainingSeconds = Math.max(
    1,
    Math.ceil(Math.min(remainingIdleMs, remainingMaxAgeMs) / MS_PER_SECOND),
  );

  return { expired: false, reason: null, showWarning, remainingSeconds };
}

/**
 * Maps an internal auto-logout reason code to a localized Hebrew notice for LoginPage.
 * @param {string|null|undefined} reason - Logout reason code.
 * @returns {string} Localized Hebrew message or empty string.
 */
export function getLogoutReasonMessage(reason) {
  return LOGOUT_MESSAGES[reason] || '';
}
