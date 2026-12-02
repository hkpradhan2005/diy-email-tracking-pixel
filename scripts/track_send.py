#!/usr/bin/env python3
"""Muse-side helper for the DIY email tracking pixel.

This script NEVER sends email. It only:
  * registers a message with the tracker API (server-side token generation),
  * builds an HTML body with the tracking pixel <img> appended,
  * records the send state + Gmail message ID in a local JSON file,
  * marks records superseded (rollback) via the tracker API,
  * records a message locally as untracked when the tracker cannot be
    reached, so the email is not lost from the sending flow's own notes,
  * queries observed-request reports, and toggles the kill switch.
  * reads/sets the global default repeat-view choices (settings), which
    decide whether repeat requests for a message appear in its report
    when the message itself was registered without explicit choices and
    its batch has no setting.

Repeat views (design document Section 4.6): two independent
include/exclude choices — repeats with the SAME request signal as an
earlier request, and repeats with a DIFFERENT signal. The four modes
they produce are first-only, same-signal-only, different-signal-only
(the global default) and all. Set per message at registration, per
batch (batch-settings command), or globally (settings command); most
specific wins. Reports can also override the choices at report time.
Events are ALWAYS logged in full regardless of the setting — the setting
only changes what reports show. A different signal is only a clue: it
could be a second device, a different app, a proxy change or a forwarded
copy, and those cannot be told apart, so no repeat is ever reported as
a proven second device, second person or forwarded viewer.

Actual sending stays with the Gmail CLI flow (draft -> send -> verify in
Sent). After `register`, use the produced HTML file as the --body of the
Gmail draft/send command (with --html), then call `mark-sent` (or
`mark-failed`) with the Gmail message ID from the Sent verification.

Configuration (environment, or --base-url / --api-secret flags):
  TRACKER_BASE_URL    e.g. https://email-tracking-pixel.<account>.workers.dev
                      (or http://localhost:8787 for local wrangler dev)
  TRACKER_API_SECRET  Bearer token for the tracker API. Never print it.

Local records: sent/records.json next to this script (one entry per token).
No real email addresses are hard-coded here; pass them as arguments.
"""

import argparse
import http.client
import json
import os
import sys
import time
import urllib.request
import urllib.error

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Local records file. Overridable with TRACKER_RECORDS_FILE so tests can
# use a throwaway file instead of the real sent/records.json.
RECORDS_FILE = os.environ.get(
    "TRACKER_RECORDS_FILE", os.path.join(BASE_DIR, "sent", "records.json")
)

PIXEL_IMG_TEMPLATE = (
    '<img src="{pixel_url}" width="1" height="1" alt="" '
    'style="display:none!important;visibility:hidden;max-height:0;max-width:0;opacity:0;" />'
)


def api_request(base_url, secret, method, path, payload=None):
    url = base_url.rstrip("/") + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    # F-20 (v14): retry ONCE after a 1-second pause when the request
    # never reaches the tracker (transport failure). Two consecutive
    # live v13 smoke re-runs failed on different checks (104/7 then
    # 106/5) because the reply to a call was lost — the request had
    # landed server-side, but the response never arrived, so the local
    # record stayed pending/untracked and the next step failed. The
    # retry is safe only because every mutating endpoint is idempotent
    # under an identical repeat: register with the same idempotency
    # key returns the existing record (200/duplicate, or 409 if it is
    # already sent/superseded); mark-sent with the same Gmail ID
    # returns the idempotent 200; mark-failed from failed returns 200;
    # supersede of an already-superseded record returns the idempotent
    # 200 with the stored timestamp. Only a transport failure retries
    # — an HTTP response (4xx/5xx) is a real answer from the Worker
    # and is returned at once, exactly as before. If both attempts
    # fail, the caller sees the same unreachable result as before.
    last_error = None
    for attempt in (1, 2):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", "Bearer " + secret)
        # F-18 (v12): send an explicit, ordinary User-Agent. Python's
        # default (Python-urllib/3.x) is rejected by Cloudflare's edge
        # with HTTP 403 error 1010 on the live workers.dev endpoint, so
        # the helper could not register against the deployed Worker at all
        # (local runs never saw this: they hit wrangler dev on localhost).
        req.add_header("User-Agent", "diy-email-tracking-pixel/1.0")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                body = json.loads(e.read().decode("utf-8"))
            except Exception:
                body = {"error": "HTTP %s" % e.code}
            return e.code, body
        except urllib.error.URLError as e:
            last_error = "Could not reach tracker at %s: %s" % (url, e.reason)
        except (http.client.HTTPException, OSError) as e:
            # F-19 (v13): a connection dropped mid-request (for example
            # http.client.RemoteDisconnected, seen three times against the
            # live Worker in the v12 smoke re-run) is not wrapped in
            # URLError — it propagates raw and crashed the helper with a
            # traceback. Treat it exactly as an unreachable tracker: the
            # callers already preserve the outcome locally with pending
            # markers (mark-sent / mark-failed / supersede) or record the
            # message locally as untracked (register).
            last_error = "Could not reach tracker at %s: %s" % (url, e)
        if attempt == 1:
            time.sleep(1)
    return None, {"error": last_error}


def load_records():
    if not os.path.exists(RECORDS_FILE):
        return []
    with open(RECORDS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_records(records):
    os.makedirs(os.path.dirname(RECORDS_FILE), exist_ok=True)
    with open(RECORDS_FILE, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2, ensure_ascii=False)
        f.write("\n")


def find_record(records, token):
    for r in records:
        if r.get("token") == token:
            return r
    return None


def record_untracked(token, context=None):
    """Record a message locally as untracked because the tracker API was
    unreachable (audit M5 / T9). The email, if sent, carries no pixel,
    so there is no tracker state to reconcile later — this local record
    is the sending flow's own note of it.

    If a local record already exists for the token, nothing is written:
    its state is the last known tracker state and must not be
    overwritten by a failed update attempt. Returns the new record, or
    None when an existing record was kept.
    """
    records = load_records()
    if token and find_record(records, token) is not None:
        return None
    entry = {
        "token": token,
        "recipient": None,
        "subject": None,
        "sending_account": None,
        "batch": None,
        "message_ref": None,
        "state": "untracked",
        "gmail_message_id": None,
        "sent_at": None,
        "untracked_reason": "tracker unreachable",
    }
    if context:
        for key, value in context.items():
            if value is not None:
                entry[key] = value
    records.append(entry)
    save_records(records)
    return entry


def record_confirmation_pending(token, outcome):
    """Record locally that a Gmail send outcome could not be confirmed
    with the tracker (review Finding 2, v9). The outcome — the Gmail
    message ID for a send, the failure reason, the supersede reason —
    is preserved on the local record together with a
    confirmation_pending marker, so it is never lost when the tracker
    is unreachable. This is a LOCAL records.json matter only: the
    Worker has no pending state.

    - Existing record in a non-terminal state: outcome fields are
      stored. A successful send moves the record to the local-only
      state 'sent_pending'; failed / supersede attempts keep the
      record's state and only add the pending marker (plus
      pending_state for a failed attempt that was retrying).
    - Existing record already 'sent' or 'superseded' (terminal,
      confirmed): left unchanged — a failed confirmation cannot
      overwrite a confirmed outcome.
    - Existing record already 'sent_pending': left unchanged — the
      first unconfirmed send details are kept.
    - No record: a new record is created (sent_pending for a send,
      failed for a failed attempt, superseded for a supersede).
    Returns the record, or None when an existing record was kept.
    """
    records = load_records()
    existing = find_record(records, token) if token else None
    action = outcome.get("action")
    if existing is not None:
        state = existing.get("state")
        if state in ("sent", "superseded", "sent_pending"):
            return None
        if action == "sent":
            existing["state"] = "sent_pending"
            existing["gmail_message_id"] = outcome.get("gmail_message_id")
        elif action == "failed":
            existing["failure_reason"] = outcome.get("failure_reason")
            existing["pending_state"] = "retrying" if outcome.get("retrying") else "failed"
        elif action == "superseded":
            existing["superseded_reason"] = outcome.get("superseded_reason")
        existing["confirmation_pending"] = True
        existing["pending_action"] = action
        # v10 (F-16): when the confirmation failed with an HTTP error
        # from the tracker (not just unreachable), keep the status and
        # the tracker's error text with the pending markers so the
        # failure is diagnosable from the local record alone.
        if outcome.get("tracker_status") is not None:
            existing["tracker_status"] = outcome["tracker_status"]
        if outcome.get("tracker_error") is not None:
            existing["tracker_error"] = outcome["tracker_error"]
        save_records(records)
        return existing
    entry = {
        "token": token,
        "recipient": outcome.get("recipient"),
        "subject": outcome.get("subject"),
        "sending_account": outcome.get("sending_account"),
        "batch": outcome.get("batch"),
        "message_ref": outcome.get("message_ref"),
        "state": "untracked",
        "gmail_message_id": None,
        "sent_at": None,
        "confirmation_pending": True,
        "pending_action": action,
    }
    if outcome.get("tracker_status") is not None:
        entry["tracker_status"] = outcome["tracker_status"]
    if outcome.get("tracker_error") is not None:
        entry["tracker_error"] = outcome["tracker_error"]
    if action == "sent":
        entry["state"] = "sent_pending"
        entry["gmail_message_id"] = outcome.get("gmail_message_id")
    elif action == "failed":
        entry["state"] = "failed"
        entry["failure_reason"] = outcome.get("failure_reason")
        entry["pending_state"] = "retrying" if outcome.get("retrying") else "failed"
    elif action == "superseded":
        entry["state"] = "superseded"
        entry["superseded_reason"] = outcome.get("superseded_reason")
    records.append(entry)
    save_records(records)
    return entry


def clear_pending_confirmation(rec):
    """Clear a record's confirmation-pending markers after the tracker
    has confirmed the outcome (v9, Finding 2). Also clears the
    tracker-error fields a v10 (F-16) failed confirmation stored."""
    rec.pop("confirmation_pending", None)
    rec.pop("pending_action", None)
    rec.pop("pending_state", None)
    rec.pop("tracker_status", None)
    rec.pop("tracker_error", None)


def pending_confirmation(resp, token, outcome, retry_hint="once the tracker is reachable"):
    """Shared handling for a mark call whose outcome could not be
    confirmed with the tracker (review Finding 2, v9; extended to HTTP
    errors in v10, F-16): print the error, preserve the outcome
    locally with a confirmation-pending marker — never 'untracked'
    over an existing record — and return exit code 1 so callers still
    notice the failure. Re-run the same command to confirm once the
    tracker is reachable (or responding normally, for an HTTP error);
    a successful confirmation clears the pending markers. The
    `retry_hint` only changes the wording of that instruction."""
    print("ERROR: " + resp["error"], file=sys.stderr)
    kept = record_confirmation_pending(token, outcome)
    if kept is None:
        existing = find_record(load_records(), token)
        print(
            "Confirmation could not be recorded with the tracker; local "
            "record left unchanged (state %s). No tracker state was changed."
            % (existing.get("state") if existing else "none"),
            file=sys.stderr,
        )
    else:
        action = outcome.get("action")
        if action == "sent":
            detail = "Gmail message ID %s preserved" % outcome.get("gmail_message_id")
        elif action == "failed":
            detail = "failure reason preserved"
        else:
            detail = "supersede reason preserved"
        print(
            "Recorded locally in %s as %s with confirmation pending "
            "(%s). Re-run the same command %s."
            % (RECORDS_FILE, kept["state"], detail, retry_hint),
            file=sys.stderr,
        )
    return 1


def tracker_error_text(resp):
    """Error text from a tracker error body ({"error": ...}), for
    storage on a pending record (v10, F-16). Falls back to the raw
    body when it carries no error field."""
    if isinstance(resp, dict):
        return resp.get("error") or str(resp)
    return str(resp)


def mark_conflict(base_url, secret, token, resp, supplied, action=None):
    """Handle a 409 from a mark call (v10, F-16). A 409 means the
    tracker already holds an outcome for this token that conflicts
    with the one just supplied — a different Gmail message ID, or a
    state the requested move cannot come from. Never overwrite the
    local record with the conflicting value: print the tracker error,
    the tracker's stored record (state, Gmail message ID, sent at)
    read back from a token report, and the local record's state and
    Gmail ID, then return exit code 1 for manual reconciliation. The
    409 body itself carries no stored Gmail ID, so the report read is
    how the stored ID is learned; if that read also fails, the
    conflict is still reported from the 409 alone.

    v11 (F-17): one exception — when the attempted action was
    supersede and the token report shows the tracker already holds
    the record superseded, the local record is reconciled to
    superseded with the server timestamp and the pending markers
    cleared, and 0 is returned. This is defence in depth for a
    tracker that predates the idempotent-supersede fix: a current
    tracker answers the retry with the idempotent 200 instead of
    409, so this path never fires against it. The reconcile is
    scoped to supersede only — a 409 on mark-sent / mark-failed
    still leaves the local record untouched."""
    print("ERROR: tracker rejected the confirmation (%s)" % tracker_error_text(resp), file=sys.stderr)
    status, report = api_request(base_url, secret, "GET", "/api/reports/token/%s" % token)
    if status == 200 and isinstance(report, dict):
        print(
            "Tracker record for this token: state %s, Gmail message ID %s, sent at %s."
            % (report.get("state"), report.get("gmail_message_id"), report.get("sent_at")),
            file=sys.stderr,
        )
        if action == "superseded" and report.get("state") == "superseded":
            records = load_records()
            local = find_record(records, token)
            if local is not None:
                clear_pending_confirmation(local)
                local["state"] = "superseded"
                if report.get("superseded_at"):
                    local["superseded_at"] = report["superseded_at"]
                if report.get("superseded_reason"):
                    local["superseded_reason"] = report["superseded_reason"]
                save_records(records)
            print(
                "The tracker already holds this record superseded "
                "(superseded at %s); the local record was reconciled to "
                "superseded and the pending markers cleared."
                % report.get("superseded_at"),
                file=sys.stderr,
            )
            if local is None:
                print("No local record for this token — nothing updated locally.", file=sys.stderr)
            return 0
    else:
        print(
            "Could not read the tracker record to compare (HTTP %s)."
            % (status if status is not None else "unreachable"),
            file=sys.stderr,
        )
    local = find_record(load_records(), token)
    if local is not None:
        print(
            "Local record: state %s, Gmail message ID %s."
            % (local.get("state"), local.get("gmail_message_id")),
            file=sys.stderr,
        )
    if supplied:
        print("Supplied %s was NOT recorded locally." % supplied, file=sys.stderr)
    print(
        "Local record left unchanged — reconcile manually (check which "
        "Gmail message ID is the real send, then re-run the matching "
        "mark command or correct the record).",
        file=sys.stderr,
    )
    return 1


def unreachable_tracker(resp, token, context=None):
    """Shared handling for a REGISTER call the tracker could not be
    reached for: print the error, record the message locally as
    untracked (unless a local record already exists, which is kept),
    and return exit code 1 so callers still notice the failure.
    Mark calls (mark-sent / mark-failed / supersede) do NOT use this
    any more — they use pending_confirmation (Finding 2, v9), because
    a send outcome must never be relabelled untracked."""
    print("ERROR: " + resp["error"], file=sys.stderr)
    if record_untracked(token, context) is None:
        existing = find_record(load_records(), token)
        print(
            "Tracker unreachable; local record left unchanged (state %s). "
            "No tracker state was changed." % existing.get("state"),
            file=sys.stderr,
        )
    else:
        print(
            "Recorded locally as untracked in %s because the tracker was "
            "unreachable (the email, if sent, carries no pixel)."
            % RECORDS_FILE,
            file=sys.stderr,
        )
    return 1


REPEAT_MODES = {
    # mode name -> (include same-signal repeats, include different-signal repeats)
    "first-only": (False, False),
    "same-signal-only": (True, False),
    "different-signal-only": (False, True),
    "all": (True, True),
}


def mode_name(include_same, include_different):
    for name, (same, different) in REPEAT_MODES.items():
        if same == include_same and different == include_different:
            return name
    return "custom"


def cmd_register(args):
    payload = {
        "sending_account": args.account,
        "recipient": args.recipient,
        "batch": args.batch,
        "message_ref": args.message_ref,
    }
    # Per-message repeat-view choices (Section 4.6). Omit a field entirely
    # to let it fall back to the batch setting, then the global default.
    if args.include_same is not None:
        payload["include_repeat_same_signal"] = args.include_same
    if args.include_different is not None:
        payload["include_repeat_different_signal"] = args.include_different
    status, resp = api_request(
        args.base_url,
        args.api_secret,
        "POST",
        "/api/messages",
        payload,
    )
    if status is None:
        # No tracker token exists yet (registration never reached the
        # Worker). Record the attempt locally under a synthetic token
        # so the untracked email stays findable in the local records.
        synthetic = "untracked-" + os.urandom(8).hex()
        return unreachable_tracker(resp, synthetic, {
            "recipient": args.recipient,
            "subject": args.subject,
            "sending_account": args.account,
            "batch": args.batch,
            "message_ref": args.message_ref,
        })
    if status == 409 and resp.get("blocked"):
        # v9 (Finding 1): the Worker blocks re-registration of sent
        # and superseded messages. No tracked HTML is written and the
        # local record is left unchanged.
        # Note (v10, F-15): this branch cannot fire for a sent_pending
        # local record — sent_pending means the Worker never received
        # the confirmation, so the Worker still holds the record as
        # "registered" and returns 200/duplicate, not 409. That case
        # is caught by the local-state check below, once the token is
        # known.
        if resp.get("state") == "sent":
            print("ERROR: this message is already sent (Gmail message ID %s, sent at %s); "
                  "duplicate registration blocked — no tracked HTML was written and the "
                  "local record was left unchanged." % (resp.get("gmail_message_id"), resp.get("sent_at")),
                  file=sys.stderr)
        else:
            print("ERROR: this message is superseded (superseded at %s%s); "
                  "duplicate registration blocked — no tracked HTML was written and the "
                  "local record was left unchanged." % (resp.get("superseded_at"),
                  "; reason: %s" % resp.get("superseded_reason") if resp.get("superseded_reason") else ""),
                  file=sys.stderr)
        return 1
    if status not in (200, 201):
        print("ERROR: registration failed (%s): %s" % (status, resp), file=sys.stderr)
        return 1

    # Fix (Finding 3, helper side): never build send-ready HTML for
    # an already-sent message, even if an older Worker returned 200
    # for it. The current Worker returns 409 for this case (handled
    # above), but this guard keeps the helper safe on its own and
    # preserves the original Gmail ID / sent time locally. v9
    # (Finding 1): superseded is blocked the same way — a superseded
    # message will never be sent, so no tracked HTML for it either.
    if resp.get("duplicate") and resp.get("state") in ("sent", "superseded"):
        if resp.get("state") == "sent":
            print("ERROR: this message is already sent (Gmail message ID %s, sent at %s); "
                  "duplicate registration blocked — no tracked HTML was written and the "
                  "local record was left unchanged." % (resp.get("gmail_message_id"), resp.get("sent_at")),
                  file=sys.stderr)
        else:
            print("ERROR: this message is superseded (superseded at %s%s); "
                  "duplicate registration blocked — no tracked HTML was written and the "
                  "local record was left unchanged." % (resp.get("superseded_at"),
                  "; reason: %s" % resp.get("superseded_reason") if resp.get("superseded_reason") else ""),
                  file=sys.stderr)
        return 1

    token = resp["token"]
    pixel_url = resp["pixel_url"]

    # v10 (F-15): the Worker can return 200/duplicate for a message
    # whose send was already recorded locally as sent_pending — the
    # Worker still holds it as "registered" because the confirmation
    # never reached it, so neither the 409 branch nor the
    # duplicate-state guard above fires. Re-registering would write
    # fresh send-ready HTML for a message that was already sent. Check
    # the LOCAL record before reading or writing any file: a local
    # record in a terminal state (sent, superseded) or with an
    # unconfirmed send (sent_pending) blocks registration. A plain
    # "registered" record is fine — the message was never sent, so
    # re-registration is the normal duplicate path. The local record
    # and any existing output file are left untouched.
    local_existing = find_record(load_records(), token)
    if local_existing is not None and local_existing.get("state") in ("sent_pending", "sent", "superseded"):
        state = local_existing.get("state")
        gmail_id = local_existing.get("gmail_message_id")
        if state == "sent_pending":
            print("ERROR: this message was already sent locally (state sent_pending%s); "
                  "reconcile the confirmation first — re-run mark-sent (or mark-failed / "
                  "supersede) once the tracker is reachable — and do not register again. "
                  "No tracked HTML was written and the local record was left unchanged."
                  % (", Gmail message ID %s" % gmail_id if gmail_id else ""), file=sys.stderr)
        elif state == "sent":
            print("ERROR: this message is already sent locally (Gmail message ID %s); "
                  "duplicate registration blocked — no tracked HTML was written and the "
                  "local record was left unchanged." % gmail_id, file=sys.stderr)
        else:
            print("ERROR: this message is superseded locally; duplicate registration "
                  "blocked — no tracked HTML was written and the local record was left "
                  "unchanged.", file=sys.stderr)
        return 1

    with open(args.html_body_file, "r", encoding="utf-8") as f:
        html = f.read()
    img = PIXEL_IMG_TEMPLATE.format(pixel_url=pixel_url)
    if "</body>" in html.lower():
        # Insert just before the closing </body> (case-insensitive).
        idx = html.lower().rfind("</body>")
        tracked_html = html[:idx] + img + "\n" + html[idx:]
    else:
        tracked_html = html + "\n" + img + "\n"
    with open(args.out_html, "w", encoding="utf-8") as f:
        f.write(tracked_html)

    records = load_records()
    existing = find_record(records, token)
    entry = {
        "token": token,
        "pixel_url": pixel_url,
        "recipient": args.recipient,
        "subject": args.subject,
        "sending_account": args.account,
        "batch": args.batch,
        "message_ref": args.message_ref,
        "state": resp.get("state", "registered"),
        "repeat_setting": resp.get("repeat_setting"),
        "duplicate_registration": resp.get("duplicate", False),
        "expires_at": resp.get("expires_at"),
        "gmail_message_id": None,
        "sent_at": None,
    }
    if existing is None:
        records.append(entry)
    else:
        # Preserve Gmail ID and sent time from the existing local
        # record — a duplicate registration must never overwrite
        # them with empty values (Finding 3).
        if existing.get("gmail_message_id"):
            entry["gmail_message_id"] = existing["gmail_message_id"]
        if existing.get("sent_at"):
            entry["sent_at"] = existing["sent_at"]
        if existing.get("state") == "sent":
            entry["state"] = "sent"
        # v10 (F-15): a sent_pending record never reaches this merge —
        # registration is refused above, before any HTML is written,
        # so there is no re-registration branch to preserve here. The
        # refusal keeps the sent_pending state and its pending markers
        # exactly as they were.
        existing.update(entry)
    save_records(records)

    print("Registered%s: token %s" % (" (duplicate — existing token returned)" if resp.get("duplicate") else "", token))
    print("Pixel URL: " + pixel_url)
    setting = resp.get("repeat_setting") or {}
    print("Repeat-view setting: mode %s (level %s; same-signal %s, different-signal %s)" % (
        setting.get("mode", "?"), setting.get("level", "?"),
        "included" if setting.get("include_same_signal") else "excluded",
        "included" if setting.get("include_different_signal") else "excluded",
    ))
    print("Tracked HTML written to: " + args.out_html)
    print("Local record saved to: " + RECORDS_FILE)
    print()
    print("Next: send the email with the Gmail CLI using the tracked HTML as the")
    print("body (draft -> send -> verify in Sent), then record the outcome:")
    print("  python3 scripts/track_send.py mark-sent --token %s --gmail-message-id <gmail-id>" % token)
    print("  (or mark-failed --token %s --reason \"...\" if the send fails)" % token)
    return 0


def cmd_mark_sent(args):
    status, resp = api_request(
        args.base_url,
        args.api_secret,
        "POST",
        "/api/messages/%s/sent" % args.token,
        {"gmail_message_id": args.gmail_message_id},
    )
    if status is None:
        # Review Finding 2 (v9): the Gmail send has already succeeded,
        # so the Gmail ID must not be lost. Preserve it locally with a
        # confirmation-pending marker; never write 'untracked' over the
        # existing record.
        return pending_confirmation(
            resp,
            args.token,
            {"action": "sent", "gmail_message_id": args.gmail_message_id},
        )
    if status == 409:
        # v10 (F-16): the tracker already holds a different Gmail ID
        # for this token. Do not overwrite the local record — report
        # the conflict and the stored ID for manual reconciliation.
        return mark_conflict(
            args.base_url, args.api_secret, args.token, resp,
            "Gmail message ID %s" % args.gmail_message_id,
        )
    if status != 200:
        # v10 (F-16): an HTTP error from the tracker (e.g. 500) must
        # preserve the outcome locally exactly as an unreachable
        # tracker does, with the HTTP status and the tracker's error
        # text recorded alongside the pending markers.
        return pending_confirmation(
            {"error": "tracker returned HTTP %s: %s" % (status, tracker_error_text(resp))},
            args.token,
            {"action": "sent", "gmail_message_id": args.gmail_message_id,
             "tracker_status": status, "tracker_error": tracker_error_text(resp)},
            retry_hint="once the tracker is responding normally",
        )
    records = load_records()
    rec = find_record(records, args.token)
    if rec is not None:
        # Confirmation succeeded: the outcome is now known on the
        # tracker, so clear any pending-confirmation marker (v9).
        clear_pending_confirmation(rec)
        rec["state"] = "sent"
        rec["gmail_message_id"] = args.gmail_message_id
        save_records(records)
    print("Marked sent: token %s, Gmail message ID %s" % (args.token, args.gmail_message_id))
    if resp.get("idempotent"):
        # Finding 4: repeating the confirmation with the same Gmail ID
        # is accepted and changes nothing — the original sent time kept.
        print("Already recorded with the same Gmail message ID — no change "
              "(original sent time kept).")
    return 0


def cmd_mark_failed(args):
    status, resp = api_request(
        args.base_url,
        args.api_secret,
        "POST",
        "/api/messages/%s/failed" % args.token,
        {"reason": args.reason, "retrying": args.retrying},
    )
    if status is None:
        # v9 (Finding 2): the send attempt outcome is known (failure
        # reason, retrying or not); preserve it locally with a
        # confirmation-pending marker instead of relabelling the
        # record untracked.
        return pending_confirmation(
            resp,
            args.token,
            {
                "action": "failed",
                "failure_reason": args.reason,
                "retrying": args.retrying,
            },
        )
    if status == 409:
        # v10 (F-16): the tracker already holds a conflicting outcome
        # (e.g. the record is already sent). Do not overwrite the
        # local record — report the conflict for manual reconciliation.
        return mark_conflict(
            args.base_url, args.api_secret, args.token, resp,
            "failure reason %r" % args.reason,
        )
    if status != 200:
        # v10 (F-16): an HTTP error from the tracker (e.g. 500) must
        # preserve the outcome locally exactly as an unreachable
        # tracker does, with the HTTP status and the tracker's error
        # text recorded alongside the pending markers.
        return pending_confirmation(
            {"error": "tracker returned HTTP %s: %s" % (status, tracker_error_text(resp))},
            args.token,
            {
                "action": "failed",
                "failure_reason": args.reason,
                "retrying": args.retrying,
                "tracker_status": status,
                "tracker_error": tracker_error_text(resp),
            },
            retry_hint="once the tracker is responding normally",
        )
    records = load_records()
    rec = find_record(records, args.token)
    if rec is not None:
        clear_pending_confirmation(rec)
        rec["state"] = resp.get("state", "failed")
        rec["failure_reason"] = args.reason
        save_records(records)
    print("Marked %s: token %s (%s)" % (resp.get("state", "failed"), args.token, args.reason))
    if resp.get("state") == "retrying":
        print("Retry reuses this same record and token — do not register again.")
    return 0


def cmd_supersede(args):
    """Mark a record superseded (audit M5, rollback): the message will
    never be sent. Allowed from registered / failed / retrying only.
    The Worker rejects a sent record with 409; an already-superseded
    record is answered with the idempotent 200 (v11, F-17), so a retry
    after a lost response reconciles automatically."""
    payload = {}
    if args.reason:
        payload["reason"] = args.reason
    status, resp = api_request(
        args.base_url,
        args.api_secret,
        "POST",
        "/api/messages/%s/superseded" % args.token,
        payload,
    )
    if status is None:
        # v9 (Finding 2): the supersede outcome is known; preserve it
        # locally with a confirmation-pending marker instead of
        # relabelling the record untracked.
        return pending_confirmation(
            resp,
            args.token,
            {"action": "superseded", "superseded_reason": args.reason},
        )
    if status == 409:
        # v10 (F-16): the tracker already holds a conflicting outcome
        # (e.g. the record is already sent). Do not overwrite the
        # local record — report the conflict for manual reconciliation.
        # v11 (F-17): when the tracker already holds the record
        # superseded, mark_conflict reconciles the local record
        # instead (defence in depth for a pre-v11 tracker).
        return mark_conflict(
            args.base_url, args.api_secret, args.token, resp,
            "supersede reason %r" % args.reason if args.reason else None,
            action="superseded",
        )
    if status != 200:
        # v10 (F-16): an HTTP error from the tracker (e.g. 500) must
        # preserve the outcome locally exactly as an unreachable
        # tracker does, with the HTTP status and the tracker's error
        # text recorded alongside the pending markers.
        return pending_confirmation(
            {"error": "tracker returned HTTP %s: %s" % (status, tracker_error_text(resp))},
            args.token,
            {"action": "superseded", "superseded_reason": args.reason,
             "tracker_status": status, "tracker_error": tracker_error_text(resp)},
            retry_hint="once the tracker is responding normally",
        )
    records = load_records()
    rec = find_record(records, args.token)
    if rec is not None:
        # Preserve the Gmail message ID and timestamps: superseding
        # never overwrites them.
        clear_pending_confirmation(rec)
        rec["state"] = "superseded"
        rec["superseded_at"] = resp.get("superseded_at")
        # v11 (F-17): the server's stored reason wins when present —
        # an idempotent retry carries the reason from the original
        # supersede, and a missing or different retry reason must not
        # overwrite it. Fall back to the retry's reason, then to the
        # reason already on the local record.
        if resp.get("superseded_reason"):
            rec["superseded_reason"] = resp["superseded_reason"]
        elif args.reason:
            rec["superseded_reason"] = args.reason
        save_records(records)
    shown_reason = (resp.get("superseded_reason") or args.reason
                    or (rec.get("superseded_reason") if rec is not None else None))
    print("Marked superseded: token %s (superseded at %s%s)%s" % (
        args.token,
        resp.get("superseded_at"),
        "; reason: %s" % shown_reason if shown_reason else "",
        " — already superseded, original timestamp kept" if resp.get("idempotent") else "",
    ))
    if rec is None:
        print("No local record for this token — nothing updated locally.")
    return 0


def cmd_report(args):
    params = []
    # Report-time override (Section 4.6): both choices must be given
    # together; it changes only what this report shows, never the events.
    if args.include_same is not None or args.include_different is not None:
        if args.include_same is None or args.include_different is None:
            print("ERROR: report-time override needs both --include-same/--exclude-same and "
                  "--include-different/--exclude-different", file=sys.stderr)
            return 1
        params.append("include_same=%d" % (1 if args.include_same else 0))
        params.append("include_different=%d" % (1 if args.include_different else 0))
    # Event-detail pagination (Finding 5): detail lists are paged, but
    # the totals are always complete. Defaults match the API (limit 500).
    if args.event_limit is not None:
        if args.event_limit < 1 or args.event_limit > 1000:
            print("ERROR: --event-limit must be between 1 and 1000", file=sys.stderr)
            return 1
        params.append("event_limit=%d" % args.event_limit)
    if args.event_offset:
        if args.event_offset < 0:
            print("ERROR: --event-offset must be 0 or more", file=sys.stderr)
            return 1
        params.append("event_offset=%d" % args.event_offset)
    path = "/api/reports/token/%s" % args.token
    if params:
        path += "?" + "&".join(params)
    status, resp = api_request(args.base_url, args.api_secret, "GET", path)
    if status is None:
        print("ERROR: " + resp["error"], file=sys.stderr)
        return 1
    if status != 200:
        print("ERROR: report failed (%s): %s" % (status, resp), file=sys.stderr)
        return 1
    print("Token: %s" % resp["token"])
    print("Recipient (intended): %s" % resp["recipient"])
    print("Sending account: %s | Batch: %s | State: %s" % (resp["sending_account"], resp["batch"], resp["state"]))
    print("Gmail message ID: %s | Sent at: %s" % (resp["gmail_message_id"], resp["sent_at"]))
    setting = resp.get("repeat_setting") or {}
    print("Repeat-view setting: mode %s (level %s; same-signal %s, different-signal %s)" % (
        setting.get("mode", "?"), setting.get("level", "?"),
        "included" if setting.get("include_same_signal") else "excluded",
        "included" if setting.get("include_different_signal") else "excluded",
    ))
    if resp["observed_request_count"] == 0:
        print("Observed image requests: none — report as 'no image request observed'.")
    else:
        # Included events are what the setting surfaces as included
        # observed image requests; additional requests are logged in
        # full but are not included in this report.
        receipt_events = resp.get("receipt_events", resp.get("events", []))
        additional = resp.get("additional_observed_requests", [])
        print("Observed image requests (logged in full): %d" % resp["observed_request_count"])
        print("Included observed image requests (%s mode): %d" % (setting.get("mode", "?"), resp.get("receipt_count", len(receipt_events))))
        print("Additional observed requests (not included in this report): %d" % resp.get("additional_observed_request_count", len(additional)))
        print("First observed at: %s | Most recent: %s" % (resp["first_observed_at"], resp["last_observed_at"]))
        for e in receipt_events:
            print("  included observed request - %s [%s, %s] %s" % (e["observed_at"], e["classification"], e.get("signal_relation", "?"), e.get("label", "")))
        for e in additional:
            print("  additional observed request (not included in this report) - %s [%s, %s] %s" % (
                e["observed_at"], e["classification"], e.get("signal_relation", "?"), e.get("label", "")))
        pagination = resp.get("events_pagination") or {}
        if resp.get("events_truncated"):
            print("Event details are paginated: showing %d of %d observed requests "
                  "(offset %d, limit %d). Totals above cover all observed "
                  "requests; use --event-offset/--event-limit to see the rest."
                  % (pagination.get("returned", len(receipt_events) + len(additional)),
                     pagination.get("total", resp["observed_request_count"]),
                     pagination.get("offset", 0), pagination.get("limit", 0)))
    print("Note: observed requests are attributed to the message token, not to a")
    print("person, and are never proof that the email was opened or read. A")
    print("different signal is only a clue — it could be a second device, a")
    print("different app, a proxy change or a forwarded copy — never a proven")
    print("second device, second person or forwarded viewer.")
    return 0


def cmd_settings(args):
    if args.set is not None:
        include_same, include_different = REPEAT_MODES[args.set]
        status, resp = api_request(
            args.base_url,
            args.api_secret,
            "POST",
            "/api/settings",
            {
                "default_include_repeat_same_signal": include_same,
                "default_include_repeat_different_signal": include_different,
            },
        )
        if status is None:
            print("ERROR: " + resp["error"], file=sys.stderr)
            return 1
        if status != 200:
            print("ERROR: settings update failed (%s): %s" % (status, resp), file=sys.stderr)
            return 1
        print("Global default repeat-view mode is now: %s (same-signal %s, different-signal %s)" % (
            resp["default_repeat_mode_name"],
            "included" if resp["default_include_repeat_same_signal"] else "excluded",
            "included" if resp["default_include_repeat_different_signal"] else "excluded",
        ))
        print("Applies to messages registered after this change that supply no")
        print("own choices and whose batch has no setting; existing messages")
        print("keep the setting they were registered with.")
        return 0
    status, resp = api_request(args.base_url, args.api_secret, "GET", "/api/settings")
    if status is None:
        print("ERROR: " + resp["error"], file=sys.stderr)
        return 1
    if status != 200:
        print("ERROR: settings read failed (%s): %s" % (status, resp), file=sys.stderr)
        return 1
    print("Kill switch: %s (logging %s)" % (resp["kill_switch"], "enabled" if resp["logging_enabled"] else "stopped"))
    print("Global default repeat-view mode: %s (same-signal %s, different-signal %s)" % (
        resp["default_repeat_mode_name"],
        "included" if resp["default_include_repeat_same_signal"] else "excluded",
        "included" if resp["default_include_repeat_different_signal"] else "excluded",
    ))
    return 0


def cmd_batch_settings(args):
    path = "/api/batches/%s/settings" % args.batch
    if args.get:
        status, resp = api_request(args.base_url, args.api_secret, "GET", path)
        if status is None:
            print("ERROR: " + resp["error"], file=sys.stderr)
            return 1
        if status == 404:
            print("Batch %s has no repeat-view setting — it falls back to the global default." % args.batch)
            return 0
        if status != 200:
            print("ERROR: batch settings read failed (%s): %s" % (status, resp), file=sys.stderr)
            return 1
        print("Batch %s repeat-view mode: %s (same-signal %s, different-signal %s)" % (
            resp["batch"], resp["mode"],
            "included" if resp["include_repeat_same_signal"] else "excluded",
            "included" if resp["include_repeat_different_signal"] else "excluded",
        ))
        return 0
    if args.clear:
        status, resp = api_request(args.base_url, args.api_secret, "DELETE", path)
        if status is None:
            print("ERROR: " + resp["error"], file=sys.stderr)
            return 1
        if status != 200:
            print("ERROR: batch settings clear failed (%s): %s" % (status, resp), file=sys.stderr)
            return 1
        print("Batch %s repeat-view setting cleared (had one: %s). Later registrations in this "
              "batch fall back to the global default unless they supply their own choices."
              % (args.batch, resp.get("had_setting")))
        return 0
    payload = {}
    if args.include_same is not None:
        payload["include_repeat_same_signal"] = args.include_same
    if args.include_different is not None:
        payload["include_repeat_different_signal"] = args.include_different
    if not payload:
        print("ERROR: give at least one of --include-same/--exclude-same or "
              "--include-different/--exclude-different (or --get / --clear)", file=sys.stderr)
        return 1
    status, resp = api_request(args.base_url, args.api_secret, "POST", path, payload)
    if status is None:
        print("ERROR: " + resp["error"], file=sys.stderr)
        return 1
    if status != 200:
        print("ERROR: batch settings update failed (%s): %s" % (status, resp), file=sys.stderr)
        return 1
    print("Batch %s repeat-view mode is now: %s (same-signal %s, different-signal %s)" % (
        resp["batch"], resp["mode"],
        "included" if resp["include_repeat_same_signal"] else "excluded",
        "included" if resp["include_repeat_different_signal"] else "excluded",
    ))
    print("Applies to messages registered after this change in this batch that")
    print("supply no own choices; existing messages keep their own setting.")
    return 0


def cmd_kill_switch(args):
    status, resp = api_request(
        args.base_url,
        args.api_secret,
        "POST",
        "/api/kill-switch",
        {"logging_enabled": args.on},
    )
    if status is None:
        print("ERROR: " + resp["error"], file=sys.stderr)
        return 1
    if status != 200:
        print("ERROR: kill-switch failed (%s): %s" % (status, resp), file=sys.stderr)
        return 1
    print(
        "Kill switch is now: %s (logging %s)"
        % (resp["kill_switch"], "stopped" if resp["kill_switch"] == "on" else "enabled")
    )
    print("Logging stops (or resumes) within 60 seconds; the pixel keeps being served either way.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="DIY email tracking pixel — Muse-side helper (never sends email).")
    parser.add_argument("--base-url", default=os.environ.get("TRACKER_BASE_URL", ""),
                        help="Tracker base URL (or TRACKER_BASE_URL env var)")
    parser.add_argument("--api-secret", default=os.environ.get("TRACKER_API_SECRET", ""),
                        help="Tracker API secret (or TRACKER_API_SECRET env var)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("register", help="Register a message and build the tracked HTML body.")
    p.add_argument("--recipient", required=True)
    p.add_argument("--account", required=True, help="Sending Gmail account")
    p.add_argument("--batch", default=None)
    p.add_argument("--message-ref", required=True)
    p.add_argument("--subject", required=True)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--include-same", dest="include_same", action="store_true",
                   help="Include same-signal repeats in this message's included observed requests")
    g.add_argument("--exclude-same", dest="include_same", action="store_false",
                   help="Exclude same-signal repeats from this message's included observed requests")
    p.set_defaults(include_same=None)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--include-different", dest="include_different", action="store_true",
                   help="Include different-signal repeats in this message's included observed requests")
    g.add_argument("--exclude-different", dest="include_different", action="store_false",
                   help="Exclude different-signal repeats from this message's included observed requests")
    p.set_defaults(include_different=None)
    # (Repeat-view choices, Section 4.6: omit a choice to let it fall back
    # to the batch setting, then the global default. Default when nothing
    # is set anywhere: different-signal-only. Events are always logged in
    # full either way — the setting only changes reports.)
    p.add_argument("--html-body-file", required=True, help="HTML email body to add the pixel to")
    p.add_argument("--out-html", required=True, help="Where to write the tracked HTML body")
    p.set_defaults(func=cmd_register)

    p = sub.add_parser("mark-sent", help="Record a successful Gmail send against a token.")
    p.add_argument("--token", required=True)
    p.add_argument("--gmail-message-id", required=True)
    p.set_defaults(func=cmd_mark_sent)

    p = sub.add_parser("mark-failed", help="Record a failed send attempt against a token.")
    p.add_argument("--token", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--retrying", action="store_true", help="A retry of the same message is under way")
    p.set_defaults(func=cmd_mark_failed)

    p = sub.add_parser("supersede", help="Mark a registered/failed/retrying record superseded (rollback).")
    p.add_argument("--token", required=True)
    p.add_argument("--reason", default=None, help="Why the record is superseded (stored with the record)")
    p.set_defaults(func=cmd_supersede)

    p = sub.add_parser("report", help="Show observed requests for a token.")
    p.add_argument("--token", required=True)
    p.add_argument("--event-limit", type=int, default=None,
                   help="Event-detail page size, 1-1000 (default 500)")
    p.add_argument("--event-offset", type=int, default=0,
                   help="Event-detail page offset (default 0)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--include-same", dest="include_same", action="store_true",
                   help="Report-time override: include same-signal repeats in this report")
    g.add_argument("--exclude-same", dest="include_same", action="store_false",
                   help="Report-time override: exclude same-signal repeats from this report")
    p.set_defaults(include_same=None)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--include-different", dest="include_different", action="store_true",
                   help="Report-time override: include different-signal repeats in this report")
    g.add_argument("--exclude-different", dest="include_different", action="store_false",
                   help="Report-time override: exclude different-signal repeats from this report")
    p.set_defaults(include_different=None)
    # (Both choices must be given together for an override; it changes
    # only what this report shows, never the stored events.)
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("kill-switch", help="Enable or disable logging.")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--on", action="store_true", help="Resume logging")
    g.add_argument("--off", action="store_true", help="Stop logging (pixel still served)")
    p.set_defaults(func=cmd_kill_switch)

    p = sub.add_parser("settings", help="Show or set the global default repeat-view mode.")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--get", action="store_true", help="Show current settings")
    g.add_argument("--set", choices=["first-only", "same-signal-only", "different-signal-only", "all"],
                   help="Set the global default repeat-view mode (used by registrations that "
                        "supply no own choices and whose batch has no setting)")
    p.set_defaults(func=cmd_settings)

    p = sub.add_parser("batch-settings", help="Show, set or clear a batch's repeat-view setting.")
    p.add_argument("--batch", required=True)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--get", action="store_true", help="Show the batch's setting (if any)")
    g.add_argument("--clear", action="store_true", help="Clear the batch's setting (falls back to global default)")
    p.set_defaults(get=False, clear=False)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--include-same", dest="include_same", action="store_true",
                   help="Include same-signal repeats for this batch")
    g.add_argument("--exclude-same", dest="include_same", action="store_false",
                   help="Exclude same-signal repeats for this batch")
    p.set_defaults(include_same=None)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--include-different", dest="include_different", action="store_true",
                   help="Include different-signal repeats for this batch")
    g.add_argument("--exclude-different", dest="include_different", action="store_false",
                   help="Exclude different-signal repeats for this batch")
    p.set_defaults(include_different=None)
    p.set_defaults(func=cmd_batch_settings)

    args = parser.parse_args()
    if not args.base_url:
        parser.error("Tracker base URL is required (--base-url or TRACKER_BASE_URL)")
    if not args.api_secret:
        parser.error("Tracker API secret is required (--api-secret or TRACKER_API_SECRET)")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
