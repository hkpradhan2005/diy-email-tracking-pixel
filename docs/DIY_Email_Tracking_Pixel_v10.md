> This is a Markdown rendering of the design document `DIY_Email_Tracking_Pixel_v10.docx` (v10, 2 December 2026). The Word document is the canonical copy; this rendering exists so the design is readable on GitHub.

**DIY Email Tracking Pixel**

*Checking for image requests on sent email — without a relay service or a browser extension.*

| **Item** | **Detail** |
| --- | --- |
| Version | v10 — 2 December 2026. See Version history below for what changed in each version |
| Purpose | Plan a free, self-hosted tracking pixel so observed image requests can be checked on emails sent from Gmail — including emails sent programmatically or by an assistant/agent on the sender's behalf |
| Sending accounts in scope | Any Gmail or Google Workspace account the sender controls (for example, sender@example.com) |
| Status | Design approved with the defaults in Section 4.5 confirmed, and the repeat-view configuration in Section 4.6 confirmed in its four-mode form, with different-signal repeats only as the global default. Stage 1 code is built and locally tested, including that four-mode configuration, the seven review fixes in Section 4.7, the alignment fixes in Section 4.8 — including a working supersede path — and the seven fixes from the owner’s independent review in Section 4.9 and the two fixes from the independent review register in Section 4.10 (103/103 local smoke checks passing, checks 0–26, plus a local expiry run that deleted 105 expired tokens together). Nothing is deployed and no tracked email has been sent yet. Deployment is pending Cloudflare account access. Finding 8 in Section 4.9 and validation gate V-01 in Section 4.11 remain open pending deployment |
| Hosting proposed | Cloudflare Workers (free tier) with Cloudflare D1 storage — limits to be confirmed at setup |

# Version history

This section records what changed between versions, so a reader who has seen an earlier version can find the differences without comparing documents line by line. The current version is v10. Versions are listed in chronological order, oldest first.

| **Version** | **Date** | **Changes** |
| --- | --- | --- |
| v1 | 1 December 2026 | Initial document: problem, requirements, solution, implementation, testing, rollback and deployment for a self-hosted tracking pixel |
| v2 | 1 December 2026 | Applied the nine review comments — observed requests not open counts, automatic loads not treated as human reading, token attribution, registration API, D1 only with a 60-second kill switch, sender-side load handling, send states and duplicate protection, token expiry, and Cloudflare's processing role |
| v3 | 1 December 2026 | Made fully generic for sharing: all business names and personal email addresses were removed and replaced with generic placeholders, so no sending address can be identified from the document. File renamed with underscores and the version number appended |
| v4 | 1 December 2026 | Version history added. Section 4.5 decisions confirmed with the agreed defaults, and the status updated: Stage 1 code built and locally tested, deployment pending Cloudflare account access. No design change to the tracking, reporting or rollback approach |
| v5 | 1 December 2026 | Repeat-view configuration added (new requirement F11 and new Section 4.6): reports can include or exclude repeat requests, separately for repeats with the same app/device signal and repeats with a different signal, set globally, per batch or per message. Default proposed: headline receipt shows the first request only, with different-signal repeats shown separately and never labelled as a proven second device, second person or forward. New tests T15–T16 added. At the time this was a design addition only; it was built into the code in v6 (see below) |
| v6 | 1 December 2026 | Stale line fixed: the four-mode repeat-view configuration in Section 4.6 is now recorded as built into the Stage 1 code. The owner confirmed the four-mode version — two independent include/exclude switches, for repeats with the same app/device signal and repeats with a different signal, set globally, per batch or per message — and confirmed different-signal repeats only as the global default, which Section 4.6 now records as confirmed rather than proposed. The code was reworked to match and verified locally: 50/50 local smoke tests passing, on a fresh database and on one migrated from the earlier version. No other design change |
| v7 | 1 December 2026 | Seven review findings fixed in the code (see Section 4.7): (1) expiry cleanup now uses deletion subqueries with one bound parameter, so more than 100 tokens expiring together no longer fail on the D1 100-parameter limit — verified locally with 105 expired tokens; (2) batch reports now use three combined queries and paginate with limit/offset instead of two queries per message (51 queries at 25 messages, over the free-plan 50-query limit); (3) duplicate registration for an already-sent message is blocked with 409, preserving the Gmail message ID and sent time, and the helper no longer writes send-ready HTML or overwrites local send details for it; (4) repeating mark-sent with the same Gmail message ID now succeeds idempotently, while a conflicting ID is rejected; (5) reports paginate event details with event_limit/event_offset, disclose truncation in events_pagination, and calculate all totals across the complete event list; (6) every router handler is awaited inside the try block, so rejected async handlers return the intended 500 instead of bypassing error handling; (7) the helper now prints ‘Included observed image requests’ instead of ‘Read receipt events’. Local verification at the time: the smoke suite passed in full, plus the 105-token expiry run; the suite has since grown to 77/77 (checks 0–23) in v8. No deployment change |
| v8 | 1 December 2026 | Alignment audit fixes (see Section 4.8): document, code and tests brought into line. (M1) Smoke-test count corrected to 77/77 throughout — the suite is checks 0–23 with 77 assertions in total. (M2) Tests T18 (router awaits handlers) and T19 (helper wording and event-pagination flags) added to Section 5.1, T18, T19 and T20 added to the Section 5.2 must-pass list, and Finding 6 in Section 4.7 now records its automated regression test. (M3) The Markdown rendering regenerated in full from this version, with the version history in chronological order. (M4) The D1 store is now correctly described as four tables — messages, events, batch_settings and settings. (M5) The supersede path, already implemented in code, is now described in full: the superseded endpoint, the helper supersede command, the two new messages columns with their migration note, and the helper’s local untracked recording when the tracker is unreachable. New test T20 covers it. (M6) The Section 4.2 endpoint table now includes the settings endpoints, the batch-settings endpoints, GET /api/kill-switch and the public /healthz probe, and the authentication sentence excepts both the pixel route and /healthz. (M7) Test-range references now read T1–T20. No deployment change and no change to the tracking, reporting or rollback approach |
| v9 | 1 December 2026 | Owner’s independent review fixes (see Section 4.9). Seven of the review’s eight findings were genuine and are fixed: (1) re-registration of a superseded message is now blocked with 409 in the API and the helper, exactly as for sent; (2) the helper now preserves Gmail send details when tracker confirmation fails, recording a local sent_pending state (or pending markers on the confirmed state) instead of leaving the record registered or marking it untracked; (3) send-state updates are atomic — one conditional UPDATE per target state, so concurrent confirmations with different Gmail IDs cannot both succeed; (4) event reports now paginate through SQL with complete totals from separate counts, using a new events.signal_relation column stored at insert time; (5) concurrent duplicate registrations resolve the unique-constraint conflict by returning the existing record instead of HTTP 500; (6) page sizes of zero are rejected and fall back to the defaults; (7) message pagination uses a stable order, created_at then id. Finding 8 was partially genuine and remains open pending deployment (see Section 4.9). New test T21; the suite is 95/95 (checks 0–25). No deployment change |
| v10 | 2 December 2026 | Independent review register fixes (see Sections 4.10 and 4.11). The owner’s independent review register r1.0 (Review_Test_Register_v9_2026-12-01, 1 December 2026) recorded 16 findings: 14 closed (F-01 to F-14) and 2 open — F-15 and F-16, both High, both in the sending helper only. Both are fixed in v10: (F-15) re-registration of a message whose local record is sent_pending, sent or superseded is now refused by the helper before any HTML is read or written, because the Worker’s 409 cannot fire for sent_pending — the Worker still holds that record as registered; the v9 merge branch that preserved a sent_pending record through re-registration was removed. (F-16) any non-200 HTTP response (for example 500) during mark-sent, mark-failed or supersede now preserves the outcome locally exactly as an unreachable tracker does, storing the new tracker_status and tracker_error fields, while a 409 conflict is handled distinctly and never overwrites the local record. New test T22 and new smoke check 26, including scripts/helper-error-test.py (27 assertions, mock tracker); a sensitivity check with both fixes reverted fails 10 of those 27 assertions. The suite is 103/103 (checks 0–26). Validation gate V-01 and Finding 8 remain open pending deployment (see Section 4.11). No deployment change |

# Executive summary

The two tracking methods already tried or considered do not work for agent-sent email. Relay services such as WhoReadMe change the recipient address and forward the message on, and Gmail rejected that forwarded delivery. Browser extensions such as Mailtrack only work when a person sends from their own browser, so they add nothing when an email is sent programmatically through Gmail's system (via the API or an automation/agent).

The proposed alternative keeps the email exactly as it is today — sent from Gmail, visible in the Sent folder, addressed directly to the recipient — and adds one tiny invisible image to the body. Each message gets a unique image address tied to a message token. When an email app, proxy or scanner requests that image, a small program hosted on Cloudflare records an observed image request against that token. The sender (or their reporting tool) can then check whether any image request was observed for a message, when the first request was observed, and how many requests were observed — not a reliable count of opens.

An observed image request is a useful signal, not proof that a person opened or read the email. Some apps block images or serve a cached copy so a real view records nothing, and other systems — Apple Mail Privacy Protection, Gmail's image proxy and security scanners — may request the image automatically without anyone opening the message. Activity is therefore always attributed to the message token, not to the person who happened to view that copy. Those limits are set out in full in Section 8 and shape how results should be reported: as “image request observed at [time]”, never as “opened” as a proven fact and never as “read”.

A message can also be viewed more than once, or on more than one device. Every later view that reaches the Worker is another observed request against the same token — it does not create a new receipt for a new person. Section 4.6 therefore adds a configuration for repeat views: the owner chooses whether repeat requests appear in a report at all, and can choose differently for a repeat that carries the same mail-app/device signal as an earlier request and a repeat that carries a different signal. A different signal is only a clue that a different app, device, proxy or forwarded copy was involved; it never proves a second device or identifies who viewed it.

| **Decisions confirmed: **the defaults in Section 4.5 are agreed — a free workers.dev address for testing, 90-day retention, the primary sending account tested first to the owner's own inboxes, and internal tests before any pilot batch. The repeat-view default in Section 4.6 is also confirmed: different-signal repeats only as the global default. Deployment remains pending Cloudflare account access. |
| --- |

# 1. Problem

## Relay tracking does not deliver to Gmail

WhoReadMe tracking works by appending “.whoreadme.com” to the recipient's address, so the message first goes to WhoReadMe and is then forwarded to the real inbox. A test sent this way was not delivered. WhoReadMe's own undelivered notice, received in the sender's inbox, gave Gmail error 550-5.7.29: Gmail rejected the forwarded message because it was not sent over an encrypted (TLS) connection, which Gmail requires from bulk senders. The failure is at WhoReadMe's end, so registering an account would not fix delivery in this direction.

## Extensions only help with manual sending

A Chrome extension inserts its tracking image at the moment a person composes and sends in their own browser. When an email is sent programmatically — for example by an assistant, agent or automation via Gmail's API/system — the message is created and sent through Gmail's system, not through that browser compose window, so the extension never touches it. Any solution that depends on the compose window is therefore ruled out.

## What is missing today

- **No open signal at all. **For outreach sent from the sending accounts, there is currently no way to tell whether a recipient opened a message, short of them replying.

- **No per-message record. **If tracking is added later, it must still be possible to say which intended message a request belongs to — a single shared image cannot do that.

- **No room for a paid service yet. **The requirement is to explore a free alternative first, so a solution that needs a subscription does not meet the brief.

# 2. Requirements

## 2.1 Functional requirements

| **#** | **Requirement** | **Priority** |
| --- | --- | --- |
| F1 | Every tracked email carries a unique tracking image tied to a single message token, generated through the registration API at send time (see Section 4.2) | Must |
| F2 | Each request for the image is logged as an observed image request — time and message token — and a valid 1×1 image is returned every time, whether or not logging is enabled | Must |
| F3 | Observed requests can be checked by token, by the message the token was issued for, and by batch (for example, one outreach round). Reports attribute activity to the token, not to a named viewer | Must |
| F4 | Emails still send from the existing Gmail accounts and appear in the Sent folder, so the current verify-in-Sent habit keeps working — with verification done in a way that does not itself load the pixel (see F9) | Must |
| F5 | A plain-text version of each email is still sent, unchanged, for recipients whose mail app does not show HTML | Must |
| F6 | Tracking can be switched off for a single email, a batch or all sending, without changing the email text. The global kill switch stops new logging within 60 seconds (see Section 4.1) | Must |
| F7 | Reports present observed image requests, not open counts. Repeat views may record no new request because of client, proxy or CDN caching, and one view may record more than one request, so the number of observed requests must never be reported as the number of times the email was opened | Must |
| F8 | Reports never equate an observed request with a human opening or reading. Where timing or user-agent suggests an automatic load (prefetch, proxy or scanner), the report labels it automatic or unknown, not a human open | Must |
| F9 | Sender-side viewing must not be mistaken for recipient activity. Opening the message in Sent, or a preview that renders the HTML, can request the pixel; verification follows the no-load procedure in Section 4.2 and any sender-side requests found in testing are flagged, not counted as recipient activity | Must |
| F10 | Every send has a recorded state and, once sent, its Gmail message ID. A failed send can be retried safely without creating a duplicate email or a second token for the same intended message (see Section 4.2) | Must |
| F11 | Repeat views are configurable. Reports can include or exclude repeat observed requests after the first one, chosen separately for repeats with the same mail-app/device signal and repeats with a different signal, and set globally, per batch or per message (see Section 4.6). Excluding a repeat in a report never deletes the underlying event before its retention expiry, and no repeat is ever reported as a proven second open, second device or new viewer | Must |

## 2.2 Non-functional requirements

- **Cost: **no paid plan is required at typical small-to-medium outreach volumes. Free-tier limits must be checked against the provider's current terms at setup, not assumed from this document.

- **Deliverability: **the pixel must not change the sender, the recipient address, the subject or the visible body, and must not route the message through a third-party relay.

- **Speed: **the image must return immediately and never delay an email opening. If the tracker is down, the email still displays normally, apart from a blank 1×1 image.

- **Privacy and data minimisation: **store only what is needed to attribute an observed request to a message token — the token, the linked recipient and message reference, timestamps, the observed-request count and the mail app / user-agent string. Do not collect page views, location beyond what the request itself carries, or any content from the recipient's device.

- **Retention and token expiry: **tokens expire at the end of the retention period confirmed in Section 4.5 (90 days). On expiry the token stops resolving to any recipient or message, and the linked send record, recipient link and all observed-request events for that token are deleted — not merely marked inactive. A record needed to honour an unsubscribe or do-not-email decision is kept in the existing outreach records, not in the tracker. Cloudflare's own infrastructure logs are separate and are covered in Section 4.4.

- **Security: **tokens are unguessable and signed, registration and reporting are authenticated, and no public page lists recipients or observed requests.

- **Storage consistency: **records are held in Cloudflare D1 only. D1 is a relational, strongly consistent store for a given database, so a token written by the registration API is readable by the pixel and reporting routes straight away. Cloudflare KV is not used for tokens, send states or the kill switch, because KV is eventually consistent across locations and a just-registered token, a state change or a kill-switch change could be invisible in some places for a period after it was written.

## 2.3 Constraints and out of scope

- Click tracking is out of scope for this build. Only image requests are recorded; links in the email are not rewritten.

- Read receipts in the formal email sense (a notice returned to the sender) are out of scope — most mail apps ignore or block them.

- Tracking never overrides the existing contact rules: anyone who has replied “unsubscribe”, bounced permanently, or been marked do-not-email is not emailed, tracked or otherwise.

- The tracker is for emails the owner has authorised the sending system to send from their own accounts. It is not used on other mail unless the owner asks for a specific message to be tracked.

## 2.4 Success criteria

- A test email sent programmatically from a Gmail account is received normally, appears in Sent, and an image request, when one occurs, is recorded against the correct message token within one minute.

- An email opened with images turned off records no observed request, and that result is reported honestly as “no image request observed”, not as “not opened” or “not read”. Conversely, an email nobody opens may still record a request from an automatic load, and that is reported as an automatic or unknown request, never as a human open.

- Activating the kill switch stops new logging within 60 seconds, while images in emails already sent still load without an error.

- Verifying a send in Sent, following the no-load procedure in Section 4.2, records no recipient activity.

- A failed send retried through the procedure in Section 4.2 produces one email and one token, with the Gmail message ID recorded against the send record.

- Changing the repeat-view setting in Section 4.6 changes what a report shows for repeat requests — first only, all repeats, or different-signal repeats only — without changing the underlying events, the first observed time, or the token the activity belongs to.

- Running cost after setup is $0 at current volumes, confirmed against the live free-tier limits at deployment.

# 3. Solution

## 3.1 How it works, step by step

1. **Register the message. **At send time the sending flow calls the authenticated registration API in Section 4.2. The Worker generates a unique random token for that one intended message, signs it so it cannot be guessed or altered, and stores the send record in D1 in the registered state, linked to the recipient, message reference, sending account and batch.

1. **Embed the pixel. **The HTML version of the email includes a 1×1 transparent image whose address contains the token, for example https://track.<domain>/p/<token>.gif. The visible email is unchanged.

1. **Send through Gmail as normal, and record the outcome. **The email goes directly from the sender's Gmail account to the recipient and appears in Sent. Nothing is relayed. On success the sending flow marks the record sent and stores the Gmail message ID; on failure it marks the record failed, so a retry reuses the same record and token instead of creating a duplicate (see the send states in Section 4.2).

1. **Record each observed request. **When anything — the recipient's mail app, an image proxy, a privacy service or a scanner — requests that address, the Cloudflare Worker checks the signature, records an observed image request against the token (unless the token has expired or the kill switch is on), and returns the 1×1 image. Cache-control headers are sent to discourage caching, but they cannot prevent it: a mail client or proxy may serve a cached copy and make no request at all, so a missing request never proves the email was not viewed, and the number of requests never equals the number of views.

1. **Report by token, applying the repeat-view setting. **The reporting tool queries D1 through the authenticated reporting endpoints in Section 4.2 and reports, for that token, whether any request was observed and the first observed time. Whether later requests are also shown — and whether that includes repeats with the same signal, a different signal, or both — follows the configuration in Section 4.6. Because a forwarded copy keeps the original token, later requests still belong to that token: they show that a copy of the message was rendered somewhere, not who viewed it.

## 3.2 Components

| **Component** | **Job** | **Proposed choice** |
| --- | --- | --- |
| Pixel server | Answer image requests, verify tokens, log each observed request, always return a valid image | Cloudflare Worker on a tracking subdomain |
| Tracking store | Hold token-to-message links, send states and observed-request events | Cloudflare D1 only — relational and strongly consistent, so registration, pixel and reporting routes see the same record straight away. KV is not used: its eventual consistency could hide a new token, a send state or the kill switch in some locations |
| Token generator | Create and sign one unguessable token per intended message, inside the registration API — never in the sending flow itself | Random token (at least 128 bits from a cryptographic generator) plus a secret-key signature (HMAC), secret held only in Worker configuration |
| Registration API | Create the send record and token before sending, and record the send outcome afterwards | Authenticated endpoints defined in Section 4.2, called by the sending flow only |
| Sending integration | Register the message, add the pixel to the HTML body, send via Gmail, then record the Gmail message ID or the failure | Pixel added when the message is built, behind an on/off switch; no extension and no relay |
| Reporting | Answer “was an image request observed for this token, message or batch?” | Authenticated endpoints defined in Section 4.2, used by the authorised reporting tool only |
| Kill switch | Stop logging while still serving the image | A single flag in D1, checked by the Worker on every pixel request. Changing it takes effect within 60 seconds worldwide; requests in that window may still be logged, and the switch is verified by the timing test T13 |

## 3.3 What is recorded

| **Field** | **Example / note** |
| --- | --- |
| Token | Random, signed, unique per intended message. All activity is attributed to this token, not to a person |
| Recipient and message reference | The email address the message was sent to and the internal reference needed to match the token to the Sent email. This identifies the intended recipient only — a forwarded copy viewed by someone else still records against this token |
| Sending account and batch | For example, the sending account name and the outreach round / batch name, if one is used |
| Send state and Gmail message ID | One of the states in Section 4.2 (registered, sent, failed, retrying, superseded or untracked), plus the Gmail message ID once the send succeeds — the link back to the copy in Sent |
| Idempotency key | A unique key for the intended message (sending account, recipient, batch and the sending flow's own message reference), so a retry returns the existing record instead of creating a second token |
| Sent time | When the email was sent, once the state is sent |
| Superseded time and reason | superseded_at and superseded_reason, set when a record is superseded through the endpoint or helper command in Section 4.2. Token reports expose both fields; both are empty for a record that was never superseded |
| Token expiry | The date the token expires with the retention period. After it, the token no longer resolves and its linked records are deleted (see Section 2.2) |
| Observed requests | First observed time, most recent observed time, and the number of requests observed. This is a count of requests that reached the Worker, not a count of opens: caching can hide real views and automatic loads can add requests nobody triggered |
| Mail app signal | User-agent string of whatever requested the image; may show a proxy or privacy service instead of the recipient's app, and may be the sender's own client after a Sent-folder view |
| Repeat signal comparison | For each request after the first, whether its user-agent / requesting-service signal matches an earlier request for the same token (same signal) or differs from all of them (different signal). This is a comparison of request signals only — a different signal can mean a second device, a different app, a proxy change or a forwarded copy, and the data cannot tell those apart |
| Event signal relation (from v9) | Each event row stores its signal_relation — first, same, different or unknown — evaluated at insert time against the rows already stored for the token. Reports use the stored value to page events in SQL and count complete totals; rows created before v9 have no stored value and are reported as unknown, counted only in the ‘all repeats’ mode |
| Repeat-view setting in effect | The include/exclude choices from Section 4.6 that applied to this message, batch or the global default when it was registered, so a later report can state which setting produced it. Changing the global default does not silently rewrite what setting a past report used |

| **Honesty rule for reports: **activity is reported as “image request observed at [time] for this message token”. It is never reported as a proven open, and never as proof that any particular person read, understood or acted on the email. |
| --- |

## 3.4 Why this design, and what was rejected

| **Option** | **Verdict** | **Reason** |
| --- | --- | --- |
| Relay tracking (WhoReadMe style) | Rejected | Changes the recipient address and forwards the mail; Gmail rejected the forwarded delivery (550-5.7.29) |
| Browser extension | Rejected for agent sending | Only inserts tracking when a person sends from their own browser compose window |
| Third-party API service (for example, SendGrid) | Kept as fallback | Works via API, but mail would travel through its servers and would not appear in Gmail Sent, breaking the current verification habit |
| DIY pixel on Cloudflare | Proposed | Email still sends directly from Gmail and appears in Sent; no relay, no subscription, full control of the data and a kill switch that stops logging within 60 seconds |

# 4. Implementation

## 4.1 Phase 1 — Accounts, domain and Worker

1. Confirm the owner's Cloudflare account access, or create a free account with an email they control. The sending/reporting system does not hold the account password; sign-in is done by the owner through the normal secure flow.

1. Use the tracking address confirmed in Section 4.5: the free workers.dev address for testing. Before live use, revisit whether to move to a subdomain of a domain the owner controls, so the image address looks like part of their own setup rather than an unknown third party, because unfamiliar image domains are more likely to be blocked.

1. Create the D1 database and its four tables: messages (one send record per intended message, holding the token, recipient link, send state, Gmail message ID, idempotency key, expiry date and — from v8 — the superseded_at and superseded_reason columns in Section 3.3), events (one row per observed request that reaches the Worker, holding — from v9 — a signal_relation column, first/same/different/unknown, stored at insert time so reports can page events in SQL; see Section 4.9, Finding 4), batch_settings (one row per batch that has its own repeat-view setting — the middle level in Section 4.6), and settings (key/value rows holding the kill switch and the global repeat-view defaults). D1 is the only store. KV is not used for any of this, because its eventual consistency could leave a newly registered token unreadable, a send state stale, or the kill switch off in one location and on in another. A database created from the v7 schema needs the two v8 columns added once — ALTER TABLE messages ADD COLUMN superseded_at TEXT; and ALTER TABLE messages ADD COLUMN superseded_reason TEXT; — while a database created from the current schema already has them. A database created from the v8 schema likewise needs the v9 events column added once — ALTER TABLE events ADD COLUMN signal_relation TEXT CHECK (signal_relation IN (‘first’, ‘same’, ‘different’, ‘unknown’)); — while a database created from the current (v9) schema already has it. Rows created before v9 have no stored relation and are reported as unknown.

1. Deploy a Worker with the routes defined in Section 4.2: the public pixel route, which verifies the token, logs an observed request (unless the token has expired or the kill switch is on) and returns a 1×1 transparent image with cache-discouraging headers; and the authenticated registration and reporting routes.

1. Implement the kill switch as the D1 settings flag, read by the Worker on every pixel request with no caching of the flag. Turning it on stops new logging within 60 seconds worldwide; that figure is the commitment tested by T13, and any request inside the 60-second window is treated as possibly logged when a rollback is reported.

1. Set the signing secret and the API authentication key as Worker secrets, never in code, documents or email.

1. Add the scheduled expiry job: a daily run that deletes expired tokens with two deletion subqueries — delete events whose token is in (select token from messages where expiry has passed), then delete those messages — each binding only the expiry timestamp. It must not build a parameter list from the expired tokens: D1 allows at most 100 bound parameters per query, so that form fails when more than 100 tokens expire together (fixed in v7, see Section 4.7). The job logs only how many records were deleted — not whose they were.

## 4.2 Phase 2 — Sending integration and the message-registration API

The sending flow never invents a token or writes to D1 directly. It uses the Worker's authenticated API, so token generation, signing, send states and duplicate protection live in one place and every caller follows the same rules. All API routes except the pixel route and /healthz require the API key in an Authorization: Bearer header; a request without it, or with a wrong key, is refused with 401 and records nothing. The pixel route is public because mail apps cannot authenticate, and /healthz is a public liveness probe that returns no data.

| **Endpoint** | **Called when** | **What it does** |
| --- | --- | --- |
| POST /api/messages — register | Before the email is built | Accepts the sending account, recipient, batch and the sending flow's message reference, and builds the idempotency key from them. If a record with that key already exists and has not been sent, it returns that record and its token unchanged (HTTP 200) and creates nothing new. If that record is already sent or already superseded, the duplicate is blocked (HTTP 409) through the shared duplicateRegistrationResponse helper, carrying the token, state, Gmail message ID, sent time, superseded time and reason, and duplicate/blocked flags — no send-ready result is produced for a message that already went out or will never be sent (v7, Section 4.7; extended to superseded in v9, Section 4.9, Finding 1). If two registrations for the same intended message race, the insert’s unique-constraint conflict on the idempotency key is caught and the existing record is returned the same way (200, or 409 if sent/superseded) instead of an HTTP 500 (v9, Finding 5). Otherwise it generates and signs a fresh token, creates the send record in D1 in the registered state with its expiry date, and returns the token and pixel URL (HTTP 201) |
| POST /api/messages/{token}/sent — mark sent | Immediately after Gmail accepts the send | Records the Gmail message ID and sent time and moves the record from registered or retrying to sent. The Gmail message ID is the link used later to match the token to the copy in Sent. Repeating this call with the same Gmail message ID succeeds again (idempotent, HTTP 200) so a caller whose first response was lost can recover; repeating it with a different Gmail message ID is rejected (HTTP 409) (v7, Section 4.7). The update itself is atomic: a single conditional UPDATE that applies only while the record is still in registered or retrying, so two concurrent confirmations with different Gmail IDs cannot both succeed — the loser is re-read and gets the idempotent 200 (same ID) or the 409 conflict (different ID) (v9, Section 4.9, Finding 3) |
| POST /api/messages/{token}/failed — mark failed | Immediately after a send attempt fails | Records the failure reason and moves the record to failed, or to retrying while a retry is in progress, with the same single conditional UPDATE pattern as mark-sent (allowed from registered, retrying or failed). No new token is created |
| POST /api/messages/{token}/superseded — supersede | When a registered, failed or retrying record will never be sent — for example during rollback (Section 7.2) or when the message is replaced before sending | Bearer-authenticated, like every other API route. Applied with the same single conditional UPDATE pattern as the other state changes (v9, Finding 3). Allowed only from registered, failed or retrying. From sent or from already-superseded it is rejected (HTTP 409), because both are terminal. The request body may carry an optional reason (maximum 1000 characters). On success it returns HTTP 200 with the token, state superseded, superseded_at and superseded_reason, and stores superseded_at and superseded_reason on the messages record (v8, Section 4.8) |
| GET /p/{token}.gif — pixel | By whatever renders the email — recipient app, proxy, scanner or the sender's own client | Public, because mail apps cannot authenticate. Verifies the signature and expiry, logs one observed-request event unless the kill switch is on, and always returns the 1×1 image, including for an invalid, expired or killed token |
| GET /api/reports/token/{token} | When reporting on one message | Returns the send state, Gmail message ID, sent time, superseded_at and superseded_reason (set when the record was superseded, otherwise empty), first and most recent observed request times and the observed-request count for that token. Event details paginate in SQL with event_limit (default 500) and event_offset — a limit or event_limit of zero is invalid and falls back to the default, so a page can never return an unchanged next offset (v9, Finding 6) — and the whole report runs two queries: one window-function query returning the event, receipt and additional pages, and separate COUNT totals. Each event’s signal relation comes from the stored signal_relation column, not from loading every event into memory (v9, Finding 4). The response discloses the total and any truncation in events_pagination; note that the truncated flag means the returned page is a partial view (true for any page past the first), while has_more/next_offset state whether more pages exist |
| GET /api/reports/batch/{batch} | When reporting on a round | Returns, per token in a page of the batch, the same fields as the single-token report, plus totals for the returned page and the complete batch size. Paginated with limit (default 25) and offset — a limit of zero falls back to the default (v9, Finding 6) — with messages ordered stably by created_at then id (v9, Finding 7), and built from four queries in total regardless of batch size (counts, one page of messages, one combined events query for that page, and separate event totals), not two queries per message, which exceeded the free-plan query limit at 25 messages (v7, Section 4.7; SQL event pagination in v9, Finding 4) |
| GET /api/reports/recipient?address=… | When reporting on one intended recipient | Returns the tokens issued for messages sent to that address, paginated and ordered like the batch report (created_at then id; four queries in total), with event pages served in SQL from the stored signal_relation column. It reports activity per token; it does not claim the named person performed it |
| GET /api/settings — read settings | When checking the current configuration | Returns the kill-switch state and the global repeat-view defaults (the two include choices and the mode name they produce). Authenticated |
| POST /api/settings — set global defaults | To change the global repeat-view defaults in Section 4.6 | Sets default_include_repeat_same_signal and/or default_include_repeat_different_signal (booleans; at least one required). Applies to messages registered afterwards that supply no choices of their own and whose batch has no setting; existing messages keep the setting they were registered with. Authenticated |
| GET /api/batches/{batch}/settings — read batch setting | When checking one batch’s repeat-view setting | Returns the batch’s two include choices and mode name, or 404 if the batch has no setting and therefore falls back to the global default. Authenticated |
| POST /api/batches/{batch}/settings — set batch setting | To set or change one batch’s repeat-view setting (the middle level in Section 4.6) | Sets include_repeat_same_signal and/or include_repeat_different_signal for that batch (booleans; at least one required; an omitted choice keeps the batch’s current value, or the global default if there is none). Applies to messages registered afterwards in that batch that supply no choices of their own. Authenticated |
| DELETE /api/batches/{batch}/settings — clear batch setting | To remove one batch’s repeat-view setting | Deletes the batch_settings row for that batch, so later registrations in the batch fall back to the global default unless they supply their own choices. Authenticated |
| POST /api/kill-switch — set the switch | To stop or resume logging | Sets the D1 kill-switch flag on or off. Turning it on stops new logging within 60 seconds (see Section 4.1); the pixel keeps being served either way |
| GET /api/kill-switch — read the switch | When checking whether logging is on | Returns the current kill-switch state (on/off) and whether logging is enabled. Authenticated |
| GET /healthz — liveness probe | By uptime checks and by the sending flow, to confirm the Worker is responding | Public — no API key required and no data returned beyond an ok flag. This route and the pixel route are the only two routes that do not require authentication |

### Send states, failures and duplicate protection

| **State** | **Meaning** | **Allowed next states** |
| --- | --- | --- |
| registered | Token created by the registration API; the email has not been sent yet | sent, failed, superseded |
| retrying | A send attempt failed and a retry of the same intended message is under way, reusing the same record and token | sent, failed, superseded |
| sent | Gmail accepted the email; the Gmail message ID and sent time are stored | — (terminal for sending; the token later expires under Section 2.2) |
| failed | The last send attempt failed and no retry is in progress; the failure reason is stored | retrying, superseded |
| superseded | This record will never be sent — for example, it was replaced before sending because the email text changed, or it was left pending during a rollback — so its token must never be sent. Set only through the superseded endpoint or the helper supersede command in this section, from registered, failed or retrying; superseded_at and the optional superseded_reason are stored with the record | — (terminal) |
| untracked | The email was sent without a pixel because the tracker was unreachable or tracking was switched off for it. Untracked is recorded locally by the helper (see the numbered steps below), not as a live tracker state to report on: the local record holds the recipient, subject, batch and message reference where known, under a synthetic untracked token when registration never produced a real one | — (terminal) |

1. Register first, then build and send: call the registration API, build the email with the returned pixel in the HTML body and an unchanged plain-text part, send through Gmail, then call mark-sent with the Gmail message ID, or mark-failed with the reason.

1. Retry the record, not the message: a retry reuses the same send record and token and passes through the retrying state. Before any retry, check the record's state and, if it is already sent, check Sent for its Gmail message ID — a retry of a message that actually went out is blocked and reported, not sent again. The unique idempotency key in D1 is the backstop: a second registration for the same intended message returns the existing token instead of minting a new one.

1. Put tracking behind a switch that can be set per email, per batch or globally. The default for the pilot is on only for emails the owner has explicitly asked to track.

1. Keep the existing safeguards untouched: one-by-one sending where that is the agreed rule, per-send approval, Sent-folder verification after each send, and the unsubscribe and do-not-email lists checked before any address is used.

1. Verify without loading the pixel: Sent-folder verification checks the Gmail message ID, recipient, subject and plain-text body through the Gmail listing or API view, or opens the message with images blocked. It never opens the rendered HTML in a client that loads remote images. If a sender-side request is nevertheless recorded, it is identified in testing (T11) and flagged as sender-side in reports, not presented as recipient activity.

1. If D1 or the registration API cannot be reached at send time, send without the pixel rather than delaying or failing the email, and tell the owner that the message carries no tracking. The helper records it locally instead: it writes a local record with state untracked holding the recipient, subject, batch and message reference (message_ref) where known — under a synthetic token of the form untracked-<16 hex characters> when registration never produced a real token — prints that the message was recorded locally as untracked because the tracker was unreachable, and still exits with code 1 so the failure is noticed. If a local record already exists for the token, it is left unchanged: a failed update never overwrites the last known tracker state. This untracked recording (record_untracked in the helper) is now register-unreachable only: since v9 a mark-sent, mark-failed or supersede call that cannot reach the tracker never writes untracked over an existing record (see the next step).

1. **Preserve the outcome when tracker confirmation fails (v9, Section 4.9, Finding 2). **If Gmail has accepted a send but the mark-sent confirmation cannot reach the tracker, the helper records the outcome locally instead of losing it: the local record becomes sent_pending, holding the Gmail message ID, confirmation_pending: true and pending_action: “sent”. A failed attempt keeps its confirmed state and stores failure_reason, pending_state (failed or retrying) and pending_action: “failed”; a supersede keeps its confirmed state and stores superseded_reason plus the same pending markers. A record already sent, superseded or sent_pending is left unchanged. Re-running the same command once the tracker is reachable confirms the outcome with the Worker and clears the markers. This pending representation exists only in the helper’s local records.json — no Worker state was added for it. Since v10 (Section 4.10, Finding F-16) the same preservation also applies when the tracker answers with any non-200 HTTP response (for example 500), not only when it is unreachable: the local record then also stores tracker_status (the HTTP status) and tracker_error (the tracker’s error text), and re-running the same command once the tracker is responding normally confirms the outcome and clears every marker, including those two fields. A 409 conflict is different: it is handled by a separate conflict path that never overwrites the local Gmail ID or pending markers, reports the tracker’s stored record for manual reconciliation, and returns 1 (see Section 4.10).

1. **Block re-registration of a locally sent_pending, sent or superseded record (v10, Section 4.10, Finding F-15). **After a successful registration API response returns a token, and before reading the HTML body file or writing any output file, the helper loads the local records and checks the existing record for that token. If its state is sent_pending, sent or superseded, it refuses: it prints an error naming the local state and the Gmail ID if known, tells the user to reconcile the confirmation first — re-run mark-sent, mark-failed or supersede once the tracker is reachable, and do not register again — returns 1, and leaves the local record and any existing output file untouched. A plain registered local record still re-registers normally (exit 0, HTML written, same token). The Worker’s 409 cannot fire for sent_pending: sent_pending means the Worker never received the confirmation, so the Worker still holds the record as registered and returns 200/duplicate, not 409 — which is why this local check, not the API, is the guard there. The v9 merge branch that preserved a sent_pending record through re-registration was removed: re-registration of a sent_pending record is now refused outright, not preserved-through.

1. **Supersede a record that will never be sent. **Call POST /api/messages/{token}/superseded, or use the helper command track_send.py supersede --token <token> [--reason “...”]. The helper sets the local record to superseded (with superseded_at and, where given, superseded_reason) while preserving its Gmail message ID and sent_at. Superseding is the rollback action for pending records in Section 7.2, step 2.

1. **Local records file. **The helper keeps its local send records in sent/records.json by default. The TRACKER_RECORDS_FILE environment variable overrides that path; the test suite uses it to point the helper at a throwaway records file, so tests never touch the real records.

## 4.3 Phase 3 — Reporting

- **Per token (the primary view): **send state, Gmail message ID, sent time, superseded_at and superseded_reason where the record was superseded, first observed request, most recent observed request and the number of observed requests, or “no image request observed”. Reports name the message and its intended recipient, and attribute the activity to the token — a forwarded copy viewed by someone else still reports under the original token.

- **Per intended recipient: **the tokens issued for messages sent to that address, each reported as above. This is a lookup by intended recipient, not a claim that the person viewed anything.

- **Per batch: **how many in the returned page were registered, sent, failed, retrying, superseded and untracked, how many tokens recorded at least one observed request, and how many recorded none — with the complete batch size and pagination stated alongside, so a page is never mistaken for the whole batch — with the limits in Section 8 stated alongside the numbers, and never as open or read rates.

- **Repeat views: **the first observed request is always the headline result. Later requests are shown or hidden according to Section 4.6: the report states the setting in effect, shows the most recent included repeat and the number of included repeats where repeats are included, and never calls a repeat a re-open, a second-device view or a view by another person.

- **Wording: **reports say “image request observed” and “no image request observed”. They do not say “opened”, “re-opened” or “read”, and they do not turn the observed-request count into an open count — caching alone makes that conversion unsound (see F7).

- **No automatic action: **an observed request never triggers a follow-up, a resend or any change to a contact's status on its own. It is information for the owner only.

## 4.4 Phase 4 — Security and privacy controls

- Signed tokens, so a guessed or edited image address records nothing and returns the blank image only.

- Registration and reporting both require the API key; there is no public dashboard and no page that lists recipients.

- Secrets are stored only in the hosting configuration. They are never written into this document, code shared outside the project, or an email.

- Access is limited to the owner and the authorised sending/reporting system acting on their instructions. No advertising or cross-site tracking is involved — the pixel exists only inside emails the owner sends — and the recorded data is not sold or handed to any other service.

- **Cloudflare does process the data — this is not a “no third party” system. **Every pixel request is received and answered by Cloudflare's Workers platform, and every record is stored in Cloudflare D1, so Cloudflare processes the request metadata — the token in the URL, the time, the requesting IP address and the user-agent — and holds the D1 records on the owner's account. Cloudflare also keeps its own infrastructure and security logs of requests to the Worker, on its own retention schedule, which the owner does not control and which can outlive the 90-day deletion of the D1 records in Section 2.2: deleting a token removes it from D1, but it cannot retrospectively delete Cloudflare's platform logs. Cloudflare's current data-processing and log-retention terms must be checked at setup and noted here before live use. No other third party receives the data.

- Recipients who unsubscribe or are marked do-not-email receive no further email, so no further pixels are sent to them.

## 4.5 Decisions confirmed

The four decisions below were confirmed with their defaults in v4. They are recorded here as the agreed settings for the build, not as open questions.

| **Decision** | **Confirmed setting** | **Alternatives considered** |
| --- | --- | --- |
| Tracking address | A free workers.dev address for testing | A subdomain of a domain the owner controls — to be revisited before live use, because unfamiliar image domains are more likely to be blocked |
| Retention and token expiry | 90 days, then the token expires and its send record, recipient link and observed-request events are deleted by the daily expiry job | 30 days on the same terms. “Keep indefinitely” is not offered, because an unexpired token keeps linking requests to a recipient |
| First account tested | The primary Gmail account (for example, sender@example.com), sending to the owner's own inboxes | A secondary sending account first |
| Pilot batch | Internal test emails only, then one small batch named by the owner | Straight to a named outreach round — not recommended |

## 4.6 Repeat views — second view or another device

The first view is not the only possible view. The same person may open the message again later, open it on a phone after opening it on a computer, or a forwarded copy may be opened elsewhere. Each of those, if the image is actually requested again and is not served from a cache, records another observed request against the same token. This section adds the configuration the owner asked for: whether those repeat requests count in a report — the report is the “read receipt” in this design, since no formal read-receipt notice is sent (see Section 2.3).

Two limits govern every option below. First, a repeat may record nothing at all, because a mail app, proxy or cache can serve the image again without contacting the Worker, so excluding repeats in a report does not prove there was no second view, and including them does not give a complete count of views. Second, the Worker can compare only the request signal — mainly the user-agent and the requesting service or proxy — not the device or the person. A different signal could be a second device, a different app on the same device, a proxy change, or a forwarded copy, and those cannot be told apart. A repeat is therefore never labelled “opened on a second device”, “re-opened by the recipient” or “opened by the person it was forwarded to”.

### The two choices

The setting is two independent include/exclude choices, not one. That separation is what makes a second view on the same app behave differently, if the owner wants it to, from a view that arrives with a different signal.

| **Choice** | **Include means** | **Exclude means** |
| --- | --- | --- |
| Repeat with the same signal | A later request whose user-agent / requesting-service signal matches an earlier request for the same token is shown in the report as an additional observed request | Same-signal repeats are hidden from the report. The headline stays at the first observed request |
| Repeat with a different signal | A later request whose signal differs from every earlier request for that token is shown, labelled only as “additional request with a different app/device signal” | Different-signal repeats are hidden as well, so a possible second-device or forwarded-copy view does not appear in the report |

### Modes the two choices produce

| **Mode** | **Same signal** | **Different signal** | **What the report shows** |
| --- | --- | --- | --- |
| First request only | Exclude | Exclude | Whether any request was observed, and the first observed time. No repeat count |
| All repeats | Include | Include | First time, most recent time and the total number of observed requests — still never an open count |
| Different-signal repeats only (confirmed default) | Exclude | Include | First time, plus any later requests with a different signal, labelled as different-signal activity only. Routine re-opens in the same app do not inflate the result, while a possible move to another app or device is still visible as a clue |
| Same-signal repeats only | Include | Exclude | First time, plus repeats in the same app. Different-signal activity is hidden — available, but not recommended, because it hides the very clue that suggests another device or a forwarded copy |

### Where the setting is applied, and at what level

- **Reporting filter, not a logging switch. **All observed requests are still logged until the token expires, whichever mode is chosen. The mode filters what a report shows. That way the owner can change their mind for a batch and re-run the report, instead of losing repeat events that were never recorded. The kill switch in Section 4.1 remains the only control that stops logging itself.

- **Three levels, most specific wins. **A global default applies to everything; a batch setting overrides it for one outreach round; a per-message setting, chosen at registration time, overrides both for that one token. The reporting endpoints accept the same choices as an explicit report-time override, and every report states the mode and level that produced it.

- **Stored with the record. **The setting in effect at registration is stored on the send record (see Section 3.3), alongside two new optional fields on the registration call in Section 4.2 — include_repeat_same_signal and include_repeat_different_signal. If neither is supplied, the batch setting applies, and if there is none, the global default applies.

- **No new receipt, no automatic action. **Including a repeat never sends anything to anyone and never triggers a follow-up. It only changes what the owner's own report shows, exactly as in Section 4.3.

- **Automatic and sender-side requests are handled first. **A repeat that testing or timing identifies as automatic, a proxy or scanner load, or sender-side (see F8, F9 and T11) keeps that label in every mode. The repeat setting does not promote an automatic or sender-side request into a recipient view.

| **Confirmed default: **“different-signal repeats only” as the global default — headline receipt from the first request, routine same-app re-opens excluded, different-signal repeats included and labelled only as different-signal activity. The owner can set “first request only” for a clean single receipt, or “all repeats” for a full activity view, per batch or per message. This default was proposed in v5 and is confirmed in v6, and the four-mode configuration it belongs to is built into the Stage 1 code. |
| --- |

## 4.7 Review fixes in v7

An independent review of the Stage 1 code raised seven findings. All seven are fixed in the code in v7; this section records each finding, the fix, and how it was checked. Findings 4 and 6 in the review were reproduced in isolated Node checks; the others were identified through code inspection and documented platform limits.

| **#** | **Priority — finding** | **Fix in v7** |
| --- | --- | --- |
| 1 | High — Expiry cleanup failed when more than 100 tokens expired together, because D1 allows 100 bound parameters per query and the job built one parameter per expired token | Deletion subqueries: delete events whose token is in the expired-messages subquery, then delete the expired messages — two queries, one bound parameter (the expiry time) each, for any number of tokens |
| 2 | High — Batch reports exceeded the free-plan query limit at 25 messages: 51 queries against a 50-query limit (two queries per message, plus the batch query) | Combined queries and pagination: a batch report always runs three queries — a count, one page of messages (limit default 25, with offset), and one combined events query for that page — and reports the complete batch total alongside the page |
| 3 | High — Duplicate registration generated send-ready HTML even for already-sent messages, allowing duplicate sends and overwriting local send details | The Worker blocks a duplicate registration for an already-sent record (409), preserving the Gmail message ID and sent time in the response. The helper writes no tracked HTML for a blocked duplicate and preserves any existing local Gmail ID and sent time instead of overwriting them |
| 4 | Medium — Repeating a successful mark-sent confirmation returned 409, making recovery after a lost response difficult | Idempotent confirmation: repeating mark-sent with the same Gmail message ID succeeds (200, marked idempotent); a different Gmail message ID for an already-sent record is still rejected (409) |
| 5 | Medium — Reports silently limited event details to 500 while showing totals across all events, producing inconsistent filtered counts | Event pagination with disclosure: event_limit/event_offset page the detail lists, events_pagination and events_truncated state the total, the page returned and whether more remains, and observed, included and additional totals are all calculated across the complete event list |
| 6 | Medium — Rejected async handlers bypassed the router's intended error handling | Every handler call in the router is awaited inside the try block, so a rejected handler is caught and returned as the intended 500 response instead of an unhandled rejection |
| 7 | Medium — The helper printed 'Read receipt events', which overstates what tracking proves | Renamed to 'Included observed image requests' in the helper's report output |

Validation: the full local smoke suite now passes 103/103 — checks 0–26 with 103 assertions in total, including the checks added for these fixes. Finding 1 was verified locally by inserting 105 expired tokens with events and running the scheduled expiry job — all 105 send records and their events were deleted (smoke check 20). Finding 2 was verified by paging a batch with limit and offset and confirming the complete total is reported. Finding 6 now has an automated regression test as well as the original code inspection: scripts/node-router-test.mjs drives the router with handlers that reject and confirms each one returns the intended 500 response (smoke check 21, 4 assertions; test T18 in Section 5.1). Finding 7 is covered by smoke check 22 (test T19). Nothing is deployed; these are local results only.

## 4.8 Alignment fixes in v8

A separate alignment audit compared this document against the Stage 1 code, the test list and the repository copy. The code and the repository files matched; every gap was in the documentation. All seven items below are fixed in v8. The code change behind M5 (the supersede path) was built and tested before this document was updated, so this section describes behaviour that already exists rather than proposing new behaviour.

| **#** | **Audit item** | **Fix in v8** |
| --- | --- | --- |
| M1 | Stale smoke-test count: the document still quoted the earlier suite total, while the suite had grown | Count corrected to 77/77 everywhere it appears (status, version history and Section 4.7 validation). The suite is checks 0–23 with 77 assertions in total |
| M2 | Tests T18 and T19 existed in the code and TESTS.md but not in this document, so the deployment gate was incomplete | T18 (router awaits handlers — scripts/node-router-test.mjs, smoke check 21, 4 assertions) and T19 (helper wording and event-pagination flags — smoke check 22, 6 assertions) added to Section 5.1; T18, T19 and T20 added to the Section 5.2 must-pass list; the Finding 6 validation in Section 4.7 updated to record the automated regression test |
| M3 | The Markdown rendering had only been partly regenerated for v7, so Sections 4.1, 4.2, 4.3 and 5 still described the earlier behaviour and its version history was out of order | Markdown rendering regenerated in full from this v8 document, so every section matches, with the version history in chronological order |
| M4 | The document said three D1 tables; the schema has four | All four tables named in Section 4.1: messages, events, batch_settings and settings. batch_settings is the middle (batch) level of the three-level configuration in Section 4.6 |
| M5 | The superseded state had no endpoint or helper command to set it | Supersede path described in full in Section 4.2: POST /api/messages/{token}/superseded, the helper supersede command, the superseded_at and superseded_reason columns with their migration note, token-report exposure of both fields, and the helper’s local untracked recording when the tracker is unreachable. Covered by new test T20 (smoke check 23, 13 assertions). Section 7.2, step 2 now refers to the supersede command |
| M6 | The Section 4.2 endpoint table omitted the settings endpoints the three-level configuration depends on, and the authentication sentence excepted only the pixel route | Table now includes GET/POST /api/settings, GET/POST/DELETE /api/batches/{batch}/settings, GET /api/kill-switch and the public GET /healthz probe. Authentication sentence corrected: all API routes except the pixel route and /healthz require the API key |
| M7 | Test-range headers still read T1–T16 | Headers and test-range references now read T1–T20, matching TESTS.md and the README |

Validation for v8: the full local smoke suite passes 77/77 (checks 0–23), including check 23 for the supersede path and untracked recording. Nothing is deployed; these are local results only.

## 4.9 Independent review fixes in v9

The owner then reviewed the repository independently and raised eight further findings. Each was checked against the code before any fix was accepted: findings 1–7 were genuine and are fixed in v9; finding 8 was partially genuine and remains open, because it can only close after deployment. This section records each finding, the fix exactly as built, and how it was checked, mirroring Sections 4.7 and 4.8.

| **#** | **Finding (owner’s review)** | **Fix in v9** |
| --- | --- | --- |
| 1 | Superseded messages could still be re-registered: the register route blocked only sent records, so a superseded record returned 200 with a pixel URL and the helper wrote send-ready tracked HTML for it | Blocked in both places. The Worker register route now returns 409 for superseded records exactly as for sent, through the shared duplicateRegistrationResponse helper (token, state, gmail_message_id, sent_at, superseded_at, superseded_reason, duplicate: true, blocked: true); every other state still returns 200 with the existing token and pixel URL. The helper’s duplicate guard now covers state sent and superseded: no tracked HTML is written for either, and the local record is unchanged |
| 2 | Successful Gmail send details were lost when tracker confirmation failed: the record stayed registered with no Gmail ID, or was marked untracked | Helper only — no Worker state was added. A successful send whose confirmation fails becomes local state sent_pending in records.json, with the Gmail message ID, confirmation_pending: true and pending_action: “sent”. A failed attempt keeps its confirmed state and stores failure_reason, pending_state (failed/retrying) and pending_action: “failed”; a supersede keeps its confirmed state and stores superseded_reason plus the pending markers. Records already sent, superseded or sent_pending are left unchanged. Re-running the same command once the tracker is reachable confirms the outcome and clears the markers. record_untracked is now register-unreachable only — a mark call never writes it over an existing record, so the last clause of test T20 changed accordingly |
| 3 | Send-state updates were not atomic: mark-sent selected then updated unconditionally, so two concurrent confirmations with different Gmail IDs both succeeded and the second overwrote the first | Atomic conditional update: each state change is a single UPDATE … WHERE token matches AND state is in the allowed source states for that target (sent: registered, retrying; failed: registered, retrying, failed; retrying: registered, failed; superseded: registered, failed, retrying), and the handler checks how many rows changed. On zero rows the record is re-read and the caller gets the idempotent 200 (same Gmail ID) or the 409 conflict (different ID). All pre-existing sequential behaviour is kept — idempotent repeat, conflict 409, supersede-of-sent 409. env.DB.batch() remains unused; atomicity rests on the single conditional UPDATE |
| 4 | Event reports loaded every event into memory and sliced the page afterwards, so totals and filtered counts were derived from the loaded list rather than paginated in SQL | Stored relation plus SQL pagination. A new events.signal_relation column (first/same/different/unknown) is stored at insert time by the pixel handler, evaluated in the same INSERT … SELECT … CASE statement against the rows already stored. Report queries now page with SQL LIMIT/OFFSET (one window-function query returns the event, receipt and additional pages) and take totals from separate COUNT queries: a token report runs 2 queries, and a batch or recipient report runs 4 queries regardless of size. Events created before v9 have no stored relation and are reported as unknown, counted only in the ‘all repeats’ mode. schema.sql carries the migration note (ALTER TABLE events ADD COLUMN signal_relation …) for a database created from the v8 schema; a fresh database from the v9 schema already has the column. The events_pagination / events_truncated disclosure still works; the truncated flag keeps its pre-existing meaning — true for any page past the first (a partial view) — while has_more and next_offset state whether more pages exist |
| 5 | Concurrent duplicate registrations were unsafe: two registrations for the same intended message could both pass the existence check, and the loser’s insert failed with HTTP 500 on the unique idempotency key | The register insert is wrapped so a unique-constraint error on idempotency_key re-reads the record by that key and returns the existing record (200, or 409 if it is sent or superseded) instead of HTTP 500. Any other insert error is still a real failure |
| 6 | A page size of zero was accepted: limit=0 or event_limit=0 returned an empty page with an unchanged next offset, so a client following the pagination could loop forever | Rejected: the parameter parser now treats any value of zero or below as invalid and falls back to the default (25 for limit, 500 for event_limit). offset=0 is unaffected and remains the valid first page |
| 7 | Message pagination had no stable order: the message queries ordered by created_at alone, and ties are real (a batch can share one timestamp), so pages could repeat or skip records between runs | Stable order everywhere: all four message-selection queries (batch page, batch events subquery, recipient page, recipient events subquery, through a shared page-subquery helper) now order by created_at ASC, id ASC. Event queries were already stable and remain observed_at ASC, id ASC |
| 8 | Partially genuine — still open. The review said the full Worker HTTP smoke suite should be completed before the live pilot, noting syntax checks and four router regression tests had passed but full integration testing was unverified | The premise understates the suite: it is full HTTP integration testing against a local Worker — 95 checks (0–25) across the routes — not syntax checks alone. The conclusion nevertheless holds: the suite has never run against a deployed Worker, the real daily expiry cron has never fired, the kill-switch 60-second timing has never been measured in production, and the after-deployment tests T1–T6 and T8–T11 are still unchecked. Two small local gaps are also recorded: the GET /api/kill-switch success response and the POST /api/settings success response have no smoke assertions (only their 400 cases), and unauthenticated checks cover only the register route. Finding 8 closes only after deployment (Cloudflare account, a real D1 database ID and the Worker secrets), re-running the full smoke suite against the deployed URL, and completing the after-deployment tests |

Validation for v9: the full local smoke suite passes 95/95, twice consecutively — checks 0–25, including new check 24 for findings 1–7 (17 assertions) and check 25 (scripts/node-atomicity-test.mjs, 16 assertions), whose stub-D1 tests cover findings 3 and 5. True concurrency there is simulated through stub hooks, not real parallel HTTP requests; the Worker-side guarantee is the conditional UPDATE in Finding 3. Covered by new test T21 in Section 5.1. Nothing is deployed; these are local results only.

## 4.10 Independent review register fixes in v10

The owner’s independent review register r1.0 (see Section 4.11) re-checked the v9 code and reproduced two further findings, F-15 and F-16, both High. Each was checked against the v9 helper code before any fix was accepted: the duplicate guard in Finding 1 of Section 4.9 only blocked on the Worker’s sent/superseded state, and the v9 preservation in Finding 2 only applied when the tracker could not be reached at all, not when it answered with an HTTP error. Both fixes in v10 are in the sending helper only (scripts/track_send.py); no Worker change was needed. This section records each finding, the fix exactly as built, and how it was checked.

| **#** | **Finding (register r1.0)** | **Fix in v10** |
| --- | --- | --- |
| F-15 | Local sent_pending re-registration: a message sitting in local state sent_pending could be registered again and generate send-ready HTML. The helper’s existing duplicate guard only fired when the Worker said the record was sent or superseded, but the Worker still holds a sent_pending message as registered, so it returned 200 and the HTML was written — risking a second send of a message that had already gone out, with its confirmation still unreconciled | Blocked locally in cmd_register. After a successful API response returns a token, and BEFORE reading the HTML body file or writing any output file, the helper loads the local records and checks the existing record for that token. If its state is sent_pending, sent or superseded, it refuses: it prints an error naming the local state and the Gmail ID if known, tells the user to reconcile the confirmation first (re-run mark-sent / mark-failed / supersede once the tracker is reachable — do not register again), returns 1, and leaves the local record and any existing output file untouched. A plain registered local record still re-registers normally (exit 0, HTML written, same token). Why the Worker’s 409 cannot fire for sent_pending: sent_pending means the Worker never received the confirmation, so the Worker still holds the record as registered and returns 200/duplicate, not 409 — which is why the local check, not the API, is the guard there. The v9 merge branch that preserved a sent_pending record through re-registration was removed — re-registration of a sent_pending record is now refused outright, not preserved-through |
| F-16 | HTTP 500 during mark-sent lost the supplied Gmail ID locally: the v9 fix preserved the outcome only when the tracker was unreachable. A 500 reply just errored out, leaving the local record as registered with no Gmail ID (state stays registered, ID stays null). The same gap existed in mark-failed and supersede | Preserved on any HTTP error, in cmd_mark_sent, cmd_mark_failed and cmd_supersede: ANY non-200 HTTP response (for example 500) is now routed through pending_confirmation, exactly as an unreachable tracker is. Two new local record fields are stored by record_confirmation_pending in both its existing-record and no-record branches, alongside the existing pending markers: tracker_status (the HTTP status, for example 500) and tracker_error (the tracker’s error text, for example “Internal error”). Re-running the same command once the tracker is responding normally confirms the outcome and clears all markers — clear_pending_confirmation now also pops tracker_status / tracker_error. The 409-conflict case is handled distinctly via a new mark_conflict helper: it does NOT overwrite the local Gmail ID or pending markers; it prints the tracker error, reads the tracker’s stored record back via GET /api/reports/token/<token> (the 409 body itself carries no stored Gmail ID — the error response is just {"error": message}), prints the stored state / Gmail ID / sent_at plus the local record’s state and Gmail ID, states the supplied value was NOT recorded locally, and returns 1 for manual reconciliation. If that report read itself fails, the conflict is still reported from the 409 alone. pending_confirmation gained an optional retry_hint parameter (default “once the tracker is reachable”; HTTP-error callers pass “once the tracker is responding normally”) and its kept-None message is now neutral — “Confirmation could not be recorded with the tracker; local record left unchanged” — so it reads correctly for both unreachable and HTTP-error cases. The exit-code contract is unchanged: 1 on failure, 0 on success |

Validation for v10: the full local smoke suite passes 103/103, twice consecutively — checks 0–26, including new check 26 for F-15 and F-16 (8 assertions: live-Worker F-15 refusal for a sent_pending record — exit 1, no HTML, record unchanged, refusal wording — and for a sent record, plus the plain-registered control — exit 0, HTML written, single record, same token — and one assertion running the mock script below). The new scripts/helper-error-test.py is stdlib only: it runs a mock tracker HTTP server on 127.0.0.1 and invokes the helper as a subprocess with a throwaway TRACKER_RECORDS_FILE, and carries 27 assertions — F-15 sent_pending / sent / registered cases (10), mark-sent / mark-failed / supersede HTTP 500 preservation plus re-run confirmation clearing all markers including tracker_status / tracker_error (12), and 409 conflicts on mark-sent (stored ID named in the output, record untouched) and mark-failed (5). Sensitivity check: running that mock script against a copy of the helper with both fixes reverted fails 10 of its 27 assertions — exactly the fixed behaviours — so the new tests are not vacuous. Covered by new test T22 in Section 5.1. Nothing is deployed; these are local results only.

## 4.11 Owner’s independent review register r1.0

This section records the owner’s independent review register so its findings, its open gate and its pilot recommendation stay visible in the design document itself, rather than only in the register file. The register is Review_Test_Register_v9_2026-12-01 (register r1.0, 1 December 2026), an independent review of the v9 code and document.

| **Item** | **Register record** |
| --- | --- |
| Findings | 16 findings in total: 14 CLOSED (F-01 to F-14) and 2 OPEN at the time of the register — F-15 and F-16, both High, both in v9. F-15: a local sent_pending message could be re-registered and generate send-ready HTML (reproduced with a mocked API response: exit 0, HTML exists). F-16: an HTTP 500 during mark-sent lost the supplied Gmail ID locally (reproduced: exit 1, state stays registered, ID stays null). Both are now fixed in v10 (see Section 4.10) |
| Validation gate V-01 | OPEN. The full HTTP smoke suite and the deployed real-email tests are not independently completed, and the pass counts quoted for the repository (including 103/103 in v10) are author-reported, not independently verified. The register’s latest independent tests were narrower: router 4/4 PASS, atomicity 16/16 PASS, and JavaScript / Python syntax PASS |
| Pilot recommendation | Resolve F-15 and F-16 and complete V-01 before live outreach. The first half is now done in v10; V-01 is not |
| What remains open | F-15 and F-16 are fixed in v10. V-01 and the original Finding 8 in Section 4.9 remain open, and both can only close after deployment — a Cloudflare account, a real D1 database ID and the Worker secrets — then re-running the full smoke suite against the deployed URL and completing the after-deployment tests in Section 5. No live outreach is tracked until that gate closes and the Stage 2 pilot in Section 6 is separately approved |

# 5. Testing

All testing uses the owner's own email addresses first — for example, sender@example.com and a personal test inbox — with the sending accounts sending to each other. No customer or outreach contact is used as a test recipient. The test cases are T1–T22 in Section 5.1; the acceptance rules in Section 5.2 state which of them must pass before the pilot.

## 5.1 Test cases

| **#** | **Test** | **Expected result** |
| --- | --- | --- |
| T1 | Send a tracked test email from a sending Gmail account to the owner's personal test inbox; open it with images on | Email arrives normally, appears in Sent with its Gmail message ID recorded against the send record, and at least one observed image request is recorded for the correct token within one minute |
| T2 | Open the same email again several times, in the same app and after clearing or changing clients where possible | The report still presents observed requests, not an open count. A repeat view may record a new request or none at all — mail-app, proxy or CDN caching can serve the image without contacting the Worker — and either outcome passes, provided the first observed time is unchanged and no report converts the request total into “opened N times” |
| T3 | Receive a tracked email and do not open it; leave it untouched in the inbox | No human open is inferred, whatever the data shows. An observed request may still be recorded — from Apple Mail Privacy Protection, the Gmail image proxy, a preview pane or a scanner — and the test passes only if such a request is reported as automatic or unknown, never as the recipient opening the email. A result of no request at all also passes |
| T4 | Open a tracked email with images blocked / turned off | No observed request is recorded, and the report says “no image request observed”, not “not opened” or “not read” |
| T5 | Open tracked emails in Gmail web, Gmail mobile, Apple Mail and Outlook | Behaviour in each app is recorded, including any automatic request by Apple Mail Privacy Protection or the Gmail image proxy, and any caching that suppresses repeat requests, so reports can be interpreted correctly |
| T6 | Receive the email through a security scanner or preview that loads images automatically (if available in testing) | The automatic request is visible in the data (for example, a request within seconds of delivery, before a plausible human view) and is flagged as likely automatic in reporting guidance |
| T7 | Alter one character of a token and request that address; also call the registration and reporting endpoints without the API key and with a wrong key | Nothing is recorded for the altered token, a blank 1×1 image is still returned, and both API calls are refused with 401 and create or reveal nothing |
| T8 | Forward a tracked email to another of the owner's inboxes and open it there | Any new request is recorded against the original message token and reported that way — as activity on a copy of that message — never attributed to the person the email was forwarded to, and never shown as a new recipient |
| T9 | Make D1 or the registration API unavailable, then send a test email | The email still sends, without a pixel, and the owner is told it carries no tracking. The helper records it locally with state untracked (recipient, subject, batch and message reference where known; a synthetic untracked-<16 hex> token when registration never produced one), prints that it was recorded locally as untracked because the tracker was unreachable, and still exits with code 1. An existing local record for the token is left unchanged. The helper side is covered automatically by smoke check 23 (see T20) |
| T10 | Check the plain-text version of a tracked email | No image, code or visible difference from an untracked email |
| T11 | Sender-side loads: after sending, verify the email in Sent using the no-load procedure in Section 4.2, then separately open the Sent copy with images on, and open an inbox preview that renders HTML | The no-load verification records no request. The deliberate Sent-folder view and preview are expected to be capable of requesting the pixel; any such requests are identified (by timing and by occurring before delivery to the recipient is plausible) and the reporting guidance flags sender-side requests instead of presenting them as recipient activity. If sender-side requests cannot be told apart in the data, that limit is written into the reporting guidance before the pilot |
| T12 | Send failures, retries and duplicates: force a send failure, retry it, register the same intended message twice with the same idempotency key, and attempt a retry after a successful send | The failed attempt leaves the record in failed with the reason stored; the retry reuses the same record and token through the retrying state and, on success, stores one Gmail message ID; the duplicate registration returns the existing token and creates no second record; and the retry-after-success is blocked, with no second email sent |
| T13 | Kill-switch timing: turn the kill switch on, wait, then request a previously sent pixel at intervals; repeat turning it off | The image is still returned without error throughout, no request is logged more than 60 seconds after the switch was turned on, and logging resumes after it is turned off. The measured time is recorded in the test note |
| T14 | Token expiry: create a test token with a short expiry, run the expiry job, then request its pixel and query its report | After expiry the pixel still returns the blank image, no new request is logged against a recipient, and the send record, recipient link and earlier request events for that token are gone from D1 |
| T15 | Repeat-view configuration: record a first request and at least two repeat requests for one test token, then run the same report in each mode in Section 4.6 — first only, all repeats, different-signal only, and with a per-message setting overriding the global default | The underlying events and the first observed time are identical in every run; only what the report shows changes, exactly as the mode table in Section 4.6 sets out, and each report names the mode and level that produced it. Switching a repeat to excluded hides it from that report without deleting the event |
| T16 | Second view on another device or app: open a test email in one of the owner's apps, then open the same email in a different app or on a different device of the owner's, and also forward it to another of the owner's inboxes and open it there | Characterisation test: whatever requests are recorded, they all stay on the original token. A request with a different user-agent / requesting-service signal may be shown as different-signal activity where Section 4.6 includes it; a request routed through the same proxy may show the same signal despite the different device, and a forwarded copy may show a different signal indistinguishable from a second device. The test passes only if no report claims a proven second device, a proven second person or the identity of a forwarded viewer |
| T17 | Review fixes (v7, Section 4.7): expire more than 100 tokens together; report a 25-message batch; register a duplicate for an already-sent message; repeat mark-sent with the same and with a conflicting Gmail message ID; and read a report whose events exceed one page | The expiry job deletes all expired tokens and their events in the one run; the batch report completes within the query limit and pages with limit/offset; the duplicate registration is blocked (409) with the Gmail message ID and sent time preserved and no send-ready HTML written by the helper; the repeated mark-sent with the same ID succeeds and the conflicting ID is rejected (409); and the paged report discloses truncation while its totals cover every event. Covered by smoke check 19 and by the automated 105-token expiry run in smoke check 20 |
| T18 | Router awaits async handlers (Section 4.7, Finding 6): a handler that rejects must be caught by the router and returned as a 500 JSON error, never escape as an unhandled promise rejection. Run scripts/node-router-test.mjs against the Worker code with a database stub that throws on every call | Register, token-report and kill-switch requests each return 500 with an Internal error JSON body; with a working database stub the same register request returns 201. Covered by scripts/node-router-test.mjs, run as smoke check 21 (4 assertions) |
| T19 | Helper report wording and event-pagination flags (Section 4.7, Finding 7): run the helper report for a token with more than one observed request, with --event-limit 1 and then with --event-offset 1 | The report prints ‘Included observed image requests’, lists events as included observed requests, discloses pagination (showing 1 of N, with totals covering all observed requests), and contains no ‘read receipt’ wording and no old receipt prefix. The second page (--event-offset 1) shows the next event with the same complete totals. Covered by smoke check 22 (6 assertions) |
| T20 | Supersede path and untracked recording (Section 4.8, audit M5): supersede a registered record; supersede a sent record; supersede an already-superseded record; supersede from failed and from retrying; run the helper supersede command; and run the helper against an unreachable tracker | Supersede from registered returns 200 with state superseded and a superseded_at timestamp; supersede from sent returns 409; supersede from superseded returns 409; supersede from failed and from retrying each returns 200. The helper supersede command sets the local record to superseded with superseded_at (and the reason where given) while preserving the Gmail message ID and sent time. Against an unreachable tracker the helper exits with code 1 and writes a local record with state untracked (recipient, subject, batch, message reference, synthetic untracked- token where registration never produced one), or leaves an existing local record unchanged. Covered by smoke check 23 (13 assertions). Note (v9): the last clause changed — a mark-sent, mark-failed or supersede confirmation that cannot reach the tracker no longer writes untracked; it preserves the outcome locally with pending-confirmation markers instead (Section 4.9, Finding 2), and check 23’s no-record mark-sent case now expects sent_pending |
| T21 | Independent review fixes (v9, Section 4.9): re-register a superseded message in the API and the helper; confirm a send, a failure and a supersede against an unreachable tracker, then re-run each once it is reachable; race two mark-sent confirmations with different Gmail IDs; page a multi-page event report; race two duplicate registrations; request limit=0 and event_limit=0; and page messages that share one created_at timestamp twice | The superseded re-registration returns 409 with the superseded details and the helper writes no tracked HTML; the unreachable-tracker send is preserved locally as sent_pending with its Gmail ID and pending markers, the failure and supersede keep their confirmed states with their reasons and markers, and re-running each command confirms it and clears the markers; exactly one of the racing confirmations applies and the loser gets the idempotent 200 (same ID) or 409 (different ID); event pages come from SQL with complete totals from separate counts on every page; the raced duplicate registration returns the existing record, never a 500; zero page sizes fall back to the defaults while offset=0 still works; and the two paging runs return the identical complete order (created_at, then id). Covered by smoke check 24 (17 assertions) and check 25, scripts/node-atomicity-test.mjs (16 assertions, stub-D1) |
| T22 | Independent review register fixes (v10, Section 4.10, findings F-15/F-16): re-register a message whose local record is sent_pending, sent, superseded and plain registered; confirm a send, a failure and a supersede against a tracker returning HTTP 500, then re-run each once it is responding normally; and confirm a send and a failure against a tracker returning 409 | The sent_pending, sent and superseded re-registrations are refused locally (exit 1, no HTML written, local record and any existing output file untouched, refusal naming the local state and Gmail ID if known and telling the user to reconcile the confirmation first and not register again); the plain registered record still re-registers normally (exit 0, HTML written, same token, single record). Each HTTP 500 mark call exits 1 and preserves the outcome locally with the pending markers plus tracker_status 500 and tracker_error “Internal error”; re-running each command confirms it and clears all markers including tracker_status / tracker_error. Each 409 exits 1, leaves the local record untouched (no Gmail ID or markers overwritten), and reports the conflict with the tracker’s stored state / Gmail ID / sent_at read back from a token report, stating the supplied value was not recorded locally. The exit-code contract is unchanged: 1 on failure, 0 on success. Covered by smoke check 26 (8 assertions) and scripts/helper-error-test.py (27 assertions, mock tracker on 127.0.0.1) |

## 5.2 Acceptance criteria

- T1, T4, T7, T10, T12, T13, T14, T15, T17, T18, T19, T20, T21 and T22 must pass exactly as described. Any failure stops the pilot until it is fixed and retested.

- T2, T3, T5, T6, T8, T11 and T16 are characterisation tests: they pass by documenting what actually happens — caching, automatic requests, forwarded copies, sender-side requests and same- or different-signal repeats — and by showing that reports describe it as observed requests against a token. A test that “fails” because a repeat view recorded nothing, or an unopened email recorded an automatic request, is a pass for the design and a required note in the reporting guidance, not a defect to be engineered away.

- No test email is sent to anyone other than the owner's own addresses during testing.

- The owner sees a sample report for the test emails — worded in observed requests, attributed to tokens — and approves its wording before any live batch is tracked.

# 6. Deployment

## 6.1 Prerequisites

- The owner's approval of this document, including the decisions in Section 4.5.

- Access to a Cloudflare account he controls, and to a domain he controls if a custom tracking subdomain is used.

- The existing Gmail connections for the sending accounts working as they do today — deployment changes nothing about how emails are sent, apart from adding the pixel when tracking is switched on.

## 6.2 Rollout steps

1. **Stage 1 — Build and internal test. **Deploy the Worker and store, run every test in Section 5.1 against the owner's own inboxes, and fix anything that fails.

1. **Stage 2 — Pilot. **Track one small, named batch that the owner approves. Check the first observed requests against reality with the owner, and confirm the report wording.

1. **Stage 3 — Normal use. **Tracking is available for outreach the owner asks to track. It is still switched on deliberately per batch, not silently for all mail.

1. **At each stage: **confirm the kill switch works and measure that it takes effect within 60 seconds, confirm running usage is still inside the free tier, confirm the expiry job is deleting tokens on schedule, and record the stage outcome before moving on.

## 6.3 After go-live

- Check reports only when the owner asks, or as part of an inbox check they have already approved — no new monitoring routine is created by this deployment.

- Let the daily expiry job delete tokens and their linked records at the retention date, and spot-check monthly that expired tokens are actually gone from D1. Cloudflare's own platform logs are outside this deletion (see Section 4.4).

- Verify sends in Sent with the no-load procedure in Section 4.2, so routine verification does not create sender-side requests.

- Re-check free-tier limits and the Worker's error rate if sending volume grows well beyond current outreach rounds.

- If a recipient ever asks how they were tracked or asks not to be contacted, honour the existing unsubscribe and do-not-email handling immediately and tell the owner.

# 7. Rollback

## 7.1 When to roll back

- Tracked emails are delayed, rejected or land in spam noticeably more than untracked emails.

- Observed requests are recorded for the wrong token, or records appear that no sent email and no Gmail message ID explains.

- A duplicate email is sent, or a retry creates a second token for the same intended message — the duplicate protection in Section 4.2 has failed.

- The tracker is unavailable repeatedly, or usage approaches a free-tier limit that could interrupt it.

- The owner asks for tracking to stop, for any reason. No justification is needed.

## 7.2 Rollback steps

1. **Stop logging (effective within 60 seconds). **Activate the kill switch through the endpoint in Section 4.2. The Worker keeps returning the 1×1 image, so emails already sent still display cleanly, but no new requests are logged once the flag has taken effect — within 60 seconds of the change. Note the time the switch was set: a request logged inside that window does not mean the rollback failed.

1. **Stop embedding (next send onwards). **Switch tracking off in the sending flow, so no new registrations are made. New emails are built exactly as they were before this project, with no pixel. Any send record left in registered, failed or retrying is superseded with the supersede command — track_send.py supersede --token <token> (POST /api/messages/{token}/superseded) — so it cannot be sent later by accident. Sent records cannot be superseded and need no action.

1. **Verify. **Wait at least 60 seconds after step 1, then request a previously sent pixel and confirm nothing new is logged. Send an untracked test email to the owner's own inbox and confirm it arrives and appears in Sent with no tracking image in the body, verifying it with the no-load procedure so the check itself records nothing.

1. **Decide on the data. **On the owner's instruction, export the records for their files and delete them from D1, or keep them until each token's expiry date, when the expiry job deletes them. Deletion, if chosen, covers send records, recipient links and observed-request events together. It cannot delete Cloudflare's own platform logs (see Section 4.4), and the owner is told that plainly if they ask for full deletion.

1. **Remove the service (optional, final step). **If the project is abandoned rather than paused, remove the Worker route and the tracking subdomain record, and delete the D1 database. Emails already sent may then show a blank space where the image was, which is why this step comes last and only on an explicit instruction.

| **Reassurance: **rollback never requires recalling or resending an email. Sent emails stay sent; the first two steps simply stop all new tracking. |
| --- |

## 7.3 Returning after a rollback

Tracking stays off until the owner asks for it again. Before it is switched back on, the fault that caused the rollback is identified, the relevant tests from Section 5.1 are rerun against their own inboxes, and they approve the restart.

# 8. Risks, limits and cost

| **Risk or limit** | **What it means in practice** |
| --- | --- |
| Images blocked | A recipient who reads with images off records no request. “No image request observed” never means “not opened” or “not read” |
| Caching hides repeat views | Mail apps, image proxies and CDNs may serve a cached copy of the 1×1 image, so re-opening an email can produce no new request at all. Cache-control headers discourage this but cannot prevent it. The observed-request count is therefore not an open count, in either direction, and is never reported as one |
| Automatic loads on unopened mail | Apple Mail Privacy Protection, the Gmail image proxy, preview panes and security scanners can request the image for an email nobody has opened — sometimes before, or without, any human view. An observed request on its own does not show that anyone opened the email |
| Apple Mail Privacy Protection | Apple may load the image automatically, sometimes before the person opens the mail, so a request may be early, automatic, or routed through Apple's servers |
| Gmail and other image proxies | The request may come from a proxy server, so the mail app, timing and location signals can describe the proxy, not the recipient or their device |
| Security scanners | Some business mail systems load images to scan them, creating a request within seconds of delivery |
| Forwarding | A forwarded copy keeps the original token, because the image address is inside the message. Later requests are attributed to that message token — they show a copy of the message was rendered — and say nothing reliable about who viewed it. They are never reassigned to the person the email was forwarded to |
| Repeat views and second devices | A second view may record no new request (caching), the same signal (same app, or a shared proxy masking a different device), or a different signal (different app or device, a proxy change, or a forwarded copy). The Section 4.6 setting controls only whether such repeats appear in a report; it cannot make the underlying signal identify a device or a person |
| Sender-side and preview loads | Opening the message in Sent, or any preview that renders the HTML, can request the pixel from the sender's own client and look like recipient activity. The no-load verification procedure in Section 4.2 exists to avoid creating these, and T11 tests how far they can be told apart |
| Send failures and retries | A send can fail after registration, or appear to fail after Gmail accepted it. Without the states, Gmail message ID and idempotency key in Section 4.2, a retry could send a duplicate or mint a second token for one message; with them, the retry reuses the one record |
| Cloudflare processing and logs | Cloudflare receives every pixel request and stores the D1 records, and keeps its own infrastructure logs on its own retention schedule. Deleting expired tokens from D1 (Section 2.2) does not delete those platform logs — see Section 4.4 |
| Deliverability | Any tracking image can, in principle, affect filtering. The staged rollout and rollback triggers in Sections 6 and 7 exist to catch this early |
| Free-tier change | Free limits and terms can change. Usage and terms are rechecked at deployment and if volume grows; a paid tier is never started without the owner's approval |

Cost: the design is intended to run at $0 on Cloudflare's free tier at current outreach volumes — a handful of image requests per email sent. The exact free allowances must be confirmed on Cloudflare's current pricing and limits pages during setup, and this document does not promise a specific allowance. The only other cost is setup and testing time. No subscription is started by this plan.

# Next step

The plan and the four decisions in Section 4.5 are approved, the repeat-view default in Section 4.6 is confirmed, and the Stage 1 code is built and locally tested, including the four-mode repeat-view configuration in Section 4.6, the seven review fixes in Section 4.7 and the alignment fixes in Section 4.8, the independent-review fixes in Section 4.9 and the register fixes in Section 4.10 (103/103 local smoke checks passing, checks 0–26). Finding 8 in Section 4.9 and validation gate V-01 in Section 4.11 remain open and close only after deployment. The next action is deployment only: once Cloudflare account access is available, deploy the Worker and store and run the Section 5 tests (T1–T22) entirely between the owner's own inboxes. No outreach email is tracked until the pilot in Stage 2 is separately approved.
