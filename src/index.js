/**
 * DIY email tracking pixel — Cloudflare Worker.
 *
 * What it does
 * ------------
 * Serves a unique 1x1 transparent GIF per tracked email and records each
 * request for that image as an OBSERVED IMAGE REQUEST against a message
 * token. It never reports "opens" or "reads": a request may come from a
 * mail app, an image proxy (e.g. Gmail's), Apple Mail Privacy Protection,
 * a preview pane or a security scanner, and caching may hide repeat views.
 * Reports therefore say "image request observed at [time] for this message
 * token" and classify requests as "automatic" or "unknown" — never as a
 * human open.
 *
 * Repeat views (design document Section 4.6)
 * -------------------------------------------
 * A message can be viewed more than once, or on more than one device. Each
 * later view that actually reaches the Worker is another observed request
 * against the same token. Whether those repeat requests appear in a report
 * is configurable, as TWO independent include/exclude choices:
 *
 *   include_repeat_same_signal      — repeats whose request signal matches
 *                                     an earlier request for the same token
 *   include_repeat_different_signal — repeats whose signal differs from
 *                                     every earlier request for the token
 *
 * The two choices produce four modes:
 *   first-only              (exclude, exclude) — headline receipt only
 *   all                     (include, include) — every observed request
 *   different-signal-only   (exclude, include) — first request plus
 *                             different-signal repeats, labelled only as
 *                             "additional request with a different
 *                             app/device signal"  [GLOBAL DEFAULT]
 *   same-signal-only        (include, exclude) — first request plus
 *                             same-signal repeats (not recommended)
 *
 * The setting is resolved at registration, most specific wins:
 * global default -> batch setting -> per-message setting. The reporting
 * endpoints also accept the same two choices as an explicit report-time
 * override, and every report states the mode and level that produced it.
 *
 * This is a REPORTING filter, not a logging switch: every observed
 * request is still logged to D1 in full until the token expires, so a
 * report can be re-run in another mode without losing the events. The
 * kill switch is the only control that stops logging itself.
 *
 * Request signal: the signal for one observed request is a hash of the
 * normalised user-agent plus the country and network (ASN) Cloudflare
 * reports for the request. The first observed request for a token
 * establishes the baseline signal; a later request is "same-signal" if
 * its signal matches any earlier request for that token, and
 * "different-signal" if it differs from all of them.
 *
 * HARD LIMIT (stated in every report): a different signal is only a
 * clue — it could be a second device, a different app on the same
 * device, a proxy change, or a forwarded copy, and those cannot be told
 * apart. No repeat is ever reported as a proven second device, second
 * person, or forwarded viewer. A request routed through the same proxy
 * may show the same signal despite a different device, and a cached
 * repeat may record nothing at all. No raw IP addresses are stored.
 *
 * Storage: Cloudflare D1 ONLY. KV is not used anywhere (its eventual
 * consistency could hide a just-registered token, a send state or the
 * kill switch in some locations).
 *
 * Routes
 * -------
 *   GET  /p/:token.gif                  Public. Verifies the token, logs an
 *                                        observed request (unless the token
 *                                        is expired/invalid or the kill
 *                                        switch is on) and ALWAYS returns
 *                                        the 1x1 GIF — even if logging fails.
 *   POST /api/messages                  Auth. Register a message; server-side
 *                                        token generation; idempotent.
 *                                        Optional body fields
 *                                        include_repeat_same_signal /
 *                                        include_repeat_different_signal
 *                                        (booleans); omitted = batch setting,
 *                                        else the global default.
 *   POST /api/messages/:token/sent      Auth. Record Gmail message ID + time.
 *   POST /api/messages/:token/failed    Auth. Record a failed send attempt.
 *   POST /api/messages/:token/superseded Auth. Mark a record superseded
 *                                        (rollback): allowed from
 *                                        registered / failed / retrying
 *                                        only; sent and superseded are
 *                                        terminal (409). Returns the
 *                                        superseded_at timestamp.
 *   GET  /api/reports/token/:token      Auth. Per-token report. Optional
 *                                        query params include_same /
 *                                        include_different (both required
 *                                        for a report-time override).
 *   GET  /api/reports/batch/:batch      Auth. Per-batch report (same
 *                                        override query params).
 *   GET  /api/reports/recipient?address=...  Auth. Tokens for an address
 *                                        (same override query params).
 *   GET/POST /api/batches/:batch/settings  Auth. Batch repeat-view setting.
 *   DELETE /api/batches/:batch/settings    Auth. Clear a batch setting.
 *   POST /api/kill-switch               Auth. Enable/disable logging.
 *   GET  /api/kill-switch               Auth. Current kill-switch state.
 *   GET  /api/settings                  Auth. Current settings (kill switch
 *                                        state + global repeat defaults).
 *   POST /api/settings                  Auth. Set the global repeat-view
 *                                        defaults (the two booleans).
 *   GET  /healthz                       Public liveness probe (no data).
 *
 * Scheduled: a daily cron trigger runs the expiry job — tokens past their
 * expiry date have their send record, recipient link and observed-request
 * events deleted.
 *
 * Secrets (set with `wrangler secret put`, NEVER in code or docs):
 *   TRACKER_API_SECRET — Bearer token for the authenticated API routes.
 *   SIGNING_SECRET     — HMAC key used to sign tracking tokens.
 *
 * Env vars (wrangler.toml [vars]):
 *   RETENTION_DAYS — token lifetime in days (default 90).
 */

// 1x1 transparent GIF (43 bytes).
const GIF_BYTES = Uint8Array.from(atob('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'), (c) => c.charCodeAt(0));

// User-agent fragments that clearly indicate an automatic load (image
// proxy, privacy service or security scanner). Anything else is "unknown"
// — never "human".
const AUTOMATIC_UA_PATTERNS = [
  /googleimageproxy/i,
  /yahoo/i, // Yahoo mail proxy
  /mimecast/i,
  /proofpoint/i,
  /barracuda/i,
  /trend micro/i,
  /sophos/i,
  /symantec/i,
  /mcafee/i,
  /fireeye/i,
  /zscaler/i,
  /microsoft office/i,
  /ms-office/i,
  /slackbot/i,
  /facebookexternalhit/i,
  /twitterbot/i,
  /bingbot/i,
  /msnbot/i,
  /outlook/i, // Outlook safe-links / prefetch renderers
];

function classifyRequest(userAgent) {
  if (!userAgent) return 'unknown';
  return AUTOMATIC_UA_PATTERNS.some((re) => re.test(userAgent)) ? 'automatic' : 'unknown';
}

function gifResponse() {
  return new Response(GIF_BYTES, {
    status: 200,
    headers: {
      'Content-Type': 'image/gif',
      // Discourage caching, but a client/proxy may still cache: a missing
      // request never proves the email was not viewed.
      'Cache-Control': 'no-store, no-cache, must-revalidate, max-age=0',
      Pragma: 'no-cache',
      Expires: '0',
    },
  });
}

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function errorResponse(status, message) {
  return jsonResponse({ error: message }, status);
}

// Constant-time string comparison (avoids leaking the secret via timing).
function safeEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

async function hmacHex(secret, data) {
  const key = await crypto.subtle.importKey(
    'raw',
    new TextEncoder().encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign'],
  );
  const sig = await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(data));
  return [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

async function sha256Hex(data) {
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(data));
  return [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

function randomHex(bytes) {
  const buf = new Uint8Array(bytes);
  crypto.getRandomValues(buf);
  return [...buf].map((b) => b.toString(16).padStart(2, '0')).join('');
}

// Token format: <128-bit random hex>.<first 32 hex chars of HMAC(secret, rand)>
async function makeToken(signingSecret) {
  const rand = randomHex(16);
  const sig = await hmacHex(signingSecret, rand);
  return `${rand}.${sig.slice(0, 32)}`;
}

async function verifyToken(signingSecret, token) {
  if (typeof token !== 'string') return false;
  const parts = token.split('.');
  if (parts.length !== 2 || parts[0].length !== 32 || parts[1].length !== 32) return false;
  if (!/^[0-9a-f]+$/.test(parts[0]) || !/^[0-9a-f]+$/.test(parts[1])) return false;
  const expected = (await hmacHex(signingSecret, parts[0])).slice(0, 32);
  return safeEqual(expected, parts[1]);
}

function requireAuth(request, env) {
  const header = request.headers.get('Authorization') || '';
  if (!header.startsWith('Bearer ')) return false;
  const presented = header.slice('Bearer '.length).trim();
  return !!env.TRACKER_API_SECRET && safeEqual(presented, env.TRACKER_API_SECRET);
}

function retentionDays(env) {
  const n = parseInt(env.RETENTION_DAYS || '90', 10);
  return Number.isFinite(n) && n > 0 ? n : 90;
}

function isoNow() {
  return new Date().toISOString();
}

async function getKillSwitch(env) {
  const row = await env.DB.prepare("SELECT value FROM settings WHERE key = 'kill_switch'").first();
  return row && row.value === 'on';
}

// ---------------------------------------------------------------------------
// Request signal (Section 4.6)
// ---------------------------------------------------------------------------
// The signal for one observed request is a hash of the normalised
// user-agent plus the country and network (ASN) Cloudflare reports for
// the request. It is a comparison key only: it never identifies a device
// or a person, and a proxy can make different devices share one signal
// (or one device show different signals). No raw IP address is stored;
// only this hash is kept, in events.signal.
function normalizeUserAgent(ua) {
  return (ua || '').toLowerCase().replace(/\s+/g, ' ').trim().slice(0, 512);
}

async function computeSignal(userAgent, country, asn) {
  return (await sha256Hex(`${normalizeUserAgent(userAgent)}|${country || ''}|${asn || ''}`)).slice(0, 16);
}

// Events stored before the v9 signal_relation column existed have no
// stored relation; reports treat them as 'unknown' (see the migration
// note in schema.sql). Nothing is deployed yet, so this affects local
// test databases only.
function relationOfStoredEvent(e) {
  return e.signal_relation || 'unknown';
}

// Annotate one event row returned by a report query with its signal
// relation and label. The relation was computed and stored when the
// event was logged (v9, Finding 4); it is read here, never derived by
// scanning earlier events.
function annotateStoredEvent(e) {
  const relation = relationOfStoredEvent(e);
  return {
    observed_at: e.observed_at,
    classification: e.classification,
    user_agent: e.user_agent,
    country: e.country,
    signal_relation: relation,
    label: labelForRelation(relation),
  };
}

// ---------------------------------------------------------------------------
// Repeat-view setting (Section 4.6): two independent booleans.
// ---------------------------------------------------------------------------
function modeName(includeSame, includeDifferent) {
  if (includeSame && includeDifferent) return 'all';
  if (includeSame) return 'same-signal-only';
  if (includeDifferent) return 'different-signal-only';
  return 'first-only';
}

// Global default, from the settings table. Defaults (when a row is
// missing) are the confirmed default: different-signal repeats only
// (include_same = false, include_different = true).
async function getGlobalRepeatSetting(env) {
  const rows = await env.DB.prepare(
    "SELECT key, value FROM settings WHERE key IN ('default_include_repeat_same_signal', 'default_include_repeat_different_signal')",
  ).all();
  const map = {};
  for (const r of rows.results || []) map[r.key] = r.value;
  return {
    include_same_signal: map['default_include_repeat_same_signal'] === '1',
    include_different_signal: map['default_include_repeat_different_signal'] !== '0',
  };
}

// Batch setting, if one was stored for this batch (null = none).
async function getBatchRepeatSetting(env, batch) {
  if (!batch) return null;
  const row = await env.DB.prepare('SELECT * FROM batch_settings WHERE batch = ?').bind(batch).first();
  if (!row) return null;
  return {
    include_same_signal: row.include_repeat_same_signal === 1,
    include_different_signal: row.include_repeat_different_signal === 1,
  };
}

// Resolve the two choices for a new registration, most specific wins,
// per choice: per-message field -> batch setting -> global default.
// Returns the resolved booleans, the mode name, the most specific level
// used, and the level that supplied each choice.
async function resolveRepeatSetting(env, body, batchName) {
  const global = await getGlobalRepeatSetting(env);
  const batch = await getBatchRepeatSetting(env, batchName);
  const out = {};
  const levels = {};
  for (const [field, key] of [
    ['include_repeat_same_signal', 'same_signal'],
    ['include_repeat_different_signal', 'different_signal'],
  ]) {
    if (body[field] !== undefined && body[field] !== null) {
      out[key] = body[field] === true;
      levels[key] = 'message';
    } else if (batch) {
      // Batch/global settings carry the short keys include_same_signal /
      // include_different_signal (see getBatchRepeatSetting /
      // getGlobalRepeatSetting), not the full registration field names.
      out[key] = batch['include_' + key];
      levels[key] = 'batch';
    } else {
      out[key] = global['include_' + key];
      levels[key] = 'global';
    }
  }
  const level =
    levels.same_signal === 'message' || levels.different_signal === 'message'
      ? 'message'
      : levels.same_signal === 'batch' || levels.different_signal === 'batch'
        ? 'batch'
        : 'global';
  return {
    include_same_signal: out.same_signal,
    include_different_signal: out.different_signal,
    mode: modeName(out.same_signal, out.different_signal),
    level,
    levels,
  };
}

function repeatSettingResponse(setting) {
  return {
    include_same_signal: setting.include_same_signal,
    include_different_signal: setting.include_different_signal,
    mode: setting.mode,
    level: setting.level,
    levels: setting.levels,
  };
}

async function getMessage(env, token) {
  return env.DB.prepare('SELECT * FROM messages WHERE token = ?').bind(token).first();
}

async function readJson(request) {
  try {
    return await request.json();
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------
// Pixel route
// ---------------------------------------------------------------------------
async function handlePixel(request, env, token) {
  // The GIF is ALWAYS returned, even for invalid tokens, expired tokens,
  // a kill switch that is on, or a logging failure.
  try {
    if (!env.SIGNING_SECRET) {
      console.error('SIGNING_SECRET is not set; refusing to log any pixel request');
      return gifResponse();
    }
    if (!(await verifyToken(env.SIGNING_SECRET, token))) return gifResponse();

    const msg = await getMessage(env, token);
    if (!msg) return gifResponse();
    if (msg.expires_at <= isoNow()) return gifResponse(); // expired: no logging
    if (await getKillSwitch(env)) return gifResponse(); // kill switch on: no logging

    // Best-effort logging: a logging failure must never break the image.
    try {
      const ua = request.headers.get('User-Agent') || '';
      const country = request.cf ? request.cf.country || null : null;
      const asn = request.cf && request.cf.asn ? String(request.cf.asn) : null;
      const signal = await computeSignal(ua, country, asn);
      // v9 (Finding 4): the event's signal relation is computed and
      // stored at insert time, so reports can page events with SQL
      // LIMIT/OFFSET instead of loading the whole list and deriving
      // relations in memory. The INSERT ... SELECT form evaluates the
      // relation against the rows already stored, in the same single
      // statement, so two concurrent requests for one token cannot
      // both record themselves as the first request.
      await env.DB.prepare(
        `INSERT INTO events (token, observed_at, user_agent, country, signal, signal_relation, classification)
         SELECT ?, ?, ?, ?, ?,
           CASE
             WHEN (SELECT COUNT(*) FROM events WHERE token = ?) = 0 THEN 'first'
             WHEN EXISTS (SELECT 1 FROM events WHERE token = ? AND signal = ?) THEN 'same'
             ELSE 'different'
           END,
           ?`,
      )
        .bind(token, isoNow(), ua.slice(0, 512), country, signal, token, token, signal, classifyRequest(ua))
        .run();
    } catch (e) {
      console.error('Failed to log observed request for token; still serving image:', e);
    }
  } catch (e) {
    console.error('Pixel handler error; still serving image:', e);
  }
  return gifResponse();
}

// ---------------------------------------------------------------------------
// Registration API
// ---------------------------------------------------------------------------
// Response for a duplicate registration (same idempotency key).
// Records that will never be sent again — sent or superseded — are
// blocked with 409 and return the stored details so the caller can
// recover the original send (or supersede) instead of overwriting
// them locally. v9 (Finding 1): superseded was missing from this
// block and fell through to a 200 with a fresh pixel URL. Other
// states return the existing token + pixel URL (200, duplicate).
function duplicateRegistrationResponse(existing, request) {
  // Fix (Finding 3): an already-sent record must never produce a
  // second send-ready result. v9 extends the same block to
  // superseded records, which are equally terminal.
  if (existing.state === 'sent' || existing.state === 'superseded') {
    return jsonResponse(
      {
        error:
          existing.state === 'sent'
            ? 'Message already sent; duplicate registration blocked'
            : 'Message superseded; duplicate registration blocked',
        token: existing.token,
        state: existing.state,
        gmail_message_id: existing.gmail_message_id,
        sent_at: existing.sent_at,
        superseded_at: existing.superseded_at,
        superseded_reason: existing.superseded_reason,
        duplicate: true,
        blocked: true,
      },
      409,
    );
  }
  return jsonResponse(
    {
      token: existing.token,
      pixel_url: pixelUrl(request, existing.token),
      state: existing.state,
      repeat_setting: repeatSettingResponse({
        include_same_signal: existing.include_repeat_same_signal === 1,
        include_different_signal: existing.include_repeat_different_signal === 1,
        mode: modeName(
          existing.include_repeat_same_signal === 1,
          existing.include_repeat_different_signal === 1,
        ),
        level: existing.repeat_setting_level || 'global',
        levels: null,
      }),
      duplicate: true,
    },
    200,
  );
}

async function handleRegister(request, env) {
  const body = await readJson(request);
  if (!body) return errorResponse(400, 'Request body must be valid JSON');
  const { sending_account, recipient, batch, message_ref } = body;
  if (!sending_account || typeof sending_account !== 'string') {
    return errorResponse(400, 'sending_account is required');
  }
  if (!recipient || typeof recipient !== 'string' || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(recipient)) {
    return errorResponse(400, 'recipient must be a valid email address');
  }
  if (!message_ref || typeof message_ref !== 'string') {
    return errorResponse(400, 'message_ref is required');
  }
  const batchName = batch && typeof batch === 'string' ? batch : null;

  // Per-message repeat-view choices (Section 4.6). Each field is an
  // independent boolean. A field that is omitted (or null) falls back to
  // the batch setting, then the global default, per choice. A value that
  // is present but not a boolean is rejected, never silently replaced.
  // The old single-field name `repeat_mode` is not accepted any more.
  if (body.repeat_mode !== undefined) {
    return errorResponse(
      400,
      'repeat_mode was replaced by include_repeat_same_signal and include_repeat_different_signal (see Section 4.6)',
    );
  }
  for (const field of ['include_repeat_same_signal', 'include_repeat_different_signal']) {
    if (body[field] !== undefined && body[field] !== null && typeof body[field] !== 'boolean') {
      return errorResponse(400, `${field} must be a boolean`);
    }
  }
  const setting = await resolveRepeatSetting(env, body, batchName);

  const idempotencyKey = await sha256Hex(
    `${sending_account}|${recipient}|${batchName || ''}|${message_ref}`,
  );

  // Duplicate protection: same intended message returns the existing record.
  const existing = await env.DB.prepare(
    'SELECT * FROM messages WHERE idempotency_key = ?',
  )
    .bind(idempotencyKey)
    .first();
  if (existing) {
    return duplicateRegistrationResponse(existing, request);
  }

  if (!env.SIGNING_SECRET) {
    console.error('SIGNING_SECRET is not set; cannot register a message');
    return errorResponse(500, 'Tracker is not configured (signing secret missing)');
  }
  const token = await makeToken(env.SIGNING_SECRET);
  const id = randomHex(16);
  const now = isoNow();
  const expiresAt = new Date(Date.now() + retentionDays(env) * 24 * 60 * 60 * 1000).toISOString();

  try {
    await env.DB.prepare(
      `INSERT INTO messages
       (id, token, recipient, sending_account, batch, message_ref, idempotency_key, state,
        include_repeat_same_signal, include_repeat_different_signal, repeat_setting_level,
        expires_at, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, 'registered', ?, ?, ?, ?, ?)`,
    )
      .bind(
        id,
        token,
        recipient,
        sending_account,
        batchName,
        message_ref,
        idempotencyKey,
        setting.include_same_signal ? 1 : 0,
        setting.include_different_signal ? 1 : 0,
        setting.level,
        expiresAt,
        now,
      )
      .run();
  } catch (e) {
    // v9 (Finding 5): a concurrent duplicate registration can pass
    // the SELECT above and then violate the UNIQUE constraint on
    // idempotency_key. Return the existing record instead of a 500,
    // exactly as the duplicate path does. Any other error is a real
    // failure and is rethrown to the router's 500 handling.
    if (/UNIQUE constraint failed/i.test(String((e && e.message) || e))) {
      const raced = await env.DB.prepare(
        'SELECT * FROM messages WHERE idempotency_key = ?',
      )
        .bind(idempotencyKey)
        .first();
      if (raced) return duplicateRegistrationResponse(raced, request);
    }
    throw e;
  }

  return jsonResponse(
    {
      token,
      pixel_url: pixelUrl(request, token),
      state: 'registered',
      repeat_setting: repeatSettingResponse(setting),
      expires_at: expiresAt,
      duplicate: false,
    },
    201,
  );
}

function pixelUrl(request, token) {
  return `${new URL(request.url).origin}/p/${token}.gif`;
}

// ---------------------------------------------------------------------------
// Send-state transitions
// ---------------------------------------------------------------------------
const SEND_TRANSITIONS = {
  sent: ['registered', 'retrying'],
  failed: ['registered', 'retrying', 'failed'],
  retrying: ['registered', 'failed'],
  // Audit M5: supersede is allowed only from records that will never
  // be sent. A 'sent' record is terminal and is rejected by the
  // generic check below (409); an already-'superseded' record is
  // answered by the idempotent branch in handleMarkState (200, v11
  // F-17), never by the generic check.
  superseded: ['registered', 'failed', 'retrying'],
};

async function handleMarkState(request, env, token, targetState) {
  const body = (await readJson(request)) || {};
  const msg = await getMessage(env, token);
  if (!msg) return errorResponse(404, 'No send record for this token');

  // Fix (Finding 4): repeating a successful mark-sent confirmation
  // is idempotent. The same Gmail message ID is accepted again (200)
  // so a caller whose first response was lost can recover; a
  // different Gmail message ID for an already-sent record is a
  // conflict and is rejected (409).
  if (targetState === 'sent' && msg.state === 'sent') {
    if (!body.gmail_message_id || typeof body.gmail_message_id !== 'string') {
      return errorResponse(400, 'gmail_message_id is required when marking a message sent');
    }
    if (body.gmail_message_id === msg.gmail_message_id) {
      return jsonResponse({
        token,
        state: msg.state,
        gmail_message_id: msg.gmail_message_id,
        sent_at: msg.sent_at,
        idempotent: true,
      });
    }
    return errorResponse(
      409,
      'Message already sent with a different Gmail message ID; conflicting confirmation rejected',
    );
  }

  // Fix (F-17, v11): repeating a successful supersede is idempotent,
  // exactly like repeating mark-sent with the same Gmail ID. The same
  // request is accepted again (200) so a caller whose first response
  // was lost can recover; the stored superseded_at is returned, never
  // a new timestamp. Superseding a SENT record is still a conflict —
  // it falls through to the generic check below, which rejects it.
  if (targetState === 'superseded' && msg.state === 'superseded') {
    return jsonResponse({
      token,
      state: msg.state,
      superseded_at: msg.superseded_at,
      superseded_reason: msg.superseded_reason,
      idempotent: true,
    });
  }

  // A retry of a message that actually went out is blocked, not sent again.
  if (targetState === 'retrying' && msg.state === 'sent') {
    return errorResponse(409, 'Message is already sent; a retry after success is blocked');
  }
  const allowed = SEND_TRANSITIONS[targetState] || [];
  if (!allowed.includes(msg.state)) {
    return errorResponse(
      409,
      `Cannot move send record from state "${msg.state}" to "${targetState}"`,
    );
  }

  if (targetState === 'sent') {
    if (!body.gmail_message_id || typeof body.gmail_message_id !== 'string') {
      return errorResponse(400, 'gmail_message_id is required when marking a message sent');
    }
    // v9 (Finding 3): the UPDATE is conditional on the record still
    // being in a state a send may come from. Two concurrent
    // confirmations with different Gmail IDs both used to pass the
    // SELECT above and both UPDATE, last writer winning. Now only
    // one UPDATE can apply (meta.changes === 1); the loser re-reads
    // and gets the idempotent-200 (same ID) or 409-conflict (different
    // ID) answer instead of silently overwriting the first.
    const res = await env.DB.prepare(
      "UPDATE messages SET state = 'sent', gmail_message_id = ?, sent_at = ? WHERE token = ? AND state IN ('registered', 'retrying')",
    )
      .bind(body.gmail_message_id, isoNow(), token)
      .run();
    if ((res.meta ? res.meta.changes : 0) === 0) {
      const now = await getMessage(env, token);
      if (now && now.state === 'sent') {
        if (now.gmail_message_id === body.gmail_message_id) {
          return jsonResponse({
            token,
            state: 'sent',
            gmail_message_id: now.gmail_message_id,
            sent_at: now.sent_at,
            idempotent: true,
          });
        }
        return errorResponse(
          409,
          'Message already sent with a different Gmail message ID; conflicting confirmation rejected',
        );
      }
      return errorResponse(
        409,
        `Cannot move send record from state "${now ? now.state : 'unknown'}" to "sent"`,
      );
    }
    const updated = await getMessage(env, token);
    return jsonResponse({ token, state: updated.state, gmail_message_id: updated.gmail_message_id });
  } else if (targetState === 'failed') {
    const next = body.retrying === true ? 'retrying' : 'failed';
    if (!SEND_TRANSITIONS[next].includes(msg.state)) {
      return errorResponse(409, `Cannot move send record from state "${msg.state}" to "${next}"`);
    }
    // Same conditional-UPDATE pattern as 'sent': only one of two
    // concurrent mark-failed calls can apply; the loser gets a 409
    // for the state the record is actually in now.
    const fromStates =
      next === 'retrying' ? "('registered', 'failed')" : "('registered', 'retrying', 'failed')";
    const res = await env.DB.prepare(
      `UPDATE messages SET state = ?, failure_reason = ? WHERE token = ? AND state IN ${fromStates}`,
    )
      .bind(next, typeof body.reason === 'string' ? body.reason.slice(0, 1000) : null, token)
      .run();
    if ((res.meta ? res.meta.changes : 0) === 0) {
      const now = await getMessage(env, token);
      return errorResponse(
        409,
        `Cannot move send record from state "${now ? now.state : 'unknown'}" to "${next}"`,
      );
    }
    return jsonResponse({ token, state: next });
  }

  if (targetState === 'superseded') {
    // Audit M5: supersede is a terminal state for records that will
    // never be sent (rollback). Allowed only from registered, failed
    // or retrying; a sent record is rejected above by the
    // SEND_TRANSITIONS check (409), and an already-superseded record
    // is answered by the idempotent branch above (200). Conditional
    // UPDATE as above (v9, Finding 3).
    const res = await env.DB.prepare(
      "UPDATE messages SET state = 'superseded', superseded_at = ?, superseded_reason = ? WHERE token = ? AND state IN ('registered', 'failed', 'retrying')",
    )
      .bind(isoNow(), typeof body.reason === 'string' ? body.reason.slice(0, 1000) : null, token)
      .run();
    if ((res.meta ? res.meta.changes : 0) === 0) {
      const now = await getMessage(env, token);
      // v11 (F-17): a concurrent supersede won the race — the record
      // is already superseded, so answer the idempotent 200 with the
      // stored timestamp instead of a 409.
      if (now && now.state === 'superseded') {
        return jsonResponse({
          token,
          state: 'superseded',
          superseded_at: now.superseded_at,
          superseded_reason: now.superseded_reason,
          idempotent: true,
        });
      }
      return errorResponse(
        409,
        `Cannot move send record from state "${now ? now.state : 'unknown'}" to "superseded"`,
      );
    }
    const updated = await getMessage(env, token);
    return jsonResponse({
      token,
      state: 'superseded',
      superseded_at: updated.superseded_at,
      superseded_reason: updated.superseded_reason,
    });
  }

  const updated = await getMessage(env, token);
  return jsonResponse({ token, state: updated.state, gmail_message_id: updated.gmail_message_id });
}

// ---------------------------------------------------------------------------
// Reporting (observed requests only — never "opens")
// ---------------------------------------------------------------------------
// Label for one observed request in a report. The wording never claims a
// second device, a second person or a forwarded viewer — a different
// signal is only a clue.
function labelForRelation(relation) {
  switch (relation) {
    case 'first':
      return 'first observed request';
    case 'same':
      return 'additional observed request (same app/device signal)';
    case 'different':
      return 'additional request with a different app/device signal';
    default:
      return 'additional observed request (signal unknown)';
  }
}

// (v9, Finding 4: the old annotateEvents derived each relation by
// scanning the full event list in memory. Relations are now stored at
// insert time and read with annotateStoredEvent above.)

// (v9, Finding 4: the old isReceiptEvent classified annotated events
// in JavaScript. The receipt/additional split is now done by the SQL
// CASE in receiptCaseSql, so this helper is gone.)

const REPORT_NOTE =
  'Observed image requests only. An observed request is not proof that a person opened or read the email; ' +
  'automatic loads (proxies, privacy services, scanners) are labelled automatic or unknown. ' +
  'A different signal is only a clue — it could be a second device, a different app, a proxy change, or a ' +
  'forwarded copy, and those cannot be told apart, so no repeat is ever reported as a proven second device, ' +
  'second person, or forwarded viewer. A cached repeat may record nothing at all. ' +
  'The repeat-view setting filters what this report shows; it never changes what is logged.';

// Pagination helpers (Findings 2 and 5).
// Event details: ?event_limit (default 500, max 1000) and
// ?event_offset (default 0). Message lists (batch / recipient):
// ?limit (default 25, max 100) and ?offset (default 0). Invalid
// values fall back to the defaults rather than failing the report.
function parseIntParam(request, name, fallback, max) {
  const raw = new URL(request.url).searchParams.get(name);
  if (raw === null) return fallback;
  const n = parseInt(raw, 10);
  // v9 (Finding 6): 0 is not a usable page size — it used to be
  // accepted, and paginationMeta then returned next_offset === offset,
  // so a client following next_offset looped on the same empty page
  // forever. 0 now falls back to the default, like any other invalid
  // value. (offset 0 is unaffected: its fallback is 0 anyway.)
  if (!Number.isFinite(n) || n <= 0) return fallback;
  return Math.min(n, max);
}
function parseEventPagination(request) {
  if (!request) return { limit: 500, offset: 0 };
  return {
    limit: parseIntParam(request, 'event_limit', 500, 1000),
    offset: parseIntParam(request, 'event_offset', 0, Number.MAX_SAFE_INTEGER),
  };
}
function parseListPagination(request) {
  return {
    limit: parseIntParam(request, 'limit', 25, 100),
    offset: parseIntParam(request, 'offset', 0, Number.MAX_SAFE_INTEGER),
  };
}
function paginationMeta(pagination, total) {
  const returned = Math.max(0, Math.min(pagination.limit, total - pagination.offset));
  const hasMore = pagination.offset + returned < total;
  return {
    limit: pagination.limit,
    offset: pagination.offset,
    total,
    returned,
    truncated: hasMore || pagination.offset > 0,
    has_more: hasMore,
    next_offset: hasMore ? pagination.offset + returned : null,
  };
}

// Build a report object from a message, its paged event lists and
// its complete totals. Totals (observed_request_count, receipt_count)
// are always calculated across all events, never across only the page
// returned. The detail arrays (events, receipt_events,
// additional_observed_requests) are the requested event page, and
// events_pagination discloses the page size, total and whether the
// detail list was truncated (Finding 5). v9 (Finding 4): the pages
// and totals now come from SQL (LIMIT/OFFSET + COUNT/GROUP BY) via
// eventBundlesForTokens — no full event list is ever loaded, so a
// token with thousands of observed requests no longer loads them all
// into memory to slice afterwards.
function buildReport(msg, pages, totals, override, eventPagination) {
  let setting;
  if (override) {
    setting = {
      include_same_signal: override.include_same_signal,
      include_different_signal: override.include_different_signal,
      mode: modeName(override.include_same_signal, override.include_different_signal),
      level: 'report-override',
      levels: { same_signal: 'report-override', different_signal: 'report-override' },
    };
  } else {
    const includeSame = msg.include_repeat_same_signal === 1;
    const includeDifferent = msg.include_repeat_different_signal === 1;
    setting = {
      include_same_signal: includeSame,
      include_different_signal: includeDifferent,
      mode: modeName(includeSame, includeDifferent),
      level: msg.repeat_setting_level || 'global',
      levels: null,
    };
  }
  // Receipt count from the per-relation totals (same rule as the SQL
  // CASE in receiptCaseSql): 'first' always counts; 'same' /
  // 'different' count when their choice is included; 'unknown' counts
  // only when both choices are included (mode 'all').
  const receiptCount =
    totals.counts.first +
    (setting.include_same_signal ? totals.counts.same : 0) +
    (setting.include_different_signal ? totals.counts.different : 0) +
    (setting.include_same_signal && setting.include_different_signal ? totals.counts.unknown : 0);
  const additionalCount = totals.total - receiptCount;
  const epMeta = paginationMeta(eventPagination, totals.total);
  return {
    token: msg.token,
    recipient: msg.recipient,
    sending_account: msg.sending_account,
    batch: msg.batch,
    message_ref: msg.message_ref,
    state: msg.state,
    gmail_message_id: msg.gmail_message_id,
    sent_at: msg.sent_at,
    superseded_at: msg.superseded_at,
    superseded_reason: msg.superseded_reason,
    expires_at: msg.expires_at,
    repeat_setting: repeatSettingResponse(setting),
    observed_request_count: totals.total,
    receipt_count: receiptCount,
    additional_observed_request_count: additionalCount,
    first_observed_at: totals.firstAt,
    last_observed_at: totals.lastAt,
    events_total: totals.total,
    events_pagination: epMeta,
    events_truncated: epMeta.truncated,
    receipt_events: pages.receiptEvents,
    receipt_events_total: receiptCount,
    additional_observed_requests: pages.additional,
    additional_observed_requests_total: additionalCount,
    events: pages.events,
    note: REPORT_NOTE,
  };
}

// SQL CASE for "does this event count as a receipt under the report's
// setting?" (v9, Finding 4). The four bound parameters are the
// report-time override choices (null = use the message's stored flags,
// 0/1 = override, uniform for the whole report). 'first' always
// counts; 'same' / 'different' count when their choice is included;
// 'unknown' — and rows with no stored relation (pre-v9 events) —
// count only when both choices are included (mode 'all').
function receiptCaseSql() {
  return `CASE
    WHEN e.signal_relation = 'first' THEN 1
    WHEN e.signal_relation = 'same' AND COALESCE(?, m.include_repeat_same_signal) = 1 THEN 1
    WHEN e.signal_relation = 'different' AND COALESCE(?, m.include_repeat_different_signal) = 1 THEN 1
    WHEN (e.signal_relation = 'unknown' OR e.signal_relation IS NULL)
      AND COALESCE(?, m.include_repeat_same_signal) = 1
      AND COALESCE(?, m.include_repeat_different_signal) = 1 THEN 1
    ELSE 0 END`;
}

// One query that returns the three event-detail pages for one or more
// tokens (v9, Finding 4): the events page, the receipts page and the
// additional page, each with its own LIMIT/OFFSET window. Window
// functions bound the rows SQLite returns — no full event list is
// ever loaded. Each returned row carries rn_all / rn_group /
// is_receipt so splitEventPages can divide it into the three lists.
// tokenFilterSql is 'e.token = ?' (token report) or an IN-subquery
// over the messages page (batch / recipient reports); filterBinds are
// its parameters, in order. Bind order for the whole query: the four
// override parameters, then filterBinds, then the six window bounds
// (offset+1, offset+limit, repeated for each list).
function eventPagesQuery(tokenFilterSql) {
  return `SELECT token, id, observed_at, user_agent, country, signal, signal_relation, classification, is_receipt, rn_all, rn_group
  FROM (
    SELECT i.*,
      ROW_NUMBER() OVER (PARTITION BY i.token ORDER BY i.observed_at ASC, i.id ASC) AS rn_all,
      ROW_NUMBER() OVER (PARTITION BY i.token, i.is_receipt ORDER BY i.observed_at ASC, i.id ASC) AS rn_group
    FROM (
      SELECT e.token, e.id, e.observed_at, e.user_agent, e.country, e.signal, e.signal_relation, e.classification,
        ${receiptCaseSql()} AS is_receipt
      FROM events e
      JOIN messages m ON m.token = e.token
      WHERE ${tokenFilterSql}
    ) i
  )
  WHERE (rn_all BETWEEN ? AND ?)
     OR (is_receipt = 1 AND rn_group BETWEEN ? AND ?)
     OR (is_receipt = 0 AND rn_group BETWEEN ? AND ?)
  ORDER BY token ASC, observed_at ASC, id ASC`;
}

// Split the rows from eventPagesQuery into the three detail lists.
// A row can qualify for more than one list (it is one event, shown in
// the events page and in exactly one of receipts/additional), so the
// split is by the row-number windows, not by filtering the rows.
function splitEventPages(rows, eventPagination) {
  const lo = eventPagination.offset + 1;
  const hi = eventPagination.offset + eventPagination.limit;
  const events = [];
  const receiptEvents = [];
  const additional = [];
  for (const r of rows) {
    const ev = annotateStoredEvent(r);
    if (r.rn_all >= lo && r.rn_all <= hi) events.push(ev);
    if (r.is_receipt === 1 && r.rn_group >= lo && r.rn_group <= hi) receiptEvents.push(ev);
    if (r.is_receipt === 0 && r.rn_group >= lo && r.rn_group <= hi) additional.push(ev);
  }
  return { events, receiptEvents, additional };
}

// Summarise GROUP BY rows (token, signal_relation, n, first_at,
// last_at) into complete totals. Rows with no stored relation count
// as 'unknown'.
function summarizeRelationCounts(groupRows) {
  const counts = { first: 0, same: 0, different: 0, unknown: 0 };
  let total = 0;
  let firstAt = null;
  let lastAt = null;
  for (const r of groupRows) {
    const key = r.signal_relation || 'unknown';
    if (key in counts) counts[key] += r.n;
    else counts.unknown += r.n;
    total += r.n;
    if (r.first_at && (firstAt === null || r.first_at < firstAt)) firstAt = r.first_at;
    if (r.last_at && (lastAt === null || r.last_at > lastAt)) lastAt = r.last_at;
  }
  return { counts, total, firstAt, lastAt };
}

function emptyTotals() {
  return { counts: { first: 0, same: 0, different: 0, unknown: 0 }, total: 0, firstAt: null, lastAt: null };
}

function emptyBundle() {
  return {
    pages: { events: [], receiptEvents: [], additional: [] },
    totals: emptyTotals(),
  };
}

// Fetch the paged event lists + complete totals for the tokens matched
// by tokenFilterSql, in two queries regardless of how many tokens
// there are (v9, Finding 4): one GROUP BY for the per-token totals,
// one window query for the three detail pages. Returns a Map from
// token to { pages, totals }; tokens with no events are absent and
// the caller substitutes emptyBundle().
async function eventBundlesForTokens(env, tokenFilterSql, filterBinds, override, eventPagination) {
  const ep = eventPagination || { limit: 500, offset: 0 };
  const ovSame = override ? (override.include_same_signal ? 1 : 0) : null;
  const ovDiff = override ? (override.include_different_signal ? 1 : 0) : null;
  const totalRows = await env.DB.prepare(
    `SELECT e.token, e.signal_relation, COUNT(*) AS n, MIN(e.observed_at) AS first_at, MAX(e.observed_at) AS last_at
       FROM events e WHERE ${tokenFilterSql} GROUP BY e.token, e.signal_relation`,
  )
    .bind(...filterBinds)
    .all();
  const pageRows = await env.DB.prepare(eventPagesQuery(tokenFilterSql))
    .bind(
      ovSame,
      ovDiff,
      ovSame,
      ovDiff,
      ...filterBinds,
      ep.offset + 1,
      ep.offset + ep.limit,
      ep.offset + 1,
      ep.offset + ep.limit,
      ep.offset + 1,
      ep.offset + ep.limit,
    )
    .all();
  const bundles = new Map();
  for (const r of totalRows.results || []) {
    if (!bundles.has(r.token)) bundles.set(r.token, { groups: [], rows: [] });
    bundles.get(r.token).groups.push(r);
  }
  for (const r of pageRows.results || []) {
    if (!bundles.has(r.token)) bundles.set(r.token, { groups: [], rows: [] });
    bundles.get(r.token).rows.push(r);
  }
  const out = new Map();
  for (const [token, b] of bundles) {
    out.set(token, {
      pages: splitEventPages(b.rows, ep),
      totals: summarizeRelationCounts(b.groups),
    });
  }
  return out;
}

// override: null, or { include_same_signal, include_different_signal } from
// a report-time override (?include_same=&include_different=). An override
// changes only what this report shows — never the stored events.
// preFetched: when supplied (batch / recipient reports), the token's
// { pages, totals } bundle from eventBundlesForTokens, so no per-token
// query is made.
async function reportForToken(env, msg, override, eventPagination, preFetched) {
  const ep = eventPagination || { limit: 500, offset: 0 };
  let bundle;
  if (preFetched) {
    bundle = preFetched;
  } else {
    const bundles = await eventBundlesForTokens(env, 'e.token = ?', [msg.token], override, ep);
    bundle = bundles.get(msg.token) || emptyBundle();
  }
  return buildReport(msg, bundle.pages, bundle.totals, override, ep);
}

// The messages page of a batch / recipient report, as an IN-subquery
// for the events queries. v9 (Finding 7): ordered by created_at then
// id, so two messages created in the same millisecond still page in
// a stable order.
function tokenPageSubquery(column) {
  return `SELECT token FROM messages WHERE ${column} = ? ORDER BY created_at ASC, id ASC LIMIT ? OFFSET ?`;
}

// Parse a report-time override from the query string. Both choices must
// be given together (?include_same=0|1&include_different=0|1); anything
// else is a 400. Returns null when no override was requested.
function parseReportOverride(request) {
  const params = new URL(request.url).searchParams;
  const same = params.get('include_same');
  const different = params.get('include_different');
  if (same === null && different === null) return { override: null, error: null };
  if (same === null || different === null) {
    return {
      override: null,
      error: 'Report-time override needs both include_same and include_different query parameters',
    };
  }
  const parseBool = (v) => {
    if (v === '1' || v.toLowerCase() === 'true') return true;
    if (v === '0' || v.toLowerCase() === 'false') return false;
    return null;
  };
  const includeSame = parseBool(same);
  const includeDifferent = parseBool(different);
  if (includeSame === null || includeDifferent === null) {
    return {
      override: null,
      error: 'include_same and include_different must be 0/1 or true/false',
    };
  }
  return { override: { include_same_signal: includeSame, include_different_signal: includeDifferent }, error: null };
}

async function handleReportToken(env, request, token) {
  const msg = await getMessage(env, token);
  if (!msg) return errorResponse(404, 'No send record for this token');
  const { override, error } = parseReportOverride(request);
  if (error) return errorResponse(400, error);
  return jsonResponse(await reportForToken(env, msg, override, parseEventPagination(request)));
}

async function handleReportBatch(env, request, batch) {
  const { override, error } = parseReportOverride(request);
  if (error) return errorResponse(400, error);
  // Fix (Finding 2): combine queries and paginate. The previous form
  // ran two queries per message (51 queries for a 25-message batch,
  // over the free-plan 50-query limit). This form always runs four
  // queries regardless of batch size: a count, one page of messages,
  // one GROUP BY for the per-token totals, and one window query for
  // the three event-detail pages (v9, Finding 4). Callers page
  // through the batch with ?limit=&offset= (default limit 25).
  const pagination = parseListPagination(request);
  const eventPagination = parseEventPagination(request);
  const countRow = await env.DB.prepare('SELECT COUNT(*) AS n FROM messages WHERE batch = ?')
    .bind(batch)
    .first();
  const totalTokens = countRow ? countRow.n : 0;
  const rows = await env.DB.prepare(
    'SELECT * FROM messages WHERE batch = ? ORDER BY created_at ASC, id ASC LIMIT ? OFFSET ?',
  )
    .bind(batch, pagination.limit, pagination.offset)
    .all();
  const messages = rows.results || [];
  const bundles = await eventBundlesForTokens(
    env,
    `e.token IN (${tokenPageSubquery('batch')})`,
    [batch, pagination.limit, pagination.offset],
    override,
    eventPagination,
  );
  const reports = [];
  for (const msg of messages) {
    reports.push(
      await reportForToken(env, msg, override, eventPagination, bundles.get(msg.token) || emptyBundle()),
    );
  }
  // Totals describe the returned page; batch_total_tokens gives the
  // complete batch size so a page is never mistaken for the whole.
  const totals = { registered: 0, sent: 0, failed: 0, retrying: 0, superseded: 0, untracked: 0 };
  let withObserved = 0;
  for (const r of reports) {
    if (totals[r.state] !== undefined) totals[r.state] += 1;
    if (r.observed_request_count > 0) withObserved += 1;
  }
  return jsonResponse({
    batch,
    totals,
    totals_scope: 'returned page',
    batch_total_tokens: totalTokens,
    pagination: paginationMeta(pagination, totalTokens),
    tokens_with_at_least_one_observed_request: withObserved,
    tokens_with_no_observed_request: reports.length - withObserved,
    tokens: reports,
    note: 'Counts are of observed image requests per token, never open or read rates. Totals cover the returned page; use pagination to read the whole batch. ' + REPORT_NOTE,
  });
}

async function handleReportRecipient(env, request) {
  const address = new URL(request.url).searchParams.get('address');
  if (!address) return errorResponse(400, 'Query parameter "address" is required');
  const { override, error } = parseReportOverride(request);
  if (error) return errorResponse(400, error);
  // Same combined-query + pagination pattern as the batch report.
  const pagination = parseListPagination(request);
  const eventPagination = parseEventPagination(request);
  const countRow = await env.DB.prepare('SELECT COUNT(*) AS n FROM messages WHERE recipient = ?')
    .bind(address)
    .first();
  const totalTokens = countRow ? countRow.n : 0;
  const rows = await env.DB.prepare(
    'SELECT * FROM messages WHERE recipient = ? ORDER BY created_at ASC, id ASC LIMIT ? OFFSET ?',
  )
    .bind(address, pagination.limit, pagination.offset)
    .all();
  const messages = rows.results || [];
  const bundles = await eventBundlesForTokens(
    env,
    `e.token IN (${tokenPageSubquery('recipient')})`,
    [address, pagination.limit, pagination.offset],
    override,
    eventPagination,
  );
  const reports = [];
  for (const msg of messages) {
    reports.push(
      await reportForToken(env, msg, override, eventPagination, bundles.get(msg.token) || emptyBundle()),
    );
  }
  return jsonResponse({
    recipient: address,
    total_tokens: totalTokens,
    pagination: paginationMeta(pagination, totalTokens),
    tokens: reports,
    note: 'Activity is reported per message token for messages sent to this address. It does not claim the named person performed it. ' + REPORT_NOTE,
  });
}

// ---------------------------------------------------------------------------
// Kill switch (D1 flag, read on EVERY pixel request, no caching)
// ---------------------------------------------------------------------------
// POST body: { "logging_enabled": true | false }
//   logging_enabled: false  -> kill switch ON  (logging stops)
//   logging_enabled: true   -> kill switch OFF (logging resumes)
// The field name is deliberately explicit: "enabled" on its own was
// ambiguous about whether it enabled logging or enabled the kill switch.
async function handleKillSwitch(request, env) {
  if (request.method === 'GET') {
    const off = await getKillSwitch(env);
    return jsonResponse({ kill_switch: off ? 'on' : 'off', logging_enabled: !off });
  }
  const body = await readJson(request);
  if (!body || typeof body.logging_enabled !== 'boolean') {
    return errorResponse(400, 'Body must be JSON with boolean field "logging_enabled"');
  }
  const value = body.logging_enabled ? 'off' : 'on';
  await env.DB.prepare(
    "INSERT INTO settings (key, value) VALUES ('kill_switch', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
  )
    .bind(value)
    .run();
  return jsonResponse({
    kill_switch: value,
    logging_enabled: body.logging_enabled,
    note: 'Logging stops (or resumes) within 60 seconds of this change; requests inside that window may still be logged.',
  });
}

// ---------------------------------------------------------------------------
// Settings (global defaults)
// ---------------------------------------------------------------------------
// GET  /api/settings -> { kill_switch, logging_enabled,
//   default_include_repeat_same_signal, default_include_repeat_different_signal,
//   default_include_repeat_same_signal, default_include_repeat_different_signal,
//   default_repeat_mode_name }
// POST /api/settings { "default_include_repeat_same_signal": bool,
//                      "default_include_repeat_different_signal": bool }
//   Either or both may be given; at least one is required. Sets the
//   repeat-view defaults used by messages registered afterwards that do
//   not supply their own choices (and whose batch has no setting).
//   Existing messages keep the setting they were registered with; the
//   change never rewrites history. The old single field
//   default_repeat_mode is rejected — it was replaced by the two booleans.
async function handleSettings(request, env) {
  if (request.method === 'GET') {
    const off = await getKillSwitch(env);
    const global = await getGlobalRepeatSetting(env);
    return jsonResponse({
      kill_switch: off ? 'on' : 'off',
      logging_enabled: !off,
      default_include_repeat_same_signal: global.include_same_signal,
      default_include_repeat_different_signal: global.include_different_signal,
      default_repeat_mode_name: modeName(global.include_same_signal, global.include_different_signal),
    });
  }
  const body = await readJson(request);
  if (!body) return errorResponse(400, 'Request body must be valid JSON');
  if (body.default_repeat_mode !== undefined) {
    return errorResponse(
      400,
      'default_repeat_mode was replaced by default_include_repeat_same_signal and default_include_repeat_different_signal (see Section 4.6)',
    );
  }
  const updates = [];
  for (const [field, key] of [
    ['default_include_repeat_same_signal', 'include_same_signal'],
    ['default_include_repeat_different_signal', 'include_different_signal'],
  ]) {
    if (body[field] !== undefined && body[field] !== null) {
      if (typeof body[field] !== 'boolean') {
        return errorResponse(400, `${field} must be a boolean`);
      }
      updates.push([field, body[field] ? '1' : '0']);
    }
  }
  if (updates.length === 0) {
    return errorResponse(
      400,
      'Body must be JSON with at least one of default_include_repeat_same_signal / default_include_repeat_different_signal (booleans)',
    );
  }
  for (const [key, value] of updates) {
    await env.DB.prepare(
      'INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value',
    )
      .bind(key, value)
      .run();
  }
  const global = await getGlobalRepeatSetting(env);
  return jsonResponse({
    default_include_repeat_same_signal: global.include_same_signal,
    default_include_repeat_different_signal: global.include_different_signal,
    default_repeat_mode_name: modeName(global.include_same_signal, global.include_different_signal),
    note: 'Applies to messages registered after this change that do not supply their own choices and whose batch has no setting; existing messages keep their own setting.',
  });
}

// ---------------------------------------------------------------------------
// Batch repeat-view settings (Section 4.6, middle level)
// ---------------------------------------------------------------------------
// GET    /api/batches/:batch/settings -> the batch setting, or 404 if none.
// POST   /api/batches/:batch/settings { include_repeat_same_signal?: bool,
//          include_repeat_different_signal?: bool } — at least one required.
//          A choice that is omitted keeps the batch's current value if one
//          exists, otherwise the global default. Applies to messages
//          registered afterwards in this batch that do not supply their
//          own choices.
// DELETE /api/batches/:batch/settings -> clear the batch setting; the batch
//          falls back to the global default for later registrations.
async function handleBatchSettings(request, env, batch) {
  if (request.method === 'GET') {
    const setting = await getBatchRepeatSetting(env, batch);
    if (!setting) return errorResponse(404, 'No repeat-view setting stored for this batch');
    return jsonResponse({
      batch,
      include_repeat_same_signal: setting.include_same_signal,
      include_repeat_different_signal: setting.include_different_signal,
      mode: modeName(setting.include_same_signal, setting.include_different_signal),
    });
  }
  if (request.method === 'DELETE') {
    const existing = await getBatchRepeatSetting(env, batch);
    await env.DB.prepare('DELETE FROM batch_settings WHERE batch = ?').bind(batch).run();
    return jsonResponse({
      batch,
      cleared: true,
      had_setting: existing !== null,
      note: 'Later registrations in this batch fall back to the global default unless they supply their own choices.',
    });
  }
  // POST (upsert).
  const body = await readJson(request);
  if (!body) return errorResponse(400, 'Request body must be valid JSON');
  const updates = {};
  for (const field of ['include_repeat_same_signal', 'include_repeat_different_signal']) {
    if (body[field] !== undefined && body[field] !== null) {
      if (typeof body[field] !== 'boolean') {
        return errorResponse(400, `${field} must be a boolean`);
      }
      updates[field] = body[field];
    }
  }
  if (Object.keys(updates).length === 0) {
    return errorResponse(
      400,
      'Body must be JSON with at least one of include_repeat_same_signal / include_repeat_different_signal (booleans)',
    );
  }
  const existing = await getBatchRepeatSetting(env, batch);
  const global = await getGlobalRepeatSetting(env);
  const same =
    updates.include_repeat_same_signal !== undefined
      ? updates.include_repeat_same_signal
      : existing
        ? existing.include_same_signal
        : global.include_same_signal;
  const different =
    updates.include_repeat_different_signal !== undefined
      ? updates.include_repeat_different_signal
      : existing
        ? existing.include_different_signal
        : global.include_different_signal;
  await env.DB.prepare(
    `INSERT INTO batch_settings (batch, include_repeat_same_signal, include_repeat_different_signal, updated_at)
     VALUES (?, ?, ?, ?)
     ON CONFLICT(batch) DO UPDATE SET
       include_repeat_same_signal = excluded.include_repeat_same_signal,
       include_repeat_different_signal = excluded.include_repeat_different_signal,
       updated_at = excluded.updated_at`,
  )
    .bind(batch, same ? 1 : 0, different ? 1 : 0, isoNow())
    .run();
  return jsonResponse({
    batch,
    include_repeat_same_signal: same,
    include_repeat_different_signal: different,
    mode: modeName(same, different),
    note: 'Applies to messages registered after this change in this batch that do not supply their own choices; existing messages keep their own setting.',
  });
}

// ---------------------------------------------------------------------------
// Expiry job (daily cron): delete expired tokens' records entirely.
// ---------------------------------------------------------------------------
async function runExpiry(env) {
  const now = isoNow();
  // Fix (Finding 1): use deletion subqueries with a single bound
  // parameter instead of building an IN (?, ?, ...) list from every
  // expired token. D1 allows at most 100 bound parameters per query,
  // so the previous form failed whenever more than 100 tokens expired
  // together and left all of them undeleted. Each statement below
  // binds only the expiry timestamp, so it works for any number of
  // expired tokens in two queries total.
  const res = await env.DB.prepare(
    'DELETE FROM events WHERE token IN (SELECT token FROM messages WHERE expires_at <= ?)',
  )
    .bind(now)
    .run();
  const eventsDeleted = res.meta ? res.meta.changes : 0;
  const res2 = await env.DB.prepare('DELETE FROM messages WHERE expires_at <= ?')
    .bind(now)
    .run();
  const tokensDeleted = res2.meta ? res2.meta.changes : 0;
  // Only counts are logged — never whose records they were.
  if (tokensDeleted > 0) {
    console.log(
      `Expiry job: deleted ${tokensDeleted} expired send records and ${eventsDeleted} observed-request events`,
    );
  } else {
    console.log('Expiry job: no expired tokens');
  }
  return { expired_tokens_deleted: tokensDeleted, events_deleted: eventsDeleted };
}

// ---------------------------------------------------------------------------
// Router
// ---------------------------------------------------------------------------
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname;

    if (path === '/healthz') return jsonResponse({ ok: true });

    // Public pixel route.
    const pixelMatch = path.match(/^\/p\/([A-Za-z0-9._-]+)\.gif$/);
    if (pixelMatch && request.method === 'GET') {
      return await handlePixel(request, env, pixelMatch[1]);
    }

    // Everything else below requires the API key.
    if (!requireAuth(request, env)) {
      return errorResponse(401, 'Missing or invalid Authorization: Bearer token');
    }

    // Fix (Finding 6): every handler call below is awaited inside
    // this try block, so a rejected async handler is caught here
    // and returned as a 500 instead of bypassing this error handling
    // as an unhandled rejection.
    try {
      if (path === '/api/messages' && request.method === 'POST') {
        return await handleRegister(request, env);
      }
      const markMatch = path.match(/^\/api\/messages\/([A-Za-z0-9._-]+)\/(sent|failed|superseded)$/);
      if (markMatch && request.method === 'POST') {
        return await handleMarkState(request, env, markMatch[1], markMatch[2]);
      }
      const batchSettingsMatch = path.match(/^\/api\/batches\/(.+)\/settings$/);
      if (
        batchSettingsMatch &&
        (request.method === 'GET' || request.method === 'POST' || request.method === 'DELETE')
      ) {
        return await handleBatchSettings(request, env, decodeURIComponent(batchSettingsMatch[1]));
      }
      const tokenReport = path.match(/^\/api\/reports\/token\/([A-Za-z0-9._-]+)$/);
      if (tokenReport && request.method === 'GET') {
        return await handleReportToken(env, request, tokenReport[1]);
      }
      const batchReport = path.match(/^\/api\/reports\/batch\/(.+)$/);
      if (batchReport && request.method === 'GET') {
        return await handleReportBatch(env, request, decodeURIComponent(batchReport[1]));
      }
      if (path === '/api/reports/recipient' && request.method === 'GET') {
        return await handleReportRecipient(env, request);
      }
      if (path === '/api/kill-switch' && (request.method === 'POST' || request.method === 'GET')) {
        return await handleKillSwitch(request, env);
      }
      if (path === '/api/settings' && (request.method === 'POST' || request.method === 'GET')) {
        return await handleSettings(request, env);
      }
      return errorResponse(404, 'Unknown route');
    } catch (e) {
      console.error('API handler error:', e);
      return errorResponse(500, 'Internal error');
    }
  },

  // Daily cron trigger (see wrangler.toml [triggers]).
  async scheduled(_event, env, ctx) {
    ctx.waitUntil(runExpiry(env));
  },
};
