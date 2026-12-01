-- DIY email tracking pixel — Cloudflare D1 schema.
-- D1 is the ONLY store. Cloudflare KV is not used anywhere.
--
-- Apply with (after `wrangler d1 create`, see README.md):
--   wrangler d1 execute email-tracking-pixel --file=./schema.sql
-- For local development:
--   wrangler d1 execute email-tracking-pixel --local --file=./schema.sql

-- One row per intended message. The token is the only link between an
-- observed image request and a message; activity is attributed to the
-- token, never to a person. No raw IP addresses are stored anywhere.
--
-- Repeat-view setting (design document Section 4.6): two independent
-- include/exclude choices, resolved at registration, most specific wins
-- (global default -> batch setting -> per-message setting):
--   include_repeat_same_signal      (0/1) — show repeats whose request
--                                     signal matches an earlier request
--   include_repeat_different_signal (0/1) — show repeats whose signal
--                                     differs from every earlier request
-- The two choices produce four modes: first-only (0,0), same-signal-only
-- (1,0), different-signal-only (0,1 — the confirmed global default) and
-- all (1,1). The setting is a REPORTING filter only: every observed
-- request is still logged in the events table until the token expires.
-- repeat_setting_level records which level supplied the setting
-- ('global', 'batch' or 'message') so a later report can state it.
CREATE TABLE IF NOT EXISTS messages (
  id               TEXT PRIMARY KEY,              -- random record id (hex)
  token            TEXT NOT NULL UNIQUE,          -- <rand>.<hmac> tracking token
  recipient        TEXT NOT NULL,                 -- intended recipient address
  sending_account  TEXT NOT NULL,                 -- Gmail account the mail is sent from
  batch            TEXT,                          -- outreach round / batch name, if any
  message_ref      TEXT NOT NULL,                 -- sending flow's own message reference
  idempotency_key  TEXT NOT NULL UNIQUE,          -- sha256(account|recipient|batch|message_ref)
  state            TEXT NOT NULL CHECK (state IN ('registered', 'retrying', 'sent', 'failed', 'superseded', 'untracked')),
  gmail_message_id TEXT,                          -- set when Gmail accepts the send
  sent_at          TEXT,                          -- ISO 8601, set when state becomes sent
  superseded_at    TEXT,                          -- ISO 8601, set when state becomes superseded (v8)
  superseded_reason TEXT,                         -- reason given when superseded, if any (v8)
  failure_reason   TEXT,                          -- set when a send attempt fails
  include_repeat_same_signal      INTEGER NOT NULL DEFAULT 0 CHECK (include_repeat_same_signal IN (0, 1)),
  include_repeat_different_signal INTEGER NOT NULL DEFAULT 1 CHECK (include_repeat_different_signal IN (0, 1)),
  repeat_setting_level TEXT NOT NULL DEFAULT 'global' CHECK (repeat_setting_level IN ('global', 'batch', 'message', 'report-override')),
  expires_at       TEXT NOT NULL,                 -- ISO 8601; token stops resolving after this
  created_at       TEXT NOT NULL                  -- ISO 8601
);

CREATE INDEX IF NOT EXISTS idx_messages_batch ON messages (batch);
CREATE INDEX IF NOT EXISTS idx_messages_recipient ON messages (recipient);
CREATE INDEX IF NOT EXISTS idx_messages_expires ON messages (expires_at);

-- One row per image request that reached the Worker. This is a count of
-- observed requests, NOT a count of opens: caching can hide repeat views
-- and automatic loads (proxies, privacy services, scanners) can add
-- requests nobody triggered. Classification is 'automatic' or 'unknown'
-- only — never 'human'.
-- signal is a hash of the normalised user-agent + country + network
-- (ASN) for that request (see src/index.js). It is the comparison key
-- for same-signal vs different-signal repeats only — it never identifies
-- a device or a person, and a proxy can make different devices share one
-- signal (or one device show different signals).
CREATE TABLE IF NOT EXISTS events (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  token          TEXT NOT NULL REFERENCES messages (token) ON DELETE CASCADE,
  observed_at    TEXT NOT NULL,                   -- ISO 8601
  user_agent     TEXT,                            -- user-agent string, if sent
  country        TEXT,                            -- Cloudflare country code, if known
  signal         TEXT,                            -- request-signal hash (16 hex chars)
  signal_relation TEXT CHECK (signal_relation IN ('first', 'same', 'different', 'unknown')),
                                                 -- relation of this request to earlier
                                                 -- requests for the same token, stored
                                                 -- at insert time (v9): 'first' for the
                                                 -- first request, 'same' / 'different'
                                                 -- for later ones. Rows created before
                                                 -- v9 have NULL here and are reported
                                                 -- as 'unknown'.
  classification TEXT NOT NULL CHECK (classification IN ('automatic', 'unknown'))
);

CREATE INDEX IF NOT EXISTS idx_events_token ON events (token);
CREATE INDEX IF NOT EXISTS idx_events_observed ON events (observed_at);

-- One row per outreach batch that has its own repeat-view setting
-- (Section 4.6, middle level). A batch with no row here falls back to
-- the global default for messages registered afterwards that do not
-- supply their own choices.
CREATE TABLE IF NOT EXISTS batch_settings (
  batch                         TEXT PRIMARY KEY,  -- batch name, as in messages.batch
  include_repeat_same_signal      INTEGER NOT NULL CHECK (include_repeat_same_signal IN (0, 1)),
  include_repeat_different_signal INTEGER NOT NULL CHECK (include_repeat_different_signal IN (0, 1)),
  updated_at                    TEXT NOT NULL     -- ISO 8601
);

-- Single-row settings table. The kill switch is read from D1 on EVERY
-- pixel request (no caching), so a change takes effect within 60 seconds.
CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

INSERT OR IGNORE INTO settings (key, value) VALUES ('kill_switch', 'off');

-- Global defaults for the repeat-view choices (Section 4.6). The
-- confirmed default is different-signal repeats only: same-signal
-- repeats excluded (0), different-signal repeats included (1). Change
-- them via the settings API
-- (POST /api/settings {"default_include_repeat_same_signal": false, ...}),
-- not by editing D1.
INSERT OR IGNORE INTO settings (key, value) VALUES ('default_include_repeat_same_signal', '0');
INSERT OR IGNORE INTO settings (key, value) VALUES ('default_include_repeat_different_signal', '1');

-- ---------------------------------------------------------------------------
-- Migration for a D1 database created from the earlier two-mode schema
-- (repeat_mode 'first-only'/'all' + default_repeat_mode setting). Run the
-- statements below ONCE against the existing database. Nothing is deployed
-- yet, so this is only needed if a database was created from the old
-- schema during local testing.
--
-- 1. Add the new columns and backfill them from repeat_mode:
--      'all'        -> include both choices (1, 1)
--      'first-only' -> include neither (0, 0)
--    The level is recorded as 'message' for rows that were 'all' (the old
--    global default was 'first-only', so 'all' must have been chosen
--    explicitly) and 'global' for 'first-only' rows (explicit and
--    default-inherited rows cannot be told apart there).
--
--   ALTER TABLE messages ADD COLUMN include_repeat_same_signal INTEGER NOT NULL DEFAULT 0
--     CHECK (include_repeat_same_signal IN (0, 1));
--   ALTER TABLE messages ADD COLUMN include_repeat_different_signal INTEGER NOT NULL DEFAULT 1
--     CHECK (include_repeat_different_signal IN (0, 1));
--   ALTER TABLE messages ADD COLUMN repeat_setting_level TEXT NOT NULL DEFAULT 'global'
--     CHECK (repeat_setting_level IN ('global', 'batch', 'message', 'report-override'));
--   UPDATE messages SET include_repeat_same_signal = 1, include_repeat_different_signal = 1,
--     repeat_setting_level = 'message' WHERE repeat_mode = 'all';
--   UPDATE messages SET include_repeat_same_signal = 0, include_repeat_different_signal = 0,
--     repeat_setting_level = 'global' WHERE repeat_mode = 'first-only';
--
-- 2. Add the signal column to events. Old events have no stored signal;
--    reports derive one from their stored user-agent + country, so they
--    can still be compared (the ASN was not stored, so a derived signal
--    may differ from a fresh one for the same request).
--
--   ALTER TABLE events ADD COLUMN signal TEXT;
--
-- 3. Create the batch_settings table (same CREATE TABLE as above).
--
-- 4. Seed the new global-default settings rows, and remove the old one:
--
--   INSERT OR IGNORE INTO settings (key, value) VALUES ('default_include_repeat_same_signal', '0');
--   INSERT OR IGNORE INTO settings (key, value) VALUES ('default_include_repeat_different_signal', '1');
--   DELETE FROM settings WHERE key = 'default_repeat_mode';
--
-- 5. Drop the old column (SQLite 3.35+, which D1 supports):
--
--   ALTER TABLE messages DROP COLUMN repeat_mode;
--
--    If DROP COLUMN is unavailable, the old column can simply be left in
--    place unused — the Worker never reads it — but do not rely on it:
--    it is not part of this schema any more.
--
-- Existing rows keep the behaviour they had (first-only rows still show
-- only the first request; all rows still show every request). No data is
-- deleted by this migration.
-- ---------------------------------------------------------------------------

-- ---------------------------------------------------------------------------
-- v8 columns for the supersede path (audit M5). A D1 database created
-- from the v7 schema needs these two statements once; databases created
-- from this file already have the columns.
--
--   ALTER TABLE messages ADD COLUMN superseded_at TEXT;
--   ALTER TABLE messages ADD COLUMN superseded_reason TEXT;
-- ---------------------------------------------------------------------------

-- ---------------------------------------------------------------------------
-- v9 signal_relation column (review findings, 1 Dec 2026). A D1 database
-- created from the v8 schema needs this statement once; databases created
-- from this file already have the column.
--
--   ALTER TABLE events ADD COLUMN signal_relation TEXT
--     CHECK (signal_relation IN ('first', 'same', 'different', 'unknown'));
--
-- The Worker now stores each event's signal relation at insert time
-- (INSERT ... SELECT with a CASE over the rows already stored for the
-- token), so reports can page events with SQL LIMIT/OFFSET and count
-- totals with COUNT/GROUP BY instead of loading the whole event list
-- and deriving relations in memory. Rows created before v9 have NULL
-- here; reports treat them as 'unknown', which counts as an included
-- observed request only in mode 'all'. No production data is affected
-- (nothing is deployed yet); local test databases can be recreated
-- from this file.
-- ---------------------------------------------------------------------------
