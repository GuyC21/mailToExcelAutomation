/**
 * Unit tests for cold-start resilient Demo Visitor probing and session brokering.
 */
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  brokerDemoSessionWithWakeup,
  isTransientColdStartError,
  probeDemoStatusWithRetry,
  resolveDemoEnvOverride,
} from '../demoWakeup.js';

const instantSleep = async () => {};

function makeHttpError(status, message = 'HTTP Error') {
  const err = new Error(message);
  err.status = status;
  return err;
}

function makeNetworkError() {
  const err = new Error('אין תקשורת עם השרת. ודא שה-Backend פועל.');
  err.isNetworkError = true;
  return err;
}

test('resolveDemoEnvOverride parses boolean UI visibility hints safely', () => {
  assert.equal(resolveDemoEnvOverride({}), null);
  assert.equal(resolveDemoEnvOverride({ VITE_DEMO_LOGIN_ENABLED: '' }), null);
  assert.equal(resolveDemoEnvOverride({ VITE_DEMO_LOGIN_ENABLED: 'auto' }), null);
  assert.equal(resolveDemoEnvOverride({ VITE_DEMO_LOGIN_ENABLED: 'true' }), true);
  assert.equal(resolveDemoEnvOverride({ VITE_DEMO_LOGIN_ENABLED: ' TRUE ' }), true);
  assert.equal(resolveDemoEnvOverride({ VITE_DEMO_LOGIN_ENABLED: '1' }), true);
  assert.equal(resolveDemoEnvOverride({ VITE_DEMO_LOGIN_ENABLED: 'false' }), false);
  assert.equal(resolveDemoEnvOverride({ VITE_DEMO_LOGIN_ENABLED: '0' }), false);
});

test('isTransientColdStartError distinguishes gateway/network blips from policy errors', () => {
  assert.equal(isTransientColdStartError(makeNetworkError()), true);
  assert.equal(isTransientColdStartError(new TypeError('Failed to fetch')), true);
  assert.equal(isTransientColdStartError(Object.assign(new Error('timeout'), { isTimeoutError: true })), true);
  assert.equal(isTransientColdStartError(makeHttpError(502)), true);
  assert.equal(isTransientColdStartError(makeHttpError(503)), true);
  assert.equal(isTransientColdStartError(makeHttpError(504)), true);
  assert.equal(isTransientColdStartError(makeHttpError(408)), true);

  // Authoritative rejections and caller aborts must never be retried
  assert.equal(isTransientColdStartError(makeHttpError(403, 'Suspended')), false);
  assert.equal(isTransientColdStartError(makeHttpError(404, 'Disabled')), false);
  assert.equal(isTransientColdStartError(makeHttpError(429, 'Rate limited')), false);
  const abortErr = Object.assign(new Error('Aborted'), { name: 'AbortError' });
  assert.equal(isTransientColdStartError(abortErr), false);
});

test('probeDemoStatusWithRetry recovers from cold-start failures and preserves visibility on exhaustion', async () => {
  let calls = 0;
  const recovered = await probeDemoStatusWithRetry({
    sleepFn: instantSleep,
    retryDelaysMs: [10, 10, 10],
    fetchStatusFn: async () => {
      calls += 1;
      if (calls === 1) throw makeNetworkError();
      if (calls === 2) throw makeHttpError(502);
      return { enabled: true };
    },
  });
  assert.deepEqual(recovered, { enabled: true, awake: true });
  assert.equal(calls, 3);

  // Explicit disabled response hides immediately without extra retries
  let disabledCalls = 0;
  const disabled = await probeDemoStatusWithRetry({
    sleepFn: instantSleep,
    retryDelaysMs: [10, 10],
    fetchStatusFn: async () => {
      disabledCalls += 1;
      return { enabled: false };
    },
  });
  assert.deepEqual(disabled, { enabled: false, awake: true });
  assert.equal(disabledCalls, 1);

  // Exhausted retries keep enabled=true so cold starts never permanently hide the button
  const stillAsleep = await probeDemoStatusWithRetry({
    sleepFn: instantSleep,
    retryDelaysMs: [10, 10],
    fetchStatusFn: async () => {
      throw makeNetworkError();
    },
  });
  assert.deepEqual(stillAsleep, { enabled: true, awake: false });
});

test('brokerDemoSessionWithWakeup completes in 1 call when warm and wakes server when cold', async () => {
  // 1. Warm server path
  let statusCalls = 0;
  let slowFired = false;
  const warmResult = await brokerDemoSessionWithWakeup({
    sleepFn: instantSleep,
    onSlowWakeup: () => { slowFired = true; },
    postDemoLoginFn: async () => ({ access_token: 'warm-jwt' }),
    fetchStatusFn: async () => { statusCalls += 1; return { enabled: true }; },
  });
  assert.deepEqual(warmResult, { access_token: 'warm-jwt' });
  assert.equal(statusCalls, 0);
  assert.equal(slowFired, false);

  // 2. Cold Render spin-up path: initial POST hits network/502, polls status until awake, then succeeds
  let awake = false;
  let postCalls = 0;
  let pollCalls = 0;
  let coldSlowFired = false;
  const coldResult = await brokerDemoSessionWithWakeup({
    sleepFn: instantSleep,
    onSlowWakeup: () => { coldSlowFired = true; },
    postDemoLoginFn: async () => {
      postCalls += 1;
      if (!awake) throw makeNetworkError();
      return { access_token: 'woken-jwt' };
    },
    fetchStatusFn: async () => {
      pollCalls += 1;
      if (pollCalls < 3) throw makeHttpError(503);
      awake = true;
      return { enabled: true };
    },
  });
  assert.deepEqual(coldResult, { access_token: 'woken-jwt' });
  assert.equal(coldSlowFired, true);
  assert.equal(postCalls, 2);
  assert.equal(pollCalls, 3);

  // 3. Authoritative 403 (suspended) fails closed immediately without polling
  await assert.rejects(
    () => brokerDemoSessionWithWakeup({
      sleepFn: instantSleep,
      postDemoLoginFn: async () => { throw makeHttpError(403, 'חשבון הדמו מושהה'); },
      fetchStatusFn: async () => { throw new Error('Should not poll on 403'); },
    }),
    (err) => err.status === 403 && err.message === 'חשבון הדמו מושהה',
  );

  // 4. Cold server wakes up and reports demo login disabled -> fails closed with 404
  await assert.rejects(
    () => brokerDemoSessionWithWakeup({
      sleepFn: instantSleep,
      postDemoLoginFn: async () => { throw makeNetworkError(); },
      fetchStatusFn: async () => ({ enabled: false }),
    }),
    (err) => err.status === 404,
  );
});
