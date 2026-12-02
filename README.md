# DIY Email Tracking Pixel — Stage 1 (build only)

A free, self-hosted tracking pixel for emails sent from Gmail — including
emails sent programmatically or by an assistant/agent. No relay service, no
browser extension, no subscription.

How it works: at send time the sending flow registers the message with the
Worker, which returns a unique signed token and pixel URL. A 1×1 transparent
image with that URL is appended to the HTML body of the email. When anything
(a mail app, an image proxy, a privacy service, a scanner) requests the
image, the Worker records an **observed image request** against the token.
Reports say "image request observed at [time] for this message token" —
never "opened" and never "read", because automatic loads happen and caching
can hide repeat views.

Design document: `~/workspace/your_files/diy-email-tracking-pixel/DIY_Email_Tracking_Pixel_v7.docx`
(confirmed defaults: `*.workers.dev` address, 90-day retention, primary
Gmail account tested first, internal tests then a named pilot batch;
repeat-view default: different-signal repeats only, Section 4.6).

## Layout

```
email-tracking-pixel/
├── src/index.js            Cloudflare Worker (pixel + API + expiry job)
├── schema.sql              D1 schema (messages, events, settings, batch_settings)
├── wrangler.toml           Worker config, D1 binding, daily cron trigger
├── package.json            wrangler as a local dev dependency
├── scripts/
│   ├── track_send.py       Muse-side helper: register / build HTML / mark sent|failed / report
│   ├── node-router-test.mjs  Regression test: rejected handlers return 500 JSON (Finding 6)
│   ├── node-atomicity-test.mjs  Node tests: atomic mark-sent + concurrent duplicate registration (v9, T21)
│   ├── helper-error-test.py  Python tests: helper on mocked HTTP 500 / 409 + F-15 refusal (v10, T22) + F-17 idempotent supersede (v11, T23) + F-18 User-Agent (v12, T24) + F-19 dropped connection (v13, T25) + F-20 one retry (v14, T26)
│   └── smoke-test.sh       End-to-end checks against a running Worker (local or deployed)
├── sent/                   Local send records (JSON) written by track_send.py
└── TESTS.md                Section 5 test cases (T1–T26) as a checklist
```

## Prerequisites

- A free Cloudflare account (owner's own account; sign-up at
  https://dash.cloudflare.com — no paid plan needed).
- Node.js 18+ and npm (for Wrangler, installed locally in this project).
- `wrangler` — installed locally with `npm install` in this directory
  (never installed globally; nothing here is deployed yet).

## Setup (deployment — NOT done yet)

1. Install dependencies (local only, no Cloudflare contact):
   ```sh
   cd ~/workspace/email-tracking-pixel
   npm install
   ```

2. Log in to Cloudflare (one of):
   ```sh
   wrangler login            # interactive browser sign-in, owner does this
   ```
   or, for non-interactive use, export a Cloudflare API token that has
   Workers + D1 permissions:
   ```sh
   export CLOUDFLARE_API_TOKEN=<CF_API_TOKEN>
   ```
   Never write the token into any file in this project.

3. Create the D1 database and record its ID in `wrangler.toml`:
   ```sh
   wrangler d1 create email-tracking-pixel
   # copy the returned database_id into wrangler.toml (replacing <D1_DATABASE_ID>)
   wrangler d1 execute email-tracking-pixel --file=./schema.sql
   ```

4. Set the two secrets (never in code, docs or email):
   ```sh
   wrangler secret put TRACKER_API_SECRET   # Bearer token for the API routes
   wrangler secret put SIGNING_SECRET       # HMAC key used to sign tokens
   ```
   Generate each with, e.g. `openssl rand -hex 32`. Keep them in the
   owner's secure store; the sending system needs `TRACKER_API_SECRET`
   (as `TRACKER_API_SECRET` env var) to call the API, and nothing else.

5. Deploy:
   ```sh
   wrangler deploy
   ```
   Note the `*.workers.dev` URL it prints — that is the tracking address
   (e.g. `https://email-tracking-pixel.<account>.workers.dev`).

6. Smoke-test the deployed Worker:
   ```sh
   TRACKER_BASE_URL=https://<your-worker>.workers.dev \
   TRACKER_API_SECRET=<TRACKER_API_SECRET> \
   bash scripts/smoke-test.sh
   ```

## Local development / testing (no Cloudflare account needed)

```sh
npm install
npx wrangler dev --local --port 8787 --test-scheduled
# in another terminal, apply the schema to the local D1:
npx wrangler d1 execute email-tracking-pixel --local --file=./schema.sql
# set secrets for the local dev server via a .dev.vars file (git-ignored):
#   TRACKER_API_SECRET=<TRACKER_API_SECRET>
#   SIGNING_SECRET=<SIGNING_SECRET>
# then run the smoke tests against it:
TRACKER_BASE_URL=http://localhost:8787 TRACKER_API_SECRET=<TRACKER_API_SECRET> bash scripts/smoke-test.sh
```

The `--test-scheduled` flag enables `GET /__scheduled`, which triggers
the daily expiry job locally. The smoke suite's check 20 uses it for
the 105-token expiry run; without the flag that check is skipped, not
failed.

The full suite has 116 checks (numbered 0–30) and prints `ALL PASS`
when every check passes; run it twice in a row after any change, as a
single passing run can hide order-dependent state.

## Sending flow (Muse-side, Gmail CLI — the helper never sends email)

```sh
# 1. Register the message and build the HTML body with the pixel appended.
python3 scripts/track_send.py register \
  --recipient recipient@example.com \
  --account sender@example.com \
  --batch "internal-test" \
  --message-ref "test-001" \
  --subject "Test email" \
  --exclude-same --include-different \
  --html-body-file body.html \
  --out-html body-tracked.html
#    -> prints the token + pixel URL, writes sent/records.json entry (state: registered)
#    --exclude-same / --include-different are the per-message repeat-view
#    choices (Section 4.6; see "Repeat views" below). Omit a choice to let
#    it fall back to the batch setting, then the global default
#    (different-signal-only).

# 2. Send with the Gmail CLI as normal, using the tracked HTML as the body
#    (draft -> send -> verify in Sent). See scripts/track_send.py --help.

# 3. Record the outcome against the same token (no duplicate on retry):
python3 scripts/track_send.py mark-sent --token <token> --gmail-message-id <gmail-id>
# or, if the send failed:
python3 scripts/track_send.py mark-failed --token <token> --reason "Gmail rate limit"
# or, to withdraw a record that will never be sent (rollback):
python3 scripts/track_send.py supersede --token <token> --reason "campaign cancelled"
#    -> Worker marks it superseded (allowed from registered / failed /
#       retrying only; sent records are terminal and rejected with 409),
#       and the local record keeps its Gmail message ID and timestamps.

# 4. Check observed requests for a token:
python3 scripts/track_send.py report --token <token>
# Page through a long event list (default page: 500, max 1000):
python3 scripts/track_send.py report --token <token> --event-limit 100 --event-offset 100
```

Environment for the helper (or pass `--base-url` / `--api-secret` flags):
```sh
export TRACKER_BASE_URL=https://<your-worker>.workers.dev
export TRACKER_API_SECRET=<TRACKER_API_SECRET>
```

Local records live in `sent/records.json` (one entry per token: recipient,
subject, account, batch, state, Gmail message ID, pixel URL). That file is
the sending flow's own record; the Worker (D1) is the record of observed
requests.

If the tracker cannot be reached when registering or marking a message,
the helper still exits non-zero, but first writes a local record with
state `untracked` (recipient, subject and batch if known; a synthetic
`untracked-<hex>` token when registration never produced one) so the
email is not lost from the sending flow's own notes. An existing local
record is left unchanged by a failed update. Such an email carries no
pixel. Tests can point the helper at a throwaway records file with the
`TRACKER_RECORDS_FILE` environment variable.

## Repeat views (Section 4.6)

When the same email is opened a second time, or on a separate device, the
pixel may be requested again. Whether those repeat requests appear in a
report is configurable, as **two independent include/exclude choices**:

- **Same-signal repeats** — a later request whose signal matches an
  earlier request for the same token (same mail app, or the same proxy).
- **Different-signal repeats** — a later request whose signal differs
  from every earlier request for the token.

The **request signal** is a hash of the normalised user-agent plus the
country and network (ASN) Cloudflare reports for the request. The first
observed request for a token establishes the baseline signal. The hash
is stored in `events.signal`; no raw IP address is stored.

The two choices produce four modes:

| Mode | Same signal | Different signal | What the report shows |
|---|---|---|---|
| `first-only` | Exclude | Exclude | Whether any request was observed, and the first observed time. No repeat count |
| `all` | Include | Include | First time, most recent time and the total number of observed requests — still never an open count |
| `different-signal-only` (**global default**) | Exclude | Include | First time, plus later different-signal requests, labelled only as "additional request with a different app/device signal" |
| `same-signal-only` | Include | Exclude | First time, plus repeats in the same app. Different-signal activity is hidden — available, but not recommended |

**Three levels, most specific wins** — global default, then a batch
setting, then per-message choices at registration. Every report states
the mode and the level that produced it.

```sh
# Per message (registration flags; omit a choice to fall back):
python3 scripts/track_send.py register --include-same --include-different ...   # all
python3 scripts/track_send.py register --exclude-same --exclude-different ...  # first-only
# Per batch:
python3 scripts/track_send.py batch-settings --batch "round-2" --include-same --include-different
python3 scripts/track_send.py batch-settings --batch "round-2" --get
python3 scripts/track_send.py batch-settings --batch "round-2" --clear
# Global default:
python3 scripts/track_send.py settings --get
python3 scripts/track_send.py settings --set different-signal-only   # or first-only / all / same-signal-only
```

**Report-time override** — the same two choices can be given when
reading a report, to re-run it in another mode without touching the
stored events:

```sh
python3 scripts/track_send.py report --token <token> --include-same --include-different
# (Direct API: GET /api/reports/token/<token>?include_same=1&include_different=1)
```

Report behaviour (`report` command, or `GET /api/reports/token/<token>`):

- The **first** observed request is always the headline included
  request (the first entry of the API's `receipt_events` list — the
  field name is a legacy label for "included observed requests", not a
  read receipt).
- Included repeats appear as entries in `receipt_events`, with their
  signal relation (`same` / `different`) and label; excluded repeats
  are listed separately as **additional observed requests**, visible,
  not hidden, and not counted as included requests.
- **Events are ALWAYS logged to D1 in full**, whatever the setting. The
  setting only changes what reports surface — never what is stored. A
  repeat that is automatic (proxy, privacy service, scanner) or
  sender-side keeps that classification label in every mode; the setting
  never promotes it into a recipient view.
- **Hard limit, stated in every report:** a different signal is only a
  clue — it could be a second device, a different app, a proxy change,
  or a forwarded copy, and those cannot be told apart. No repeat is ever
  reported as a proven second device, second person, or forwarded viewer.
  A request routed through the same proxy may show the same signal
  despite a different device, and a cached repeat may record nothing at
  all. No report ever presents a total as "opened N times".

## v7 review fixes (changed behaviour)

The seven findings from the 1 Dec 2026 code review (design document
Section 4.7) changed the following behaviour from v6:

- **Expiry (Finding 1):** the daily job deletes expired tokens with
  subqueries, not one bound parameter per token, so more than 100
  tokens expiring together are all deleted in one run (verified with
  105). Non-expired tokens are untouched.
- **Batch and recipient reports (Finding 2):** each report now runs 3
  combined queries (inside the 50-query free-plan limit even for a
  25-message batch) and is paginated with `?limit=` / `?offset=`.
  Totals are scoped to the returned page (`totals_scope: 'returned
  page'`) and the complete batch size is reported as
  `batch_total_tokens`.
- **Duplicate registration after send (Finding 3):** registering a
  message that is already sent returns 409 with the stored Gmail
  message ID and sent time, and no new token or pixel URL. The helper
  refuses to write tracked HTML for it and leaves the local record
  unchanged, so a duplicate send cannot overwrite the original send
  details.
- **Idempotent mark-sent (Finding 4):** repeating a mark-sent with the
  same Gmail message ID returns 200 with `idempotent: true` and the
  original `sent_at` (safe to retry after a lost response). A
  different Gmail ID is still rejected with 409 and the stored ID is
  unchanged.
- **Report event pagination (Finding 5):** token reports paginate
  event details with `?event_limit=` (default 500, max 1000) and
  `?event_offset=`. Totals (`observed_request_count`, `receipt_count`,
  `additional_observed_request_count`) are always complete; the
  response carries `events_pagination` and `events_truncated` so a
  report can disclose that only a page of details is shown. The helper
  exposes the same paging as `report --event-limit N --event-offset N`
  and prints the truncation disclosure.
- **Router awaits handlers (Finding 6):** every API handler is awaited
  inside the router's try block, so a rejected handler returns a 500
  JSON error instead of escaping as an unhandled promise rejection.
  Regression test: `scripts/node-router-test.mjs`.
- **Wording (Finding 7):** reports and helper output say "Included
  observed image requests" and list events as "included observed
  request - …" (additional ones as "additional observed request (not
  included in this report) - …"). The API field names `receipt_events`
  / `receipt_count` are unchanged (they mean "included observed
  requests"), and no output calls anything a read receipt.

Migration note: a D1 database created from the earlier two-mode schema
(`repeat_mode` 'first-only'/'all' + `default_repeat_mode` setting) needs
the migration statements in `schema.sql` (commented block at the end):
add the two new columns and backfill them from `repeat_mode` ('all' ->
both included, 'first-only' -> neither), add `events.signal`, create
`batch_settings`, seed the new global-default rows, delete the old
`default_repeat_mode` row, and drop the old `repeat_mode` column.
Existing rows keep the behaviour they had. No data is deleted.

## v8 alignment fix — supersede path (audit M5)

The design document described a `superseded` state, but no endpoint or
helper command could set it. v8 adds both:

- **Worker:** `POST /api/messages/:token/superseded` (Bearer auth).
  Allowed from `registered`, `failed` and `retrying` only; `sent` and
  `superseded` are terminal and return 409. On success returns 200
  with `state: "superseded"` and a `superseded_at` timestamp (an
  optional `reason` in the body is stored as `superseded_reason`, and
  both fields also appear in token reports). Two new columns in
  `schema.sql` (`superseded_at`, `superseded_reason`); databases
  created from the v7 schema need the two ALTER TABLE statements in
  the schema's migration note.
- **Helper:** `track_send.py supersede --token <token> [--reason "..."]`
  calls the endpoint and updates the local record to superseded,
  preserving the Gmail message ID and sent time.
- **Untracked recording:** when a register/mark call cannot reach the
  tracker, the helper exits 1 as before but first writes a local record
  with state `untracked` (recipient, subject, batch and message
  reference if known; a synthetic `untracked-<hex>` token when
  registration never produced one). An existing local record is left
  unchanged by a failed update. Tests can point the helper at a
  throwaway records file with `TRACKER_RECORDS_FILE`.
  > v9 change (T21): the above now applies to **register only**. A
  > mark-sent / mark-failed / supersede confirmation that cannot reach
  > the tracker preserves the known outcome instead — see "Pending
  > confirmation" in the v9 section below. Register-unreachable is
  > unchanged.

## v9 review fixes — findings 1–7 (T21)

Owner review of the v8 code found seven genuine issues; all seven are
fixed in the code and covered by `scripts/smoke-test.sh` checks 24–25
and `TESTS.md` T21.

1. **Superseded re-registration blocked (API + helper).**
   `POST /api/messages` returns 409 (with `token`, `state`,
   `superseded_at`, `superseded_reason`) for a superseded record,
   exactly as it already did for `sent`. The duplicate-response logic
   is shared by the normal duplicate path and the UNIQUE-catch path
   below. `track_send.py register` refuses to write tracked HTML for a
   superseded duplicate (exit 1, local record unchanged).
2. **Pending confirmation (helper only).** When a mark-sent /
   mark-failed / supersede call cannot reach the tracker, the helper
   no longer writes `untracked` over the outcome. The Gmail send
   outcome is preserved locally with a confirmation-pending marker:
   - a successful send becomes local state `sent_pending` with the
     Gmail message ID, `confirmation_pending: true` and
     `pending_action: "sent"`;
   - a failed attempt keeps the record's confirmed state and stores
     the failure reason, `pending_state` (`failed` / `retrying`) and
     the pending markers;
   - a supersede keeps the confirmed state and stores the reason and
     the pending markers.
   A record already `sent`, `superseded` or `sent_pending` is left
   unchanged, and a re-registration never clobbers a pending send.
   Re-running the same command once the tracker is reachable confirms
   the outcome and clears the markers. The Worker has no pending
   state — this is a local `records.json` representation only. With no
   local record, a send creates a `sent_pending` record (a failed
   attempt creates `failed`, a supersede creates `superseded`).
   > v10 change (T22): the same preservation now applies when the
   > tracker answers with an HTTP error (e.g. 500) instead of being
   > unreachable, and the record also stores `tracker_status` and
   > `tracker_error`; see the v10 section below.
3. **Atomic send-state updates (Worker).** `handleMarkState` now
   updates with a single conditional `UPDATE ... WHERE token = ? AND
   state IN (...)` per target state (sent: registered/retrying;
   failed: registered/retrying/failed; retrying: registered/failed;
   superseded: registered/failed/retrying) and checks `meta.changes`.
   If 0 rows were affected, the record is re-read and the caller gets
   the idempotent 200 (same Gmail ID) or the 409 conflict (different
   ID), exactly as sequential repeats do. Two concurrent mark-sent
   calls can no longer both succeed with the last writer winning.
   Covered by `scripts/node-atomicity-test.mjs`, which simulates the
   interleaving with a stub D1.
4. **SQL pagination for events (Worker).** Each event's signal
   relation (`first` / `same` / `different`) is now computed and
   stored at insert time in a new `events.signal_relation` column
   (the pixel handler inserts with `INSERT ... SELECT ... CASE`, so
   the relation is evaluated against the rows already stored, in one
   statement). Reports page events with SQL `LIMIT`/`OFFSET` via
   window functions and compute totals with separate `COUNT(*)` /
   `GROUP BY signal_relation` queries — token reports in 2 queries,
   batch/recipient reports in 4 — so totals stay complete and the
   truncation disclosure still works, without ever loading the full
   event list. Rows created before v9 have NULL there and are reported
   as `unknown` (counted only in mode `all`); `schema.sql` carries the
   migration note (`ALTER TABLE events ADD COLUMN signal_relation ...`).
   The old in-memory derivation (`annotateEvents`, `pageSlice`,
   `isReceiptEvent`) is removed.
5. **Concurrent duplicate registrations (Worker).** The messages
   INSERT in `handleRegister` is wrapped in try/catch. On a UNIQUE
   constraint error on `idempotency_key` the handler re-selects by
   that key and returns the existing record (200, or 409 if already
   sent/superseded) instead of a 500.
6. **Page size zero rejected (Worker).** `parseIntParam` now treats 0
   as invalid and falls back to the default, for both `limit` and
   `event_limit` (defaults 25 / 500). A zero used to be accepted and
   produced `next_offset === offset` — an infinite loop for a client
   following it.
7. **Stable pagination order (Worker).** All four message-selection
   queries (batch page, batch events subquery, recipient page,
   recipient events subquery) now order by `created_at ASC, id ASC`.
   Event queries already ordered by `observed_at ASC, id ASC` and are
   unchanged.

## v10 review fixes — findings F-15/F-16 (T22)

Owner independent review of the v9 code (register r1.0) found two
further genuine issues, both in the helper; both are fixed in the code
and covered by `scripts/smoke-test.sh` check 26 and `TESTS.md` T22.

1. **Re-registration of a sent_pending record blocked (helper).**
   `track_send.py register` now checks the LOCAL record for the token
   the Worker returned, before reading the HTML body file or writing
   any output file. A local record in state `sent_pending`, `sent` or
   `superseded` blocks registration (exit 1, no tracked HTML written,
   local record and any existing output file untouched). The refusal
   names the local state and the Gmail message ID if known, and tells
   the user to reconcile the confirmation first — re-run mark-sent /
   mark-failed / supersede once the tracker is reachable — and not to
   register again. A plain `registered` local record still
   re-registers normally. This was needed because the Worker's 409
   branch cannot fire for a sent_pending record: the Worker still
   holds it as `registered` (the confirmation never reached it), so it
   returns 200/duplicate with state `registered` and the earlier
   duplicate-state guard does not fire.
2. **Send outcome preserved on HTTP errors from the tracker (helper).**
   A mark-sent / mark-failed / supersede call that gets a non-200 HTTP
   status from the tracker (e.g. 500) now preserves the outcome
   locally exactly as an unreachable tracker does: the send becomes
   local state `sent_pending` with the Gmail message ID, a failed
   attempt keeps the confirmed state with the failure reason and
   `pending_state`, a supersede keeps the confirmed state with the
   reason — all with `confirmation_pending: true` and `pending_action`,
   plus two new fields, `tracker_status` (the HTTP status, e.g. 500)
   and `tracker_error` (the tracker's error text, e.g. "Internal
   error"), so the failure is diagnosable from the local record alone.
   Re-running the same command once the tracker is responding normally
   confirms the outcome and clears all pending markers, including the
   two tracker-error fields. A record already `sent`, `superseded` or
   `sent_pending` is left unchanged by a failed confirmation, as
   before. A **409 conflict** is handled distinctly: it means the
   tracker already holds a different outcome for the token (a
   different Gmail ID, or a state the move cannot come from), so the
   helper does NOT overwrite the local record — it prints the tracker
   error, the tracker's stored record (state, Gmail message ID, sent
   at) read back from a token report (the 409 body itself carries no
   stored Gmail ID), and the local record's state and Gmail ID, and
   exits 1 for manual reconciliation. The exit-code contract is
   unchanged: 1 on failure, 0 on success. The HTTP 500 / 409 cases
   cannot be produced by the live Worker on demand, so they are
   covered by a mock-tracker test, `scripts/helper-error-test.py`
   (56 assertions, stdlib only; 27 for F-15/F-16, 12 for F-17, 3 for F-18, 8 for F-19 and 6 for F-20),
   run as part of smoke check 26 and again in check 27.

## v11 review fix — finding F-17 (T23)

Owner independent review of the v10 code (register r1.0) found one
further genuine issue: a supersede whose response was lost could not
reconcile on retry. It is fixed in the code and covered by
`scripts/smoke-test.sh` check 27 (and the repeat-supersede assertion
in check 23) and `TESTS.md` T23.

1. **Idempotent repeat supersede (Worker).** `handleMarkState` now
   answers a supersede for a record that is already superseded with
   200 carrying the stored `superseded_at` and `superseded_reason`
   plus `idempotent: true` — the same treatment mark-sent already
   had for a repeated confirmation. The stored timestamp is returned,
   never a new one. A concurrent supersede that loses the race gets
   the same idempotent 200 from the conditional-UPDATE 0-rows path.
   Superseding a SENT record still returns 409: sent is terminal and
   must never become superseded.
2. **Reason precedence on the helper's 200 path.** When
   `track_send.py supersede` succeeds, the local record takes the
   server's stored reason when the response carries one; else the
   retry's reason; else the reason already on the local record. A
   retry with a different reason, or with no reason, never overwrites
   the stored reason. The retry output notes the idempotent supersede
   ("already superseded, original timestamp kept").
3. **Defence in depth in the conflict path (helper).** If the tracker
   still returns 409 for an already-superseded record (a tracker that
   predates this fix), `mark_conflict` reads the token report and,
   when it shows the record superseded, reconciles the local record
   to superseded with the server timestamp and clears the pending
   markers (exit 0). This reconcile is scoped to supersede only: a
   409 whose report shows sent, or cannot be read, stays a conflict
   (exit 1, local record untouched, pending markers kept), and 409s
   on mark-sent / mark-failed are unchanged. Mark-failed retries are
   unchanged (re-marking failed already returns 200).

## v12 live-deployment fix — finding F-18 (T24)

The first live smoke run against the deployed Worker failed in the
helper, not the Worker: `scripts/track_send.py` sent Python urllib's
default User-Agent (`Python-urllib/3.x`), which Cloudflare's edge
rejects with HTTP 403 error 1010 on the live workers.dev endpoint, so
the helper's register never reached the Worker and no local records
file was created (smoke checks 24, 26 and 27 all failed downstream of
it). Local runs never saw this because they hit wrangler dev on
localhost. The fix is helper-only: `api_request` now sends the
explicit header `User-Agent: diy-email-tracking-pixel/1.0` on every
request. It is covered by `scripts/smoke-test.sh` check 28 (a helper
register against the tracker, plus the tracked HTML it writes) and by
3 new mock assertions in `scripts/helper-error-test.py` that capture
the Request objects `api_request` builds (TESTS.md T24). The Worker
code and the D1 schema are unchanged in v12.

## v13 live-deployment fix — finding F-19 (T25)

The v12 live smoke re-run against the deployed Worker finished 105
pass, 4 fail, with check 28 (F-18) passing: three times in the run the
connection was closed without a response (check 23 helper supersede,
check 24 pending register, check 26 pending register) and the helper
crashed with an unhandled `http.client.RemoteDisconnected` traceback,
because `api_request` caught only `HTTPError` and `URLError` — a
dropped connection is an `http.client.HTTPException`, not a `URLError`,
so it propagated raw. The crashes cascaded: the registers never
created their local records files, so the follow-up steps ran with an
empty token. The fix is helper-only: `api_request` now also catches
`http.client.HTTPException` and `OSError` and returns the same
unreachable result as for `URLError`, so a mark call preserves the
outcome locally with confirmation-pending markers and a register
records the message locally as untracked, with a clean error and no
traceback. It is covered by `scripts/smoke-test.sh` check 29 (a helper
register against a throwaway local server that closes the connection
without responding) and by 8 new mock assertions in
`scripts/helper-error-test.py` (TESTS.md T25). The Worker code and the
D1 schema are unchanged in v13.

## v14 live-deployment fix — finding F-20 (T26)

Two consecutive live v13 smoke re-runs failed on different checks
(104 pass, 7 fail, then 106 pass, 5 fail) from the same cause: the
reply to a call was lost — the request had landed server-side but the
response never arrived, so the local record stayed pending/untracked
and the next step in the check failed. The helper handled every drop
correctly (clean error, outcome preserved locally, re-running the
command confirms it), but a real send stayed unconfirmed until a
manual re-run. The fix is helper-only: `api_request` now retries the
request ONCE after a 1-second pause when the first attempt is
unreachable (`URLError`, `http.client.HTTPException` or `OSError`).
An HTTP response (4xx/5xx) is never retried, and if both attempts fail
the caller sees the same unreachable result as before. The retry is
safe because every mutating endpoint is idempotent under an identical
repeat: register with the same idempotency key returns the existing
record, mark-sent with the same Gmail ID returns the idempotent 200,
mark-failed from failed returns 200, and supersede of an
already-superseded record returns the idempotent 200 with the stored
timestamp. It is covered by `scripts/smoke-test.sh` check 30 (a helper
register against a throwaway local server that closes the first
connection without responding and answers the second with a canned 201
register response) and by 6 new mock assertions in
`scripts/helper-error-test.py` (TESTS.md T26). The Worker code and the
D1 schema are unchanged in v14.

## Kill switch

```sh
python3 scripts/track_send.py kill-switch --off   # stop logging (pixel still served)
python3 scripts/track_send.py kill-switch --on    # resume logging
```
Takes effect within 60 seconds (the flag is read from D1 on every pixel
request, with no caching). Requests inside that window may still be logged.

## Security notes

- Tokens are random (128-bit) + HMAC-signed; a guessed or edited token
  records nothing and still returns the blank image.
- The API requires `Authorization: Bearer <TRACKER_API_SECRET>` on every
  route except the pixel itself and `/healthz`. A wrong/missing key gets
  401 and records nothing.
- No raw IP addresses are stored. D1 holds the token, recipient link,
  send state, Gmail message ID, timestamps, user-agent, country code and
  the request-signal hash (used only to compare repeat requests).
- Cloudflare itself processes every pixel request and keeps its own
  infrastructure logs on its own retention schedule — deleting expired
  tokens from D1 does not delete Cloudflare's platform logs.
- Tokens expire after `RETENTION_DAYS` (90). The daily expiry job deletes
  the send record, recipient link and all observed-request events for
  expired tokens.

## Rollback (summary — full procedure in the design document)

1. `kill-switch --off` (logging stops within 60 seconds; images already
   sent keep loading cleanly).
2. Stop embedding the pixel in new emails; mark leftover registered /
   failed / retrying records superseded with
   `python3 scripts/track_send.py supersede --token <token> [--reason "..."]`.
3. Verify: request a previously sent pixel and confirm nothing new is
   logged; send an untracked test email and confirm it arrives with no
   pixel.
4. On the owner's instruction, export then delete D1 records, or let the
   expiry job delete them. Removing the Worker/D1 entirely is the final,
   optional step.
