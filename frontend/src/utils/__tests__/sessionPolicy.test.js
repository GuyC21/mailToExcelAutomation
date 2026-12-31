/**
 * Unit tests for sessionPolicy and createAuthStorageController.
 * Exercises idle/max-age evaluation, warning windows, adaptive storage routing,
 * silent refresh timestamp preservation, and legacy localStorage expiry.
 */
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  PERSISTENCE_MODE_KEY,
  SESSION_META_KEY,
  evaluateSessionMeta,
  getLogoutReasonMessage,
  getSessionPolicy,
} from '../sessionPolicy.js';
import { createAuthStorageController } from '../authStorage.js';

function createMemoryStorage() {
  const map = new Map();
  return {
    get length() { return map.size; },
    key(index) { return Array.from(map.keys())[index] ?? null; },
    getItem(k) { return map.has(k) ? map.get(k) : null; },
    setItem(k, v) { map.set(k, String(v)); },
    removeItem(k) { map.delete(k); },
  };
}

const MIN = 60_000;
const HOUR = 60 * MIN;
const TOKEN_KEY = 'sb-proj-auth-token';

test('getSessionPolicy applies regular vs demo defaults and env overrides', () => {
  const regular = getSessionPolicy(false, {});
  assert.equal(regular.idleTimeoutMs, 60 * MIN);
  assert.equal(regular.maxAgeMs, 12 * HOUR);
  assert.equal(regular.warningLeadMs, 120_000);

  const demo = getSessionPolicy(true, {});
  assert.equal(demo.idleTimeoutMs, 30 * MIN);
  assert.equal(demo.maxAgeMs, 2 * HOUR);

  const custom = getSessionPolicy(false, {
    VITE_SESSION_IDLE_MINUTES: '3',
    VITE_SESSION_MAX_HOURS: '4',
    VITE_SESSION_WARNING_SECONDS: '120',
  });
  assert.equal(custom.idleTimeoutMs, 3 * MIN);
  assert.equal(custom.warningLeadMs, MIN); // Capped at 1/3 of 3 minutes
});

test('evaluateSessionMeta detects active, warning, idle, max_age, and corrupt states', () => {
  const t0 = 1_700_000_000_000;
  const base = { startedAt: t0, lastActivityAt: t0, isDemo: false };

  const active = evaluateSessionMeta(base, t0 + 10 * MIN, {});
  assert.deepEqual(active, { expired: false, reason: null, showWarning: false, remainingSeconds: 50 * 60 });

  const warn = evaluateSessionMeta(base, t0 + 59 * MIN, {});
  assert.equal(warn.expired, false);
  assert.equal(warn.showWarning, true);
  assert.equal(warn.remainingSeconds, 60);

  const idle = evaluateSessionMeta(base, t0 + 60 * MIN, {});
  assert.deepEqual(idle, { expired: true, reason: 'idle', showWarning: false, remainingSeconds: 0 });

  const activeLate = { startedAt: t0, lastActivityAt: t0 + 11.9 * HOUR, isDemo: false };
  const maxAge = evaluateSessionMeta(activeLate, t0 + 12 * HOUR, {});
  assert.deepEqual(maxAge, { expired: true, reason: 'max_age', showWarning: false, remainingSeconds: 0 });

  assert.equal(evaluateSessionMeta(null, t0, {}).expired, true);
  assert.equal(evaluateSessionMeta({ startedAt: NaN, lastActivityAt: t0 }, t0, {}).expired, true);
});

test('controller routes session vs remember-me storage and preserves timestamps on refresh', () => {
  let now = 1_700_000_000_000;
  const localStore = createMemoryStorage();
  const sessionStore = createMemoryStorage();
  const ctrl = createAuthStorageController({ localStore, sessionStore, nowFn: () => now, env: {} });

  // Default / session mode keeps tokens out of localStore
  localStore.setItem(TOKEN_KEY, '{"access_token":"stale"}');
  ctrl.setPersistenceMode('session');
  assert.equal(localStore.getItem(TOKEN_KEY), null);
  assert.equal(sessionStore.getItem(PERSISTENCE_MODE_KEY), 'session');

  ctrl.initSessionMeta({ userId: 'u-1', isDemo: false });
  ctrl.adaptiveAuthStorage.setItem(TOKEN_KEY, JSON.stringify({ access_token: 't1', user: { id: 'u-1' } }));
  assert.equal(ctrl.readStoredAccessToken(), 't1');

  // Silent token refresh 20 min later must not reset startedAt or lastActivityAt
  now += 20 * MIN;
  ctrl.adaptiveAuthStorage.setItem(TOKEN_KEY, JSON.stringify({ access_token: 't2', user: { id: 'u-1' } }));
  const meta = JSON.parse(sessionStore.getItem(SESSION_META_KEY));
  assert.equal(meta.startedAt, 1_700_000_000_000);
  assert.equal(meta.lastActivityAt, 1_700_000_000_000);

  // Remember-me mode routes strictly to localStore and purges sessionStore
  ctrl.setPersistenceMode('local');
  assert.equal(sessionStore.getItem(TOKEN_KEY), null);
  ctrl.adaptiveAuthStorage.setItem(TOKEN_KEY, JSON.stringify({ access_token: 't3', user: { id: 'u-1' } }));
  assert.ok(localStore.getItem(TOKEN_KEY));
});

test('legacy localStorage session >12h old expires cleanly and sleeping tab cannot self-revive', () => {
  let now = 1_700_000_000_000;
  const localStore = createMemoryStorage();
  const sessionStore = createMemoryStorage();
  const ctrl = createAuthStorageController({ localStore, sessionStore, nowFn: () => now, env: {} });

  // Pre-upgrade session from 15 hours ago with no bs_session_meta
  const oldSignInIso = new Date(now - 15 * HOUR).toISOString();
  localStore.setItem(TOKEN_KEY, JSON.stringify({
    access_token: 'legacy-jwt',
    user: { id: 'legacy-user', last_sign_in_at: oldSignInIso },
  }));

  assert.equal(ctrl.adaptiveAuthStorage.getItem(TOKEN_KEY), null);
  assert.equal(localStore.getItem(TOKEN_KEY), null);
  assert.equal(ctrl.consumeLogoutReason(), getLogoutReasonMessage('max_age'));
  assert.equal(ctrl.consumeLogoutReason(), '');
  assert.match(getLogoutReasonMessage('account_deleted'), /נמחקו לצמיתות/);

  // Active session that went idle overnight must not overwrite lastActivityAt on touch
  ctrl.setPersistenceMode('session');
  ctrl.initSessionMeta({ userId: 'u-2', isDemo: false });
  now += 65 * MIN;
  const res = ctrl.touchSessionActivity(now, true);
  assert.equal(res.expired, true);
  assert.equal(res.reason, 'idle');
  assert.equal(ctrl.readSessionMeta().lastActivityAt, 1_700_000_000_000);
});
