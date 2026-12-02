# Section 5 Test Cases (T1–T24) — Checklist

Source: design document Section 5.1 (`DIY_Email_Tracking_Pixel_v9.docx`).
All testing uses the owner's own email addresses only — no customer or
outreach contact is ever a test recipient.

## How to read this list

- **Before deployment (code-level)** — can run against the local Worker
  (`wrangler dev --local`) or by code inspection. No Cloudflare account,
  no email sending.
- **After deployment** — needs the deployed Worker and real Gmail sends
  between the owner's own inboxes.

## Acceptance rules (Section 5.2)

- T1, T4, T7, T10, T12, T13, T14, T15, T17, T18, T19, T20, T21, T22, T23, T24 must pass exactly as described. Any
  failure stops the pilot until it is fixed and retested.
- T2, T3, T5, T6, T8, T11 and T16 are characterisation tests: they pass by
  documenting what actually happens (caching, automatic requests, forwarded
  copies, sender-side requests and same- or different-signal repeats) and by
  showing reports describe it as observed requests against a token. A "failure"
  that is really the design working as documented (e.g. a repeat view
  recording nothing, or an unopened email recording an automatic request) is
  a pass, plus a required note in the reporting guidance.
- T17, T18, T19, T20, T21, T22, T23 and T24 are code-level review fixes (v7/v8/v9/v10/v11/v12); they are in
  the must-pass list above.

## Checklist

| # | Test | When | Expected result | Status |
|---|------|------|-----------------|--------|
| T1 | Send a tracked test email from a sending Gmail account to the owner's personal test inbox; open it with images on | After deployment | Email arrives normally, appears in Sent with its Gmail message ID recorded against the send record, and at least one observed image request is recorded for the correct token within one minute | ☐ |
| T2 | Open the same email again several times, in the same app and after clearing or changing clients where possible | After deployment | Report still presents observed requests, not an open count. A repeat view may record a new request or none at all (caching); either passes, provided the first observed time is unchanged and no report converts the total into "opened N times". See T15/T16 for the repeat-view configuration that controls how repeat requests appear in receipts | ☐ |
| T3 | Receive a tracked email and do not open it; leave it untouched in the inbox | After deployment | No human open is inferred, whatever the data shows. An observed request may still be recorded (Apple Mail Privacy Protection, Gmail image proxy, preview, scanner) and passes only if reported as automatic or unknown, never as a human open. No request at all also passes | ☐ |
| T4 | Open a tracked email with images blocked / turned off | After deployment | No observed request is recorded, and the report says "no image request observed", not "not opened" or "not read" | ☐ |
| T5 | Open tracked emails in Gmail web, Gmail mobile, Apple Mail and Outlook | After deployment | Behaviour in each app is recorded, including any automatic request by Apple Mail Privacy Protection or the Gmail image proxy, and any caching that suppresses repeat requests, so reports can be interpreted correctly | ☐ |
| T6 | Receive the email through a security scanner or preview that loads images automatically (if available in testing) | After deployment | The automatic request is visible in the data (e.g. a request within seconds of delivery, before a plausible human view) and is flagged as likely automatic in reporting guidance | ☐ |
| T7 | Alter one character of a token and request that address; also call the registration and reporting endpoints without the API key and with a wrong key | Before deployment (code-level) | Nothing is recorded for the altered token, a blank 1×1 image is still returned, and both API calls are refused with 401 and create or reveal nothing. Covered by `scripts/smoke-test.sh` checks 2, 3 | ☐ |
| T8 | Forward a tracked email to another of the owner's inboxes and open it there | After deployment | Any new request is recorded against the original message token and reported that way — as activity on a copy of that message — never attributed to the person the email was forwarded to, and never shown as a new recipient | ☐ |
| T9 | Make D1 or the registration API unavailable, then send a test email | After deployment | The email still sends, without a pixel, is recorded as untracked in the sending flow's notes, and the owner is told it carries no tracking | ☐ |
| T10 | Check the plain-text version of a tracked email | Before deployment (code-level) + after deployment | No image, code or visible difference from an untracked email. Code check: `track_send.py` leaves the plain-text part untouched (it only edits the HTML file) | ☐ |
| T11 | Sender-side loads: verify in Sent using the no-load procedure, then separately open the Sent copy with images on, and open an inbox preview that renders HTML | After deployment | The no-load verification records no request. The deliberate Sent-folder view and preview are expected to be capable of requesting the pixel; any such requests are identified (by timing and by occurring before delivery to the recipient is plausible) and flagged as sender-side, not recipient activity. If sender-side requests cannot be told apart, that limit is written into the reporting guidance before the pilot | ☐ |
| T12 | Send failures, retries and duplicates: force a send failure, retry it, register the same intended message twice with the same idempotency key, and attempt a retry after a successful send | Before deployment (code-level) + after deployment | The failed attempt leaves the record in failed with the reason stored; the retry reuses the same record and token through the retrying state and, on success, stores one Gmail message ID; the duplicate registration returns the existing token and creates no second record; the retry-after-success is blocked, with no second email sent. State machine + idempotency covered by `scripts/smoke-test.sh` checks 5, 8 | ☐ |
| T13 | Kill-switch timing: turn the kill switch on, wait, then request a previously sent pixel at intervals; repeat turning it off | Before deployment (code-level) + after deployment | The image is still returned without error throughout, no request is logged more than 60 seconds after the switch was turned on, and logging resumes after it is turned off. The measured time is recorded in the test note. Timing check covered by `scripts/smoke-test.sh` check 9 (locally, the flag is read from D1 on every request with no caching) | ☐ |
| T14 | Token expiry: create a test token with a short expiry, run the expiry job, then request its pixel and query its report | Before deployment (code-level) + after deployment | After expiry the pixel still returns the blank image, no new request is logged against a recipient, and the send record, recipient link and earlier request events for that token are gone from D1. Locally: set `RETENTION_DAYS` small or insert a short-lived record, then trigger the scheduled handler (`wrangler dev --test-scheduled`, `GET /__scheduled`) | ☐ |
| T15 | Repeat-view configuration (Section 4.6): record a first request and at least two repeat requests for one test token, then run the same report in each mode — first only, all repeats, different-signal only, and with a per-message setting overriding the global default | Before deployment (code-level) + after deployment | The underlying events and the first observed time are identical in every run; only what the report shows changes, exactly as the mode table in Section 4.6 sets out, and each report names the mode and level that produced it. Switching a repeat to excluded hides it from that report without deleting the event. Code-level: `scripts/smoke-test.sh` checks 11–16 | ☐ |
| T16 | Second view on another device or app: open a test email in one of the owner's apps, then open the same email in a different app or on a different device of the owner's, and also forward it to another of the owner's inboxes and open it there | After deployment (characterisation) | Whatever requests are recorded, they all stay on the original token. A request with a different user-agent / requesting-service signal may be shown as different-signal activity where Section 4.6 includes it; a request routed through the same proxy may show the same signal despite the different device, and a forwarded copy may show a different signal indistinguishable from a second device. The test passes only if no report claims a proven second device, a proven second person or the identity of a forwarded viewer. Code-level: `scripts/smoke-test.sh` check 17 (automatic different-signal repeat keeps its label; report note states the hard limit) | ☐ |

## Notes

- The owner sees a sample report for the test emails — worded in observed
  requests, attributed to tokens — and approves its wording before any
  live batch is tracked.
- No test email is sent to anyone other than the owner's own addresses
  during testing.

## v7 review fixes (T17)

| # | Test | When | Expected result | Status |
|---|------|------|-----------------|--------|
| T17 | Review fixes (Section 4.7): expire >100 tokens together; report a 25-message batch; duplicate registration after send; repeat mark-sent (same / conflicting Gmail ID); paged event report | Before deployment (code-level) | Expiry deletes all expired tokens in one run (verified locally with 105 tokens); batch report uses 3 combined queries and pages with limit/offset; duplicate after send is blocked 409 preserving Gmail ID/sent time with no helper HTML written; repeat mark-sent with same ID succeeds, conflicting ID 409; paged report discloses truncation with complete totals. Covered by `scripts/smoke-test.sh` check 19 (5 checks) and check 20 (automated 105-token expiry run) | ☑ Local pass 1 Dec 2026 |
| T18 | Router awaits async handlers (Section 4.7, Finding 6): a handler that rejects must be caught by the router and returned as a 500 JSON error, never escape as an unhandled promise rejection | Before deployment (code-level) | With a D1 stub that throws on every call, register / token-report / kill-switch requests each return 500 with `{"error":"Internal error"}`; with a working stub D1 the same register returns 201. Covered by `scripts/node-router-test.mjs`, run as `scripts/smoke-test.sh` check 21 | ☑ Local pass 1 Dec 2026 |
| T19 | Helper report wording and event pagination flags (Section 4.7, Finding 7): helper output must never overstate tracking as a read receipt, and must expose the API's event pagination | Before deployment (code-level) | `track_send.py report --token <token> --event-limit 1` prints "Included observed image requests", lists events as "included observed request - …", discloses pagination ("Event details are paginated: showing 1 of N … Totals above cover all observed requests"), and contains no "read receipt" wording and no old "receipt -" prefix; `--event-offset 1` shows the next page with the same complete totals. Covered by `scripts/smoke-test.sh` check 22 (6 checks) | ☑ Local pass 1 Dec 2026 |

## v8 alignment fix (T20)

| # | Test | When | Expected result | Status |
|---|------|------|-----------------|--------|
| T20 | Supersede path + untracked recording (audit M5): supersede a registered record; supersede a sent record; supersede an already-superseded record; supersede from failed and from retrying; helper `supersede` updates the local record; helper records untracked when the tracker is unreachable | Before deployment (code-level) | Supersede from registered → 200 with state superseded and a superseded_at timestamp; supersede from sent → 409; supersede from superseded → 409; supersede from failed and from retrying → 200; helper `supersede` sets the local record to superseded with superseded_at and preserves the Gmail message ID and sent time; helper register against an unreachable tracker exits 1 and writes a local record with state untracked (recipient, subject, batch, message_ref, synthetic untracked- token); helper mark-sent against an unreachable tracker exits 1 and leaves an existing local record unchanged, or writes an untracked record when none exists. Covered by `scripts/smoke-test.sh` check 23 (13 checks) | ☑ Local pass 1 Dec 2026 |

> v9 note (T21): the last clause of T20 changed. A mark-sent / mark-failed /
> supersede confirmation that cannot reach the tracker no longer writes
> `untracked` over the outcome. With no local record it now writes a
> pending-confirmation record (sent_pending for a send, failed for a failed
> attempt, superseded for a supersede) with the Gmail ID / reason preserved;
> with an existing record it keeps the confirmed state and adds the pending
> markers. Check 23's no-record assertion was updated to expect
> `sent_pending`. The register-unreachable case is unchanged (still
> `untracked`).

## v9 review fixes (T21)

| # | Test | When | Expected result | Status |
|---|------|------|-----------------|--------|
| T21 | Review fixes (Section 4.9, findings 1–7, 1 Dec 2026): block re-registration of superseded messages; preserve Gmail send details when tracker confirmation fails; atomic send-state updates; SQL pagination for events with complete totals; concurrent duplicate registrations; reject page sizes of zero; stable pagination order | Before deployment (code-level) | (1) Re-registering a superseded message returns 409 with token/state/superseded details, and the helper refuses to write tracked HTML for it. (2) Helper mark-sent / mark-failed / supersede against an unreachable tracker exits 1 and preserves the outcome locally — a send becomes local state `sent_pending` with the Gmail message ID, `confirmation_pending: true` and `pending_action: "sent"`; a failed attempt keeps the confirmed state and stores the failure reason, `pending_state` and the pending markers; a supersede keeps the confirmed state and stores the reason and the pending markers. A record already `sent`, `superseded` or `sent_pending` is left unchanged. Re-running the same command once the tracker is reachable confirms the outcome and clears the pending markers. The Worker has no pending state — this is a local `records.json` representation only. (3) Two concurrent mark-sent calls with different Gmail IDs: exactly one applies; the loser gets 409 and the first Gmail ID is preserved; with the same Gmail ID the loser gets the idempotent 200. Sequential behaviour is unchanged (mark-sent from registered/retrying → 200; repeat with the same ID → idempotent 200; conflicting ID → 409; supersede of a sent record → 409). (4) Event detail pages are served by SQL LIMIT/OFFSET (token, batch and recipient reports) with totals from separate COUNT/GROUP BY queries: a 5-event token paged at limit 2 returns relations first/same, different/same, same in order, with observed_request_count and receipt_count 5 on every page. Each event's `signal_relation` is stored at insert time in a new `events.signal_relation` column (schema.sql carries the migration note for existing databases; pre-v9 rows have NULL and are reported as `unknown`). (5) A duplicate registration whose INSERT violates the UNIQUE key on `idempotency_key` returns the existing record (200, or 409 if already sent/superseded) instead of 500. (6) `limit=0` / `event_limit=0` fall back to the defaults (25 messages / 500 events); `offset=0` is unaffected. (7) All four message-selection queries order by `created_at ASC, id ASC`; batch paging over 5 messages with identical `created_at` returns the same complete order on two runs. Covered by `scripts/smoke-test.sh` check 24 (17 checks) and check 25 (`scripts/node-atomicity-test.mjs`, 16 assertions) | ☐ |

## v10 review fixes (T22)

| # | Test | When | Expected result | Status |
|---|------|------|-----------------|--------|
| T22 | Review fixes (Section 4.10, findings F-15/F-16, 2 Dec 2026): block re-registration of a message whose local record is sent_pending; preserve the send outcome when a mark confirmation gets an HTTP error from the tracker; handle a 409 conflict without overwriting the local record | Before deployment (code-level) | (F-15) Helper `register` checks the LOCAL record for the returned token before reading or writing any file: a local record in state `sent_pending`, `sent` or `superseded` blocks registration (exit 1, no output HTML written, local record unchanged, and the refusal names the local state and Gmail ID and tells the user to reconcile the confirmation first — re-run mark-sent / mark-failed / supersede once the tracker is reachable — and not to register again). A plain `registered` local record still re-registers normally (exit 0, HTML written, same token, one record). The Worker's 409 branch cannot fire for a sent_pending record (the Worker still holds it as registered, so it returns 200/duplicate), which is why the local check is the guard that catches it. (F-16) Helper mark-sent / mark-failed / supersede against a tracker returning HTTP 500 exit 1 and preserve the outcome locally with confirmation-pending markers plus `tracker_status` (500) and `tracker_error` ("Internal error"): a send becomes local state `sent_pending` with the Gmail message ID; a failed attempt keeps the confirmed state and stores the failure reason, `pending_state` and the markers; a supersede keeps the confirmed state and stores the reason and the markers. Re-running the same command once the tracker is responding normally confirms the outcome and clears all pending markers including `tracker_status` / `tracker_error`. A 409 conflict exits 1, leaves the local record untouched (no Gmail ID or markers overwritten), and reports the conflict and the tracker's stored Gmail ID — read back from a token report, because the 409 body itself carries none — for manual reconciliation. The exit-code contract is unchanged: 1 on failure, 0 on success. Covered by `scripts/smoke-test.sh` check 26 (8 checks: live-Worker F-15 refusal + control, and `scripts/helper-error-test.py`, 39 assertions with a mock tracker server, 27 for F-15/F-16 and 12 for F-17) | ☐ |

> v11 note (T23): one clause of T20 changed. "Supersede from superseded → 409" is now "supersede from superseded → idempotent 200 with the original superseded_at" (see T23). Smoke check 23's repeat-supersede assertion was updated to match; the rest of T20 is unchanged.

## v11 review fix (T23)

| # | Test | When | Expected result | Status |
|---|------|------|-----------------|--------|
| T23 | Review fix (Section 4.11, finding F-17, 2 Dec 2026): a supersede whose response was lost must reconcile on retry | Before deployment (code-level) | Repeating a supersede returns 200 with `idempotent: true` and the ORIGINAL `superseded_at` (never a new timestamp) and the stored `superseded_reason`; superseding a sent record still returns 409. The helper retry reconciles the local record to superseded with the server timestamp and reason and clears all pending markers (exit 0, output notes the idempotent supersede). Reason precedence on the helper's 200 path: the server's stored reason wins when present; else the retry's reason; else the reason already on the local record — a retry with a different reason, or with no reason, never overwrites the stored reason. Defence in depth: against a tracker that still returns 409 for an already-superseded record, the helper's conflict path reads the token report and reconciles the local record to superseded with the server timestamp when the report shows superseded (exit 0); a 409 whose report shows sent, or cannot be read, stays a conflict (exit 1, local record untouched, pending markers kept). Mark-failed retries are unchanged. Covered by `scripts/smoke-test.sh` check 23 (repeat-supersede assertion updated to the idempotent 200) and check 27 (7 checks: live-Worker lost-response retry + sent-record conflict + reason precedence, and `scripts/helper-error-test.py`, 39 assertions, 12 of them F-17 mock cases) | ☐ |

## v12 live-deployment fix (T24)

| # | Test | When | Expected result | Status |
|---|------|------|-----------------|--------|
| T24 | Live-deployment fix (Section 4.12, finding F-18, 2 Dec 2026): the sending helper must be able to register against the deployed Worker — Cloudflare's edge rejects Python urllib's default User-Agent with HTTP 403 error 1010 | Before deployment (code-level) | Every helper request carries the explicit header `User-Agent: diy-email-tracking-pixel/1.0` — never Python-urllib's default — on both GET-style calls (no payload) and POSTs with a payload. A helper register against the live tracker exits 0, records the token locally and writes tracked HTML carrying the pixel URL. Covered by `scripts/smoke-test.sh` check 28 (2 checks: helper register against the tracker + tracked HTML written) and `scripts/helper-error-test.py`, 42 assertions, 3 of them F-18 mock cases (captured Request headers) | ☐ |
