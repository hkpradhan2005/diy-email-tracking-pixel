// Regression test for Finding 6: a rejected async handler must be
// caught by the router's try/catch and returned as a 500 JSON error,
// never escape as an unhandled promise rejection.
//
// Runs in plain Node (no wrangler, no network, no D1): the Worker
// module only needs the standard Web globals (Request, Response, URL,
// crypto.subtle, atob), all present in Node 18+.
//
// Usage:
//   node scripts/node-router-test.mjs
// Exit code 0 = pass, 1 = fail.

import worker from '../src/index.js';

let failures = 0;
function check(name, ok, detail = '') {
  if (ok) console.log(`PASS: ${name}`);
  else {
    console.log(`FAIL: ${name}${detail ? ` (${detail})` : ''}`);
    failures += 1;
  }
}

const SECRET = 'test-secret-123';
const SIGNING = 'test-signing-secret-123';

// A D1 stub whose every call throws, simulating a database outage.
const throwingDb = {
  prepare() {
    throw new Error('simulated D1 failure');
  },
};

const throwingEnv = {
  DB: throwingDb,
  TRACKER_API_SECRET: SECRET,
  SIGNING_SECRET: SIGNING,
  RETENTION_DAYS: '90',
};

function authedRequest(url, method, body) {
  return new Request(url, {
    method,
    headers: { Authorization: `Bearer ${SECRET}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

// 1. A throwing handler must come back as a 500 JSON response, not a
//    rejected promise. The pre-fix router returned each handler call
//    without awaiting it inside try, so the rejection escaped the
//    catch and surfaced as an unhandled rejection instead of the
//    intended 500 error response.
for (const [label, req] of [
  [
    'register',
    authedRequest('http://localhost/api/messages', 'POST', {
      sending_account: 'sender@example.com',
      recipient: 'recipient@example.com',
      message_ref: 'router-test-1',
    }),
  ],
  ['token report', authedRequest('http://localhost/api/reports/token/aaa.bbb', 'GET')],
  [
    'kill switch',
    authedRequest('http://localhost/api/kill-switch', 'POST', { logging_enabled: true }),
  ],
]) {
  let res;
  try {
    res = await worker.fetch(req, throwingEnv);
  } catch (e) {
    check(
      `router catches a rejected ${label} handler (500, not an escaped rejection)`,
      false,
      `fetch threw: ${e.message}`,
    );
    continue;
  }
  const body = await res.json().catch(() => null);
  check(
    `router catches a rejected ${label} handler (500, not an escaped rejection)`,
    res.status === 500 && body !== null && body.error === 'Internal error',
    `got status ${res.status}`,
  );
}

// 2. Control: with a working (stub) D1 the same register call
//    succeeds, so the test above measures error handling, not a
//    broken import.
const workingDb = {
  prepare() {
    // Mirrors the D1 statement shape: prepare() returns a statement
    // with first()/all()/run(), and bind() returns the statement.
    const stmt = {
      bind: () => stmt,
      first: async () => null,
      all: async () => ({ results: [] }),
      run: async () => ({ meta: { changes: 1 } }),
    };
    return stmt;
  },
};
const workingEnv = { ...throwingEnv, DB: workingDb };
try {
  const res = await worker.fetch(
    authedRequest('http://localhost/api/messages', 'POST', {
      sending_account: 'sender@example.com',
      recipient: 'recipient@example.com',
      message_ref: 'router-test-2',
    }),
    workingEnv,
  );
  check(
    'control: register succeeds with a working D1 stub (201)',
    res.status === 201,
    `got status ${res.status}`,
  );
} catch (e) {
  check(
    'control: register succeeds with a working D1 stub (201)',
    false,
    `fetch threw: ${e.message}`,
  );
}

if (failures > 0) {
  console.log(`FAILURES: ${failures}`);
  process.exit(1);
}
console.log('ALL PASS');
