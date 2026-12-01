// Node tests for the v9 review fixes (TESTS.md T21, Finding 3):
// atomic send-state updates and concurrent duplicate registrations.
//
// Runs in plain Node (no wrangler, no network, no D1): the Worker
// module only needs the standard Web globals (Request, Response, URL,
// crypto.subtle), all present in Node 18+.
//
// The stub D1 below is an in-memory messages table that implements
// the exact SQL the Worker issues for register / mark-state, including
// the conditional UPDATE ... WHERE state IN (...) predicate (a row is
// only updated when its current state is in the list, and run()
// reports meta.changes). The race hooks (hideKeyOnce, failInsertOnce,
// onBeforeUpdate) simulate the interleaving a second concurrent
// request would cause, so the conditional-UPDATE and UNIQUE-catch
// branches can be exercised without real concurrency.
//
// Usage:
//   node scripts/node-atomicity-test.mjs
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

function authedRequest(url, method, body) {
  return new Request(url, {
    method,
    headers: { Authorization: `Bearer ${SECRET}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

function makeDb() {
  const db = {
    messages: [],
    // Race hooks, set by a test before the request under test:
    hideKeyOnce: null, // next SELECT by this idempotency key returns null once
    failInsertOnce: false, // next messages INSERT throws a UNIQUE error
    onBeforeUpdate: null, // fn(token) run inside UPDATE before the predicate
    prepare(sql) {
      const stmt = {
        _sql: sql,
        _args: [],
        bind(...args) {
          stmt._args = args;
          return stmt;
        },
        first: async () => dbFirst(sql, stmt._args),
        all: async () => ({ results: [] }),
        run: async () => dbRun(sql, stmt._args),
      };
      return stmt;
    },
  };

  function findByKey(key) {
    return db.messages.find((m) => m.idempotency_key === key) || null;
  }
  function findByToken(token) {
    return db.messages.find((m) => m.token === token) || null;
  }

  function dbFirst(sql, args) {
    if (sql.includes('FROM settings')) {
      const values = {
        kill_switch: 'off',
        default_include_repeat_same_signal: '0',
        default_include_repeat_different_signal: '1',
      };
      const value = values[args[0]];
      return value === undefined ? null : { key: args[0], value };
    }
    if (sql.includes('FROM messages WHERE idempotency_key')) {
      if (db.hideKeyOnce !== null && db.hideKeyOnce === args[0]) {
        db.hideKeyOnce = null; // hide it once, then behave normally
        return null;
      }
      return findByKey(args[0]);
    }
    if (sql.includes('FROM messages WHERE token')) return findByToken(args[0]);
    if (sql.includes('FROM batch_settings')) return null;
    return null;
  }

  function dbRun(sql, args) {
    if (sql.startsWith('INSERT INTO messages')) {
      if (db.failInsertOnce) {
        db.failInsertOnce = false;
        throw new Error('UNIQUE constraint failed: messages.idempotency_key');
      }
      const [
        id, token, recipient, sending_account, batch, message_ref, idempotency_key,
        include_same, include_different, level, expires_at, created_at,
      ] = args;
      db.messages.push({
        id, token, recipient, sending_account, batch, message_ref, idempotency_key,
        state: 'registered',
        include_repeat_same_signal: include_same,
        include_repeat_different_signal: include_different,
        repeat_setting_level: level,
        expires_at, created_at,
        gmail_message_id: null, sent_at: null,
        failure_reason: null, superseded_at: null, superseded_reason: null,
      });
      return { meta: { changes: 1 } };
    }
    if (sql.startsWith('UPDATE messages SET state')) {
      const token = args[args.length - 1];
      if (db.onBeforeUpdate) {
        const hook = db.onBeforeUpdate;
        db.onBeforeUpdate = null;
        hook(token);
      }
      const row = findByToken(token);
      if (!row) return { meta: { changes: 0 } };
      const inList = sql.match(/state IN \(([^)]*)\)/);
      const allowed = inList
        ? [...inList[1].matchAll(/'([^']+)'/g)].map((m) => m[1])
        : [];
      if (!allowed.includes(row.state)) return { meta: { changes: 0 } };
      if (sql.includes("SET state = 'sent'")) {
        row.state = 'sent';
        row.gmail_message_id = args[0];
        row.sent_at = args[1];
      } else if (sql.includes('SET state = ?')) {
        row.state = args[0];
        row.failure_reason = args[1];
      } else if (sql.includes("SET state = 'superseded'")) {
        row.state = 'superseded';
        row.superseded_at = args[0];
        row.superseded_reason = args[1];
      }
      return { meta: { changes: 1 } };
    }
    return { meta: { changes: 0 } };
  }

  return db;
}

function envFor(db) {
  return { DB: db, TRACKER_API_SECRET: SECRET, SIGNING_SECRET: SIGNING, RETENTION_DAYS: '90' };
}

async function register(env, key, recipient = 'recipient@example.com') {
  const res = await worker.fetch(
    authedRequest('http://localhost/api/messages', 'POST', {
      sending_account: 'sender@example.com',
      recipient,
      message_ref: key,
    }),
    env,
  );
  return { status: res.status, body: await res.json().catch(() => null) };
}

async function markSent(env, token, gmailId) {
  const res = await worker.fetch(
    authedRequest(`http://localhost/api/messages/${token}/sent`, 'POST', {
      gmail_message_id: gmailId,
    }),
    env,
  );
  return { status: res.status, body: await res.json().catch(() => null) };
}

async function markState(env, token, target, body = {}) {
  const res = await worker.fetch(
    authedRequest(`http://localhost/api/messages/${token}/${target}`, 'POST', body),
    env,
  );
  return { status: res.status, body: await res.json().catch(() => null) };
}

// --- Finding 3: conditional UPDATE, sequential behaviour is unchanged ---

{
  const db = makeDb();
  const env = envFor(db);
  const reg = await register(env, 'atomic-seq-1');
  check('setup: register succeeds (201)', reg.status === 201, `got ${reg.status}`);
  const token = reg.body.token;
  const sent = await markSent(env, token, 'gmail-seq-1');
  check(
    'mark-sent from registered applies (200, state sent)',
    sent.status === 200 && sent.body.state === 'sent' && sent.body.gmail_message_id === 'gmail-seq-1',
    `got ${sent.status} ${JSON.stringify(sent.body)}`,
  );
  const again = await markSent(env, token, 'gmail-seq-1');
  check(
    'repeat mark-sent with the same Gmail ID is idempotent (200, idempotent)',
    again.status === 200 && again.body.idempotent === true,
    `got ${again.status} ${JSON.stringify(again.body)}`,
  );
  const conflict = await markSent(env, token, 'gmail-other');
  check(
    'repeat mark-sent with a different Gmail ID is a conflict (409)',
    conflict.status === 409,
    `got ${conflict.status}`,
  );
  const row = db.messages.find((m) => m.token === token);
  check(
    'conflicting confirmation did not overwrite the stored Gmail ID',
    row.gmail_message_id === 'gmail-seq-1',
    `stored ${row.gmail_message_id}`,
  );
}

{
  // Mark-sent from 'retrying' is allowed by the transition rules.
  const db = makeDb();
  const env = envFor(db);
  const reg = await register(env, 'atomic-seq-2');
  const token = reg.body.token;
  const failed = await markState(env, token, 'failed', { reason: 'temporary', retrying: true });
  check(
    'mark-failed with retrying moves registered to retrying (200)',
    failed.status === 200 && failed.body.state === 'retrying',
    `got ${failed.status} ${JSON.stringify(failed.body)}`,
  );
  const sent = await markSent(env, token, 'gmail-seq-2');
  check(
    'mark-sent from retrying applies (200)',
    sent.status === 200 && sent.body.state === 'sent',
    `got ${sent.status} ${JSON.stringify(sent.body)}`,
  );
}

{
  // Supersede is terminal in the other direction: sent cannot be superseded.
  const db = makeDb();
  const env = envFor(db);
  const reg = await register(env, 'atomic-seq-3');
  const token = reg.body.token;
  await markSent(env, token, 'gmail-seq-3');
  const sup = await markState(env, token, 'superseded', { reason: 'no longer needed' });
  check('supersede of a sent record is rejected (409)', sup.status === 409, `got ${sup.status}`);
  const row = db.messages.find((m) => m.token === token);
  check('sent record stays sent after a rejected supersede', row.state === 'sent', `state ${row.state}`);
}

// --- Finding 3: the race — a concurrent mark-sent must not overwrite ---

{
  const db = makeDb();
  const env = envFor(db);
  const reg = await register(env, 'atomic-race-1');
  const token = reg.body.token;
  // Simulate the interleaving: between this call's SELECT and its
  // UPDATE, another confirmation lands with a different Gmail ID.
  db.onBeforeUpdate = (t) => {
    const row = db.messages.find((m) => m.token === t);
    row.state = 'sent';
    row.gmail_message_id = 'gmail-race-winner';
    row.sent_at = '2026-12-01T00:00:00.000Z';
  };
  const loser = await markSent(env, token, 'gmail-race-loser');
  check(
    'concurrent mark-sent loser gets 409 (not a silent overwrite)',
    loser.status === 409,
    `got ${loser.status} ${JSON.stringify(loser.body)}`,
  );
  const row = db.messages.find((m) => m.token === token);
  check(
    'first (winning) Gmail ID is preserved after the race',
    row.gmail_message_id === 'gmail-race-winner',
    `stored ${row.gmail_message_id}`,
  );
}

{
  // Same race, but the concurrent confirmation used the SAME Gmail ID:
  // the loser must get the idempotent 200, not a 409.
  const db = makeDb();
  const env = envFor(db);
  const reg = await register(env, 'atomic-race-2');
  const token = reg.body.token;
  db.onBeforeUpdate = (t) => {
    const row = db.messages.find((m) => m.token === t);
    row.state = 'sent';
    row.gmail_message_id = 'gmail-same';
    row.sent_at = '2026-12-01T00:00:00.000Z';
  };
  const loser = await markSent(env, token, 'gmail-same');
  check(
    'concurrent mark-sent with the same Gmail ID is idempotent (200)',
    loser.status === 200 && loser.body.idempotent === true,
    `got ${loser.status} ${JSON.stringify(loser.body)}`,
  );
}

// --- Finding 5: UNIQUE-constraint catch on duplicate registration ---
// The Worker's idempotency key is sha256("sender|recipient|batch|message_ref").

import { createHash } from 'node:crypto';
function idempotencyKeyFor(messageRef) {
  return createHash('sha256')
    .update(`sender@example.com|recipient@example.com||${messageRef}`)
    .digest('hex');
}

{
  const db = makeDb();
  const env = envFor(db);
  // The raced row exists in the table, but the first SELECT misses it
  // (the race window) and the INSERT then violates the UNIQUE key.
  db.messages.push({
    id: 'raced-1', token: 'token-raced-1', recipient: 'recipient@example.com',
    sending_account: 'sender@example.com', batch: null, message_ref: 'atomic-dup-1',
    idempotency_key: idempotencyKeyFor('atomic-dup-1'), state: 'registered',
    include_repeat_same_signal: 0, include_repeat_different_signal: 1,
    repeat_setting_level: 'global', expires_at: '2027-03-01T00:00:00.000Z',
    created_at: '2026-12-01T00:00:00.000Z',
    gmail_message_id: null, sent_at: null, failure_reason: null,
    superseded_at: null, superseded_reason: null,
  });
  db.hideKeyOnce = idempotencyKeyFor('atomic-dup-1');
  db.failInsertOnce = true;
  const dup = await register(env, 'atomic-dup-1');
  check(
    'concurrent duplicate registration returns the existing record (200, duplicate) instead of 500',
    dup.status === 200 && dup.body.duplicate === true && dup.body.token === 'token-raced-1',
    `got ${dup.status} ${JSON.stringify(dup.body)}`,
  );
  check(
    'no second row was created by the raced registration',
    db.messages.filter((m) => m.idempotency_key === idempotencyKeyFor('atomic-dup-1')).length === 1,
    `rows ${db.messages.filter((m) => m.idempotency_key === idempotencyKeyFor('atomic-dup-1')).length}`,
  );
}

{
  // Same race, but the raced row is already sent: the catch path must
  // return the 409 duplicate response, not a 200 with a pixel URL.
  const db = makeDb();
  const env = envFor(db);
  db.messages.push({
    id: 'raced-2', token: 'token-raced-2', recipient: 'recipient@example.com',
    sending_account: 'sender@example.com', batch: null, message_ref: 'atomic-dup-2',
    idempotency_key: idempotencyKeyFor('atomic-dup-2'), state: 'sent',
    include_repeat_same_signal: 0, include_repeat_different_signal: 1,
    repeat_setting_level: 'global', expires_at: '2027-03-01T00:00:00.000Z',
    created_at: '2026-12-01T00:00:00.000Z',
    gmail_message_id: 'gmail-raced-2', sent_at: '2026-12-01T00:00:00.000Z',
    failure_reason: null, superseded_at: null, superseded_reason: null,
  });
  db.hideKeyOnce = idempotencyKeyFor('atomic-dup-2');
  db.failInsertOnce = true;
  const dup = await register(env, 'atomic-dup-2');
  check(
    'raced duplicate of a sent record returns 409 (not 200/500)',
    dup.status === 409 && dup.body.blocked === true && dup.body.gmail_message_id === 'gmail-raced-2',
    `got ${dup.status} ${JSON.stringify(dup.body)}`,
  );
}

{
  // Same race, raced row superseded: also 409 (Finding 1, via the
  // shared duplicate path).
  const db = makeDb();
  const env = envFor(db);
  db.messages.push({
    id: 'raced-3', token: 'token-raced-3', recipient: 'recipient@example.com',
    sending_account: 'sender@example.com', batch: null, message_ref: 'atomic-dup-3',
    idempotency_key: idempotencyKeyFor('atomic-dup-3'), state: 'superseded',
    include_repeat_same_signal: 0, include_repeat_different_signal: 1,
    repeat_setting_level: 'global', expires_at: '2027-03-01T00:00:00.000Z',
    created_at: '2026-12-01T00:00:00.000Z',
    gmail_message_id: null, sent_at: null, failure_reason: null,
    superseded_at: '2026-12-01T00:00:00.000Z', superseded_reason: 'rolled back',
  });
  db.hideKeyOnce = idempotencyKeyFor('atomic-dup-3');
  db.failInsertOnce = true;
  const dup = await register(env, 'atomic-dup-3');
  check(
    'raced duplicate of a superseded record returns 409 (not 200/500)',
    dup.status === 409 && dup.body.blocked === true && dup.body.superseded_reason === 'rolled back',
    `got ${dup.status} ${JSON.stringify(dup.body)}`,
  );
}

if (failures > 0) {
  console.log(`FAILURES: ${failures}`);
  process.exit(1);
}
console.log('ALL PASS');
