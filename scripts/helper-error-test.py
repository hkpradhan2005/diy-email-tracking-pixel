#!/usr/bin/env python3
"""Helper-level tests for the v10/v11/v12/v13 review fixes (TESTS.md T22/T23/T24/T25,
F-15/F-16/F-17/F-18/F-19).

Runs in plain Python (no wrangler, no network, no D1): a mock tracker
HTTP server on 127.0.0.1 answers register / mark / report calls with
scripted statuses, so the helper's behaviour on an HTTP 500 and on a
409 conflict — which the live Worker cannot be made to return on
demand — can be exercised. The helper is invoked as a subprocess with
TRACKER_BASE_URL pointing at the mock and TRACKER_RECORDS_FILE
pointing at a throwaway records file, so the real sent/records.json
is untouched.

Covered:
  F-15 — re-registering a message whose local record is sent_pending
         (or sent) must exit 1 and write no tracked HTML; re-registering
         a plain registered record must still work.
  F-16 — a mark call that gets an HTTP 500 from the tracker must
         preserve the outcome locally with confirmation-pending markers
         plus tracker_status / tracker_error, and a later re-run against
         a healthy tracker must confirm it and clear all markers.
         A 409 conflict must leave the local record untouched and
         report the tracker's stored Gmail ID (read back from a token
         report — the 409 body itself carries none).
  F-17 — a supersede retry after a lost response must reconcile: the
         mock idempotent 200 (original timestamp, stored reason)
         reconciles a pending supersede, a retry with a different
         reason keeps the stored reason, and an old-Worker 409 whose
         token report shows superseded reconciles through the
         mark_conflict path, while a 409 whose report shows sent (or
         cannot be read) stays a conflict with the local record
         untouched.
  F-18 — every helper request must carry the fixed User-Agent
         (diy-email-tracking-pixel/1.0), never Python-urllib's default:
         Cloudflare's edge rejects Python-urllib with HTTP 403 error
         1010 on the live workers.dev endpoint. Proved by capturing the
         Request objects api_request builds, with urlopen mocked.
  F-19 — a connection dropped mid-request (http.client.RemoteDisconnected,
         seen three times against the live Worker in the v12 smoke
         re-run) must be treated as an unreachable tracker, not crash
         the helper with a traceback. Proved two ways: api_request
         with urlopen mocked to raise, and end-to-end through the mock
         tracker with the connection closed without a response.

Usage:
  python3 scripts/helper-error-test.py
Exit code 0 = pass, 1 = fail.
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
HELPER = os.path.join(HERE, "track_send.py")
BASE_DIR = os.path.dirname(HERE)

failures = 0
checks = 0


def check(name, ok, detail=""):
    global failures, checks
    checks += 1
    if ok:
        print("PASS: %s" % name)
    else:
        print("FAIL: %s%s" % (name, (" (%s)" % detail) if detail else ""))
        failures += 1


# --- Mock tracker -------------------------------------------------------
# Scripted responses, mutated between scenarios. The mock ignores
# Authorization and the idempotency key: register always returns the
# same token, which is exactly the duplicate return the F-15 scenarios
# need (the Worker still holds the record as "registered", so it
# returns 200/duplicate, not 409).

MOCK = {
    "register_status": 200,
    "register_body": None,  # set once the server port is known
    "mark_status": 200,
    "mark_body": {"token": "mock-token-f16", "state": "sent", "gmail_message_id": "mock-gmail-f16"},
    "report_status": 200,
    "report_body": {
        "token": "mock-token-f16",
        "state": "sent",
        "gmail_message_id": "tracker-stored-gmail-1",
        "sent_at": "2026-12-01T00:00:00.000Z",
    },
    "drop_connection": False,
}


class MockHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep the test output clean
        pass

    def _json(self, status, body):
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _drop(self):
        # F-19: close the connection without sending any response,
        # exactly like the live Worker did three times in the v12
        # smoke re-run — the client then sees RemoteDisconnected.
        self.close_connection = True
        self.connection.close()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        if MOCK["drop_connection"]:
            self._drop()
            return
        if self.path == "/api/messages":
            self._json(MOCK["register_status"], MOCK["register_body"])
        elif self.path.startswith("/api/messages/"):
            self._json(MOCK["mark_status"], MOCK["mark_body"])
        else:
            self._json(404, {"error": "not found"})

    def do_GET(self):
        if MOCK["drop_connection"]:
            self._drop()
            return
        if self.path.startswith("/api/reports/token/"):
            self._json(MOCK["report_status"], MOCK["report_body"])
        else:
            self._json(404, {"error": "not found"})


def run_helper(base_url, records_file, argv):
    """Run track_send.py as a subprocess; return (exit_code, combined output)."""
    env = dict(os.environ)
    env["TRACKER_BASE_URL"] = base_url
    env["TRACKER_API_SECRET"] = "test-secret"
    env["TRACKER_RECORDS_FILE"] = records_file
    proc = subprocess.run(
        [sys.executable, HELPER] + argv,
        env=env, capture_output=True, text=True, timeout=30,
    )
    return proc.returncode, proc.stdout + proc.stderr


def seed_records(path, records):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2)


def load_records(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def base_record(token, state, **extra):
    rec = {
        "token": token,
        "pixel_url": "http://127.0.0.1/mock/p/mock-token.gif",
        "recipient": "recipient@example.com",
        "subject": "Mock test",
        "sending_account": "sender@example.com",
        "batch": "mock-test",
        "message_ref": "mock-ref",
        "state": state,
        "repeat_setting": None,
        "duplicate_registration": False,
        "expires_at": "2027-03-01T00:00:00.000Z",
        "gmail_message_id": None,
        "sent_at": None,
    }
    rec.update(extra)
    return rec


def load_helper():
    """Import track_send.py as a module (it has no import-time side effects)."""
    spec = importlib.util.spec_from_file_location("track_send", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_user_agent_checks(track_send):
    """F-18 (T24): every helper request must carry the fixed User-Agent.

    Cloudflare's edge rejects Python urllib's default User-Agent
    (Python-urllib/3.x) with HTTP 403 error 1010 on the live
    workers.dev endpoint, so the helper could not register against the
    deployed Worker at all. Local runs never saw this because they hit
    wrangler dev on localhost. api_request must therefore set an
    explicit, ordinary User-Agent on every request. urlopen is mocked
    here so the Request objects api_request builds can be inspected
    directly; the mock returns a minimal 200 JSON body.
    """
    captured = []

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"ok": true}'

    def fake_urlopen(req, timeout=30):
        captured.append(req)
        return FakeResponse()

    real_urlopen = urllib.request.urlopen
    urllib.request.urlopen = fake_urlopen
    try:
        track_send.api_request("http://127.0.0.1:9", "test-secret", "GET", "/api/settings")
        track_send.api_request("http://127.0.0.1:9", "test-secret", "POST", "/api/messages",
                               {"sending_account": "sender@example.com"})
    finally:
        urllib.request.urlopen = real_urlopen

    def ua(req):
        return req.get_header("User-agent")

    check("F-18: GET request sends User-Agent diy-email-tracking-pixel/1.0",
          len(captured) >= 1 and ua(captured[0]) == "diy-email-tracking-pixel/1.0",
          repr(ua(captured[0])) if captured else "no request captured")
    check("F-18: POST request sends User-Agent diy-email-tracking-pixel/1.0",
          len(captured) >= 2 and ua(captured[1]) == "diy-email-tracking-pixel/1.0",
          repr(ua(captured[1])) if len(captured) >= 2 else "no second request captured")
    check("F-18: no request carries a Python-urllib User-Agent",
          len(captured) == 2
          and all(ua(r) and "Python-urllib" not in ua(r) for r in captured),
          repr([ua(r) for r in captured]))


def run_dropped_connection_api_checks(track_send):
    """F-19 (T25): api_request must treat a dropped connection as an
    unreachable tracker, not crash the helper.

    In the v12 live smoke re-run the connection to the deployed Worker
    was closed without a response three times (check 23 helper
    supersede, check 24 pending register, check 26 pending register)
    and the helper crashed with an unhandled http.client.
    RemoteDisconnected traceback, because api_request caught only
    HTTPError and URLError. RemoteDisconnected is an
    http.client.HTTPException, not a URLError, so it propagated raw.
    urlopen is mocked here to raise it (and, separately, a plain
    ConnectionResetError for the OSError branch) so api_request's
    return value can be checked directly.
    """
    import http.client

    def raising_disconnect(req, timeout=30):
        raise http.client.RemoteDisconnected(
            "Remote end closed connection without response")

    def raising_reset(req, timeout=30):
        raise ConnectionResetError(104, "Connection reset by peer")

    real_urlopen = urllib.request.urlopen
    try:
        urllib.request.urlopen = raising_disconnect
        try:
            status, resp = track_send.api_request(
                "http://127.0.0.1:9", "test-secret", "POST", "/api/messages",
                {"sending_account": "sender@example.com"})
        except Exception as e:  # noqa: BLE001 — the failure IS the assertion
            status, resp = None, {"raised": "%s: %s" % (type(e).__name__, e)}
        check("F-19: api_request returns (None, error) on RemoteDisconnected instead of raising",
              status is None and isinstance(resp, dict)
              and "Could not reach tracker" in resp.get("error", ""),
              repr(resp))
        urllib.request.urlopen = raising_reset
        try:
            status, resp = track_send.api_request(
                "http://127.0.0.1:9", "test-secret", "GET", "/api/settings")
        except Exception as e:  # noqa: BLE001 — the failure IS the assertion
            status, resp = None, {"raised": "%s: %s" % (type(e).__name__, e)}
        check("F-19: api_request returns (None, error) on ConnectionResetError instead of raising",
              status is None and isinstance(resp, dict)
              and "Could not reach tracker" in resp.get("error", ""),
              repr(resp))
    finally:
        urllib.request.urlopen = real_urlopen


def run_retry_checks(track_send):
    """F-20 (T26): api_request retries ONCE after a 1-second pause when
    the request never reaches the tracker (transport failure), and
    never retries an HTTP response.

    Two consecutive live v13 smoke re-runs failed on different checks
    (104/7 then 106/5) because the reply to a call was lost — the
    request had landed server-side but the response never arrived, so
    the local record stayed pending/untracked and the next step
    failed. The retry is safe because every mutating endpoint is
    idempotent under an identical repeat (register returns the
    existing record, mark-sent with the same Gmail ID returns the
    idempotent 200, mark-failed from failed returns 200, supersede of
    an already-superseded record returns the idempotent 200). urlopen
    is mocked here so the number of attempts can be counted exactly.
    """
    import http.client
    import io
    import urllib.error

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"token": "retry-token", "state": "registered"}'

    calls = []

    def drop_then_succeed(req, timeout=30):
        calls.append(req)
        if len(calls) == 1:
            raise http.client.RemoteDisconnected(
                "Remote end closed connection without response")
        return FakeResponse()

    real_urlopen = urllib.request.urlopen
    try:
        urllib.request.urlopen = drop_then_succeed
        status, resp = track_send.api_request(
            "http://127.0.0.1:9", "test-secret", "POST", "/api/messages",
            {"sending_account": "sender@example.com"})
    finally:
        urllib.request.urlopen = real_urlopen
    check("F-20: api_request retries after a dropped connection and returns the success",
          status == 200 and resp.get("token") == "retry-token",
          repr((status, resp)))
    check("F-20: the retry makes exactly 2 urlopen calls (one retry, not a loop)",
          len(calls) == 2, "calls: %d" % len(calls))

    def always_drop(req, timeout=30):
        calls.append(req)
        raise http.client.RemoteDisconnected(
            "Remote end closed connection without response")

    calls.clear()
    try:
        urllib.request.urlopen = always_drop
        try:
            status, resp = track_send.api_request(
                "http://127.0.0.1:9", "test-secret", "GET", "/api/settings")
        except Exception as e:  # noqa: BLE001 — the failure IS the assertion
            status, resp = None, {"raised": "%s: %s" % (type(e).__name__, e)}
    finally:
        urllib.request.urlopen = real_urlopen
    check("F-20: api_request returns (None, error) when both attempts drop",
          status is None and isinstance(resp, dict)
          and "Could not reach tracker" in resp.get("error", ""),
          repr(resp))
    check("F-20: two dropped attempts make exactly 2 urlopen calls",
          len(calls) == 2, "calls: %d" % len(calls))

    http_calls = []

    def http_500(req, timeout=30):
        http_calls.append(req)
        raise urllib.error.HTTPError(
            "http://127.0.0.1:9/api/messages", 500, "Internal Server Error",
            {}, io.BytesIO(b'{"error": "boom"}'))

    try:
        urllib.request.urlopen = http_500
        status, resp = track_send.api_request(
            "http://127.0.0.1:9", "test-secret", "POST", "/api/messages",
            {"sending_account": "sender@example.com"})
    finally:
        urllib.request.urlopen = real_urlopen
    check("F-20: api_request returns the HTTP 500 without retrying",
          status == 500 and resp.get("error") == "boom",
          repr((status, resp)))
    check("F-20: an HTTP 500 makes exactly 1 urlopen call (no retry on HTTP responses)",
          len(http_calls) == 1, "calls: %d" % len(http_calls))


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
    port = server.server_address[1]
    base_url = "http://127.0.0.1:%d" % port
    MOCK["register_body"] = {
        "token": "mock-token-f15",
        "pixel_url": "%s/p/mock-token-f15.gif" % base_url,
        "duplicate": True,
        "state": "registered",
        "repeat_setting": {
            "mode": "different-signal-only", "level": "global",
            "include_same_signal": False, "include_different_signal": True,
        },
        "expires_at": "2027-03-01T00:00:00.000Z",
    }
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run_scenarios(base_url)
    finally:
        server.shutdown()
        server.server_close()

    print("helper-error-test: %d/%d PASS" % (checks - failures, checks))
    if failures:
        print("FAILURES: %d" % failures)
        return 1
    print("ALL PASS")
    return 0


def run_scenarios(base_url):
    tmp = tempfile.mkdtemp(prefix="helper-error-test-")
    body_file = os.path.join(tmp, "body.html")
    with open(body_file, "w", encoding="utf-8") as f:
        f.write("<html><body><p>hi</p></body></html>")

    def register(records_file, out_html, message_ref="mock-f15"):
        return run_helper(base_url, records_file, [
            "register",
            "--recipient", "recipient@example.com",
            "--account", "sender@example.com",
            "--batch", "mock-test",
            "--message-ref", message_ref,
            "--subject", "Mock test",
            "--html-body-file", body_file,
            "--out-html", out_html,
        ])

    # --- F-15: re-register with a local sent_pending record -----------
    f15_pending = os.path.join(tmp, "records-f15-pending.json")
    seed_records(f15_pending, [base_record(
        "mock-token-f15", "sent_pending",
        gmail_message_id="mock-gmail-f15",
        confirmation_pending=True, pending_action="sent",
    )])
    out_pending = os.path.join(tmp, "tracked-f15-pending.html")
    code, out = register(f15_pending, out_pending)
    check("F-15: re-register of a sent_pending record exits 1", code == 1, "exit %d" % code)
    check("F-15: no tracked HTML is written for a sent_pending record",
          not os.path.exists(out_pending))
    rec = load_records(f15_pending)[0]
    check("F-15: sent_pending record is unchanged (state, Gmail ID, markers)",
          rec["state"] == "sent_pending"
          and rec.get("gmail_message_id") == "mock-gmail-f15"
          and rec.get("confirmation_pending") is True
          and rec.get("pending_action") == "sent",
          json.dumps(rec))
    check("F-15: refusal tells the user to reconcile the confirmation first",
          "reconcile the confirmation first" in out and "do not register again" in out)

    # --- F-15: re-register with a local sent record --------------------
    f15_sent = os.path.join(tmp, "records-f15-sent.json")
    seed_records(f15_sent, [base_record(
        "mock-token-f15", "sent",
        gmail_message_id="mock-gmail-sent", sent_at="2026-12-01T00:00:00.000Z",
    )])
    out_sent = os.path.join(tmp, "tracked-f15-sent.html")
    code, out = register(f15_sent, out_sent)
    check("F-15: re-register of a sent record exits 1", code == 1, "exit %d" % code)
    check("F-15: no tracked HTML is written for a sent record",
          not os.path.exists(out_sent))
    rec = load_records(f15_sent)[0]
    check("F-15: sent record is unchanged (state, Gmail ID)",
          rec["state"] == "sent" and rec.get("gmail_message_id") == "mock-gmail-sent",
          json.dumps(rec))

    # --- F-15 control: plain registered record still re-registers -----
    f15_reg = os.path.join(tmp, "records-f15-registered.json")
    seed_records(f15_reg, [base_record("mock-token-f15", "registered")])
    out_reg = os.path.join(tmp, "tracked-f15-registered.html")
    code, out = register(f15_reg, out_reg)
    check("F-15 control: re-register of a plain registered record exits 0",
          code == 0, "exit %d: %s" % (code, out))
    check("F-15 control: tracked HTML is written for a registered record",
          os.path.exists(out_reg)
          and "mock-token-f15.gif" in open(out_reg, encoding="utf-8").read())
    recs = load_records(f15_reg)
    check("F-15 control: local record stays registered with the same token",
          len(recs) == 1 and recs[0]["token"] == "mock-token-f15"
          and recs[0]["state"] == "registered",
          json.dumps(recs))

    # --- F-16: mark-sent with HTTP 500 --------------------------------
    MOCK["mark_status"] = 500
    MOCK["mark_body"] = {"error": "Internal error"}
    f16_sent = os.path.join(tmp, "records-f16-sent.json")
    seed_records(f16_sent, [base_record("mock-token-f16", "registered")])
    code, out = run_helper(base_url, f16_sent, [
        "mark-sent", "--token", "mock-token-f16", "--gmail-message-id", "mock-gmail-f16",
    ])
    check("F-16: mark-sent with HTTP 500 exits 1", code == 1, "exit %d" % code)
    rec = load_records(f16_sent)[0]
    check("F-16: HTTP 500 mark-sent preserves the Gmail ID as sent_pending with markers + tracker error",
          rec["state"] == "sent_pending"
          and rec.get("gmail_message_id") == "mock-gmail-f16"
          and rec.get("confirmation_pending") is True
          and rec.get("pending_action") == "sent"
          and rec.get("tracker_status") == 500
          and rec.get("tracker_error") == "Internal error",
          json.dumps(rec))
    # Re-run once the tracker is healthy: confirms and clears markers.
    MOCK["mark_status"] = 200
    MOCK["mark_body"] = {"token": "mock-token-f16", "state": "sent", "gmail_message_id": "mock-gmail-f16"}
    code, out = run_helper(base_url, f16_sent, [
        "mark-sent", "--token", "mock-token-f16", "--gmail-message-id", "mock-gmail-f16",
    ])
    check("F-16: re-running mark-sent after the 500 confirms (exit 0)", code == 0, "exit %d: %s" % (code, out))
    rec = load_records(f16_sent)[0]
    check("F-16: confirmed send clears all pending markers incl. tracker_status/tracker_error",
          rec["state"] == "sent"
          and rec.get("gmail_message_id") == "mock-gmail-f16"
          and "confirmation_pending" not in rec
          and "pending_action" not in rec
          and "tracker_status" not in rec
          and "tracker_error" not in rec,
          json.dumps(rec))

    # --- F-16: mark-failed with HTTP 500 ------------------------------
    MOCK["mark_status"] = 500
    MOCK["mark_body"] = {"error": "Internal error"}
    f16_fail = os.path.join(tmp, "records-f16-fail.json")
    seed_records(f16_fail, [base_record("mock-token-f16", "registered")])
    code, out = run_helper(base_url, f16_fail, [
        "mark-failed", "--token", "mock-token-f16", "--reason", "mock failure",
    ])
    check("F-16: mark-failed with HTTP 500 exits 1", code == 1, "exit %d" % code)
    rec = load_records(f16_fail)[0]
    check("F-16: HTTP 500 mark-failed preserves the failure + pending markers + tracker error",
          rec["state"] == "registered"
          and rec.get("failure_reason") == "mock failure"
          and rec.get("pending_state") == "failed"
          and rec.get("confirmation_pending") is True
          and rec.get("pending_action") == "failed"
          and rec.get("tracker_status") == 500
          and rec.get("tracker_error") == "Internal error",
          json.dumps(rec))
    MOCK["mark_status"] = 200
    MOCK["mark_body"] = {"token": "mock-token-f16", "state": "failed"}
    code, out = run_helper(base_url, f16_fail, [
        "mark-failed", "--token", "mock-token-f16", "--reason", "mock failure",
    ])
    check("F-16: re-running mark-failed after the 500 confirms (exit 0)", code == 0, "exit %d: %s" % (code, out))
    rec = load_records(f16_fail)[0]
    check("F-16: confirmed failure clears all pending markers incl. tracker_status/tracker_error",
          rec["state"] == "failed"
          and rec.get("failure_reason") == "mock failure"
          and "confirmation_pending" not in rec
          and "pending_state" not in rec
          and "tracker_status" not in rec
          and "tracker_error" not in rec,
          json.dumps(rec))

    # --- F-16: supersede with HTTP 500 --------------------------------
    MOCK["mark_status"] = 500
    MOCK["mark_body"] = {"error": "Internal error"}
    f16_sup = os.path.join(tmp, "records-f16-sup.json")
    seed_records(f16_sup, [base_record("mock-token-f16", "registered")])
    code, out = run_helper(base_url, f16_sup, [
        "supersede", "--token", "mock-token-f16", "--reason", "mock supersede",
    ])
    check("F-16: supersede with HTTP 500 exits 1", code == 1, "exit %d" % code)
    rec = load_records(f16_sup)[0]
    check("F-16: HTTP 500 supersede preserves the reason + pending markers + tracker error",
          rec["state"] == "registered"
          and rec.get("superseded_reason") == "mock supersede"
          and rec.get("confirmation_pending") is True
          and rec.get("pending_action") == "superseded"
          and rec.get("tracker_status") == 500
          and rec.get("tracker_error") == "Internal error",
          json.dumps(rec))
    MOCK["mark_status"] = 200
    MOCK["mark_body"] = {"token": "mock-token-f16", "state": "superseded",
                         "superseded_at": "2026-12-01T00:00:00.000Z"}
    code, out = run_helper(base_url, f16_sup, [
        "supersede", "--token", "mock-token-f16", "--reason", "mock supersede",
    ])
    check("F-16: re-running supersede after the 500 confirms (exit 0)", code == 0, "exit %d: %s" % (code, out))
    rec = load_records(f16_sup)[0]
    check("F-16: confirmed supersede clears all pending markers incl. tracker_status/tracker_error",
          rec["state"] == "superseded"
          and rec.get("superseded_reason") == "mock supersede"
          and "confirmation_pending" not in rec
          and "tracker_status" not in rec
          and "tracker_error" not in rec,
          json.dumps(rec))

    # --- F-16: 409 conflict on mark-sent ------------------------------
    MOCK["mark_status"] = 409
    MOCK["mark_body"] = {"error": "Message already sent with a different Gmail message ID; conflicting confirmation rejected"}
    MOCK["report_status"] = 200
    MOCK["report_body"] = {
        "token": "mock-token-f16", "state": "sent",
        "gmail_message_id": "tracker-stored-gmail-1",
        "sent_at": "2026-12-01T00:00:00.000Z",
    }
    f16_conf = os.path.join(tmp, "records-f16-conflict.json")
    seed_records(f16_conf, [base_record("mock-token-f16", "registered")])
    code, out = run_helper(base_url, f16_conf, [
        "mark-sent", "--token", "mock-token-f16", "--gmail-message-id", "my-gmail-id",
    ])
    check("F-16: mark-sent with a 409 conflict exits 1", code == 1, "exit %d" % code)
    rec = load_records(f16_conf)[0]
    check("F-16: 409 conflict leaves the local record untouched (no Gmail ID, no markers)",
          rec["state"] == "registered"
          and rec.get("gmail_message_id") is None
          and "confirmation_pending" not in rec
          and "tracker_status" not in rec,
          json.dumps(rec))
    check("F-16: conflict output names the tracker's stored Gmail ID and says the supplied ID was not recorded",
          "tracker-stored-gmail-1" in out and "my-gmail-id" in out
          and "NOT recorded locally" in out,
          out)

    # --- F-16: 409 conflict on mark-failed ----------------------------
    MOCK["mark_status"] = 409
    MOCK["mark_body"] = {"error": 'Cannot move send record from state "sent" to "failed"'}
    f16_conf_f = os.path.join(tmp, "records-f16-conflict-fail.json")
    seed_records(f16_conf_f, [base_record("mock-token-f16", "registered")])
    code, out = run_helper(base_url, f16_conf_f, [
        "mark-failed", "--token", "mock-token-f16", "--reason", "mock failure",
    ])
    check("F-16: mark-failed with a 409 conflict exits 1", code == 1, "exit %d" % code)
    rec = load_records(f16_conf_f)[0]
    check("F-16: 409 mark-failed leaves the local record untouched (no failure reason, no markers)",
          rec["state"] == "registered"
          and "failure_reason" not in rec
          and "confirmation_pending" not in rec
          and "tracker_status" not in rec,
          json.dumps(rec))

    # --- F-17: idempotent-200 supersede retry reconciles a pending supersede
    # The mock answers the retry with the idempotent 200 a v11 tracker
    # returns for an already-superseded record (original timestamp,
    # stored reason), as if the first response had been lost.
    MOCK["mark_status"] = 200
    MOCK["mark_body"] = {"token": "mock-token-f17", "state": "superseded",
                         "superseded_at": "2026-12-01T01:00:00.000Z",
                         "superseded_reason": "original reason", "idempotent": True}
    f17_pend = os.path.join(tmp, "records-f17-pending.json")
    seed_records(f17_pend, [base_record(
        "mock-token-f17", "registered",
        confirmation_pending=True, pending_action="superseded",
        superseded_reason="original reason",
    )])
    code, out = run_helper(base_url, f17_pend, [
        "supersede", "--token", "mock-token-f17",
    ])
    check("F-17: supersede retry after a lost response exits 0 (idempotent 200)", code == 0, "exit %d: %s" % (code, out))
    rec = load_records(f17_pend)[0]
    check("F-17: retry reconciles the local record (superseded, original server timestamp + reason)",
          rec["state"] == "superseded"
          and rec.get("superseded_at") == "2026-12-01T01:00:00.000Z"
          and rec.get("superseded_reason") == "original reason",
          json.dumps(rec))
    check("F-17: reconciled record has no pending markers left",
          "confirmation_pending" not in rec and "pending_action" not in rec,
          json.dumps(rec))
    check("F-17: retry output notes the idempotent supersede (original timestamp kept)",
          "already superseded" in out, out)

    # --- F-17: reason precedence — a retry with a different reason must
    # not overwrite the server's stored reason.
    f17_reason = os.path.join(tmp, "records-f17-reason.json")
    seed_records(f17_reason, [base_record(
        "mock-token-f17", "registered",
        confirmation_pending=True, pending_action="superseded",
        superseded_reason="original reason",
    )])
    code, out = run_helper(base_url, f17_reason, [
        "supersede", "--token", "mock-token-f17", "--reason", "different reason",
    ])
    check("F-17: retry with a different reason exits 0 (idempotent 200)", code == 0, "exit %d: %s" % (code, out))
    rec = load_records(f17_reason)[0]
    check("F-17: stored reason wins — local reason stays the original, timestamp unchanged",
          rec["state"] == "superseded"
          and rec.get("superseded_reason") == "original reason"
          and rec.get("superseded_at") == "2026-12-01T01:00:00.000Z",
          json.dumps(rec))

    # --- F-17: old-Worker 409 + report showing superseded reconciles
    # (defence in depth — mark_conflict path, for a tracker that
    # predates the idempotent-supersede fix).
    MOCK["mark_status"] = 409
    MOCK["mark_body"] = {"error": 'Cannot move send record from state "superseded" to "superseded"'}
    MOCK["report_status"] = 200
    MOCK["report_body"] = {
        "token": "mock-token-f17", "state": "superseded",
        "gmail_message_id": None, "sent_at": None,
        "superseded_at": "2026-12-01T01:00:00.000Z",
        "superseded_reason": "original reason",
    }
    f17_old = os.path.join(tmp, "records-f17-old-worker.json")
    seed_records(f17_old, [base_record(
        "mock-token-f17", "registered",
        confirmation_pending=True, pending_action="superseded",
        superseded_reason="original reason",
    )])
    code, out = run_helper(base_url, f17_old, [
        "supersede", "--token", "mock-token-f17",
    ])
    check("F-17: old-Worker 409 with a superseded report reconciles (exit 0)", code == 0, "exit %d: %s" % (code, out))
    rec = load_records(f17_old)[0]
    check("F-17: reconciled record is superseded with the server timestamp + reason, markers cleared",
          rec["state"] == "superseded"
          and rec.get("superseded_at") == "2026-12-01T01:00:00.000Z"
          and rec.get("superseded_reason") == "original reason"
          and "confirmation_pending" not in rec
          and "pending_action" not in rec,
          json.dumps(rec))

    # --- F-17: old-Worker 409 + report showing sent stays a conflict --
    MOCK["report_body"] = {
        "token": "mock-token-f17", "state": "sent",
        "gmail_message_id": "tracker-stored-gmail-1",
        "sent_at": "2026-12-01T00:00:00.000Z",
    }
    f17_sent = os.path.join(tmp, "records-f17-sent.json")
    seed_records(f17_sent, [base_record(
        "mock-token-f17", "registered",
        confirmation_pending=True, pending_action="superseded",
        superseded_reason="original reason",
    )])
    code, out = run_helper(base_url, f17_sent, [
        "supersede", "--token", "mock-token-f17",
    ])
    check("F-17: old-Worker 409 with a sent report stays a conflict (exit 1)", code == 1, "exit %d" % code)
    rec = load_records(f17_sent)[0]
    check("F-17: sent-report conflict leaves the local record untouched (pending markers kept)",
          rec["state"] == "registered"
          and rec.get("confirmation_pending") is True
          and rec.get("pending_action") == "superseded",
          json.dumps(rec))

    # --- F-17: old-Worker 409 + unreadable report stays a conflict ----
    MOCK["report_status"] = 500
    MOCK["report_body"] = {"error": "Internal error"}
    f17_noreport = os.path.join(tmp, "records-f17-no-report.json")
    seed_records(f17_noreport, [base_record(
        "mock-token-f17", "registered",
        confirmation_pending=True, pending_action="superseded",
        superseded_reason="original reason",
    )])
    code, out = run_helper(base_url, f17_noreport, [
        "supersede", "--token", "mock-token-f17",
    ])
    check("F-17: old-Worker 409 with an unreadable report stays a conflict (exit 1)", code == 1, "exit %d" % code)
    rec = load_records(f17_noreport)[0]
    check("F-17: unreadable-report conflict leaves the local record untouched (pending markers kept)",
          rec["state"] == "registered"
          and rec.get("confirmation_pending") is True
          and rec.get("pending_action") == "superseded",
          json.dumps(rec))

    # --- F-18: User-Agent header (live-deployment finding) ------------
    run_user_agent_checks(load_helper())

    # --- F-19: dropped connection is an unreachable tracker, not a crash
    # In the v12 live smoke re-run the connection to the deployed Worker
    # was closed without a response three times (check 23 helper
    # supersede, check 24 pending register, check 26 pending register)
    # and the helper crashed with an unhandled RemoteDisconnected
    # traceback. The mock drops the connection the same way; the helper
    # must return the same unreachable result as for URLError, so a
    # mark call preserves the outcome locally and a register records
    # the message locally as untracked.
    run_dropped_connection_api_checks(load_helper())

    # --- F-20: one retry after a lost response (live-deployment fix) --
    run_retry_checks(load_helper())
    MOCK["drop_connection"] = True
    try:
        f19_sent = os.path.join(tmp, "records-f19-sent.json")
        seed_records(f19_sent, [base_record("mock-token-f19", "registered")])
        code, out = run_helper(base_url, f19_sent, [
            "mark-sent", "--token", "mock-token-f19", "--gmail-message-id", "mock-gmail-f19",
        ])
        check("F-19: mark-sent against a dropping tracker exits 1, no traceback",
              code == 1 and "Traceback" not in out, "exit %d: %s" % (code, out))
        check("F-19: dropped mark-sent says the tracker could not be reached",
              "Could not reach tracker" in out, out)
        rec = load_records(f19_sent)[0]
        check("F-19: dropped mark-sent preserves the Gmail ID as sent_pending with markers",
              rec["state"] == "sent_pending"
              and rec.get("gmail_message_id") == "mock-gmail-f19"
              and rec.get("confirmation_pending") is True
              and rec.get("pending_action") == "sent",
              json.dumps(rec))
        f19_reg = os.path.join(tmp, "records-f19-register.json")
        out_reg = os.path.join(tmp, "tracked-f19.html")
        code, out = register(f19_reg, out_reg, message_ref="mock-f19")
        check("F-19: register against a dropping tracker exits 1, no traceback",
              code == 1 and "Traceback" not in out, "exit %d: %s" % (code, out))
        check("F-19: dropped register says the tracker could not be reached",
              "Could not reach tracker" in out, out)
        recs = load_records(f19_reg) if os.path.exists(f19_reg) else []
        check("F-19: dropped register records the message locally as untracked, no HTML",
              len(recs) == 1 and recs[0]["state"] == "untracked"
              and recs[0]["token"].startswith("untracked-")
              and not os.path.exists(out_reg),
              json.dumps(recs))
    finally:
        MOCK["drop_connection"] = False


if __name__ == "__main__":
    sys.exit(main())
