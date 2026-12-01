#!/usr/bin/env bash
# Smoke tests for the DIY email tracking pixel Worker.
# Runs against a local wrangler dev server by default, or a deployed Worker.
#
# Usage:
#   TRACKER_BASE_URL=http://localhost:8787 TRACKER_API_SECRET=<secret> bash scripts/smoke-test.sh
#   TRACKER_BASE_URL=https://<your-worker>.workers.dev TRACKER_API_SECRET=<secret> bash scripts/smoke-test.sh
#
# Exits non-zero on the first failure. Prints PASS/FAIL per check.
# Never sends any email. Uses only placeholder addresses (example.com).

set -u
BASE="${TRACKER_BASE_URL:-http://localhost:8787}"
SECRET="${TRACKER_API_SECRET:-}"
FAIL=0

say()  { printf '%s\n' "$*"; }
pass() { printf 'PASS: %s\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*"; FAIL=1; }

if [ -z "$SECRET" ]; then
  echo "ERROR: set TRACKER_API_SECRET (the tracker API secret) before running." >&2
  exit 2
fi

# Authenticated curl helpers (kept as functions so the Authorization header
# stays one argument — never interpolate it into a quoted command string).
# Body goes to /tmp/smoke-body.json; HTTP status goes to /tmp/smoke-code.txt
# (files, because command substitution runs functions in a subshell).
api() { # api <method> <path> [json-body]  -> prints body
  local method="$1" path="$2" body="${3:-}" code
  if [ -n "$body" ]; then
    code=$(curl -s -o /tmp/smoke-body.json -w '%{http_code}' -X "$method" \
      "$BASE$path" -H "Authorization: Bearer $SECRET" -H 'Content-Type: application/json' -d "$body")
  else
    code=$(curl -s -o /tmp/smoke-body.json -w '%{http_code}' -X "$method" \
      "$BASE$path" -H "Authorization: Bearer $SECRET")
  fi
  printf '%s' "$code" > /tmp/smoke-code.txt
  cat /tmp/smoke-body.json
}
api_noauth() { # api_noauth <method> <path> [json-body]
  local method="$1" path="$2" body="${3:-}" code
  if [ -n "$body" ]; then
    code=$(curl -s -o /tmp/smoke-body.json -w '%{http_code}' -X "$method" \
      "$BASE$path" -H 'Content-Type: application/json' -d "$body")
  else
    code=$(curl -s -o /tmp/smoke-body.json -w '%{http_code}' -X "$method" "$BASE$path")
  fi
  printf '%s' "$code" > /tmp/smoke-code.txt
  cat /tmp/smoke-body.json
}
code() { cat /tmp/smoke-code.txt; }

say "== Smoke tests against $BASE =="

# 0. Start clean: make sure logging is enabled (a previous run may have
#    left the kill switch on).
api POST /api/kill-switch '{"logging_enabled":true}' >/dev/null
[ "$(code)" = "200" ] && pass "kill switch reset to logging enabled" || fail "kill switch reset to logging enabled"

# 1. Liveness probe (public, no data).
curl -sf "$BASE/healthz" | grep -q '"ok":true' && pass "healthz returns ok" || fail "healthz returns ok"

# 2. Pixel with a tampered token still returns a valid GIF (and logs nothing).
curl -sf -o /tmp/smoke-pixel.gif "$BASE/p/deadbeefdeadbeefdeadbeefdeadbeef.0123456789abcdef0123456789abcdef.gif" \
  && python3 -c "import sys; d=open('/tmp/smoke-pixel.gif','rb').read(); sys.exit(0 if d[:6]==b'GIF89a' and len(d)>0 else 1)" \
  && pass "pixel with tampered token still returns a valid GIF" \
  || fail "pixel with tampered token still returns a valid GIF"

# 3. Unauthenticated API call is refused with 401 and records nothing.
api_noauth POST /api/messages '{}' >/dev/null
[ "$(code)" = "401" ] && pass "register without API key is refused (401)" || fail "register without API key is refused (401)"

# 4. Register a message (idempotency key: account|recipient|batch|message_ref).
# A fresh message_ref per run, so re-runs register a new token instead of
# returning the previous run's record (duplicate protection is itself
# tested in step 5).
RUN_REF="smoke-$(date +%s)"
REG_JSON=$(api POST /api/messages "{\"sending_account\":\"sender@example.com\",\"recipient\":\"recipient@example.com\",\"batch\":\"smoke-test\",\"message_ref\":\"$RUN_REF\"}")
[ "$(code)" = "201" ] && pass "register returns 201" || fail "register returns 201 (got $(code))"
TOKEN=$(printf '%s' "$REG_JSON" | python3 -c "import sys,json;print(json.load(sys.stdin).get('token',''))")
PIXEL=$(printf '%s' "$REG_JSON" | python3 -c "import sys,json;print(json.load(sys.stdin).get('pixel_url',''))")
[ -n "$TOKEN" ] && [ -n "$PIXEL" ] && pass "token + pixel URL present" || fail "token + pixel URL present"

# 5. Duplicate registration returns the SAME token (200, no second record).
DUP_JSON=$(api POST /api/messages "{\"sending_account\":\"sender@example.com\",\"recipient\":\"recipient@example.com\",\"batch\":\"smoke-test\",\"message_ref\":\"$RUN_REF\"}")
DUP_TOKEN=$(printf '%s' "$DUP_JSON" | python3 -c "import sys,json;print(json.load(sys.stdin).get('token',''))")
[ "$(code)" = "200" ] && [ "$DUP_TOKEN" = "$TOKEN" ] && pass "duplicate registration returns existing token" || fail "duplicate registration returns existing token"

# 6. Request the pixel with a normal user-agent: GIF + one observed request.
curl -sf -o /dev/null "$PIXEL" -A 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36' \
  && pass "pixel request returns GIF" || fail "pixel request returns GIF"
sleep 1
REPORT_JSON=$(api GET "/api/reports/token/$TOKEN")
COUNT=$(printf '%s' "$REPORT_JSON" | python3 -c "import sys,json;print(json.load(sys.stdin)['observed_request_count'])")
[ "$COUNT" = "1" ] && pass "one observed request recorded for the token" || fail "one observed request recorded for the token (got: $COUNT)"
printf '%s' "$REPORT_JSON" | python3 -c "import sys,json; sys.exit(0 if any(e['classification']=='unknown' for e in json.load(sys.stdin)['events']) else 1)" \
  && pass "report labels the request unknown, never human" || fail "report labels the request unknown, never human"

# 7. Proxy user-agent is classified automatic.
curl -sf -o /dev/null "$PIXEL" -A 'GoogleImageProxy' || true
sleep 1
REPORT_JSON=$(api GET "/api/reports/token/$TOKEN")
printf '%s' "$REPORT_JSON" | python3 -c "import sys,json; sys.exit(0 if any(e['classification']=='automatic' for e in json.load(sys.stdin)['events']) else 1)" \
  && pass "GoogleImageProxy request classified automatic" || fail "GoogleImageProxy request classified automatic"

# 8. Mark sent, then a retry-after-success is blocked.
api POST "/api/messages/$TOKEN/sent" '{"gmail_message_id":"test-gmail-id-123"}' >/dev/null
[ "$(code)" = "200" ] && pass "mark-sent stores Gmail message ID" || fail "mark-sent stores Gmail message ID (got $(code))"
api POST "/api/messages/$TOKEN/failed" '{"reason":"simulated","retrying":true}' >/dev/null
[ "$(code)" = "409" ] && pass "retry after success is blocked (409)" || fail "retry after success is blocked (409) (got $(code))"

# 9. Kill switch: logging off -> pixel still served, nothing logged;
#    logging on -> logging resumes. (Flag is read from D1 on every request.)
api POST /api/kill-switch '{"logging_enabled":false}' >/dev/null
[ "$(code)" = "200" ] && pass "kill switch set (logging off)" || fail "kill switch set (logging off)"
BEFORE=$(api GET "/api/reports/token/$TOKEN" | python3 -c "import sys,json;print(json.load(sys.stdin)['observed_request_count'])")
curl -sf -o /dev/null "$PIXEL" || true
sleep 1
AFTER=$(api GET "/api/reports/token/$TOKEN" | python3 -c "import sys,json;print(json.load(sys.stdin)['observed_request_count'])")
[ "$BEFORE" = "$AFTER" ] && pass "kill switch stops logging (pixel still served)" || fail "kill switch stops logging (pixel still served)"
api POST /api/kill-switch '{"logging_enabled":true}' >/dev/null
curl -sf -o /dev/null "$PIXEL" || true
sleep 1
RESUMED=$(api GET "/api/reports/token/$TOKEN" | python3 -c "import sys,json;print(json.load(sys.stdin)['observed_request_count'])")
[ "$RESUMED" -gt "$AFTER" ] && pass "logging resumes after kill switch off" || fail "logging resumes after kill switch off"

# 10. Batch + recipient reports work.
api GET "/api/reports/batch/smoke-test" | grep -q "$TOKEN" \
  && pass "batch report lists the token" || fail "batch report lists the token"
api GET "/api/reports/recipient?address=recipient@example.com" | grep -q "$TOKEN" \
  && pass "recipient report lists the token" || fail "recipient report lists the token"

# 11. Global default is the confirmed default: different-signal repeats
#     only (same-signal excluded, different-signal included).
api GET /api/settings | grep -q '"default_repeat_mode_name":"different-signal-only"' \
  && pass "global default is different-signal-only" || fail "global default is different-signal-only"

# Helper: register a message with the given JSON body, then request its
# pixel three times — desktop UA, desktop UA again (same signal), then a
# mobile UA (different signal). Sets REG_TOKEN / REG_PIXEL.
UA_DESKTOP='Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36'
UA_MOBILE='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148'
reg_and_hit3() { # reg_and_hit3 <json-body>
  local reg_json
  reg_json=$(api POST /api/messages "$1")
  REG_TOKEN=$(printf '%s' "$reg_json" | python3 -c "import sys,json;print(json.load(sys.stdin).get('token',''))")
  REG_PIXEL=$(printf '%s' "$reg_json" | python3 -c "import sys,json;print(json.load(sys.stdin).get('pixel_url',''))")
  REG_JSON="$reg_json"
  curl -sf -o /dev/null "$REG_PIXEL" -A "$UA_DESKTOP" || true
  sleep 1
  curl -sf -o /dev/null "$REG_PIXEL" -A "$UA_DESKTOP" || true
  sleep 1
  curl -sf -o /dev/null "$REG_PIXEL" -A "$UA_MOBILE" || true
  sleep 1
}
# Assert helper: python reads the report JSON on stdin and exits 0 only
# if the stated receipt/additional split and signal relations hold.
assert_split() { # assert_split <expected receipts> <expected additional> <expected relations csv> <description>
  local want_receipts="$1" want_additional="$2" want_relations="$3" desc="$4"
  api GET "/api/reports/token/$REG_TOKEN" | python3 -c "
import sys, json
r = json.load(sys.stdin)
relations = ','.join(e['signal_relation'] for e in r['events'])
ok = (r['observed_request_count'] == 3
      and r['receipt_count'] == $want_receipts and len(r['receipt_events']) == $want_receipts
      and len(r['additional_observed_requests']) == $want_additional
      and relations == '$want_relations'
      and r['first_observed_at'] == r['receipt_events'][0]['observed_at'])
sys.exit(0 if ok else 1)" \
  && pass "$desc" || fail "$desc"
}

# 12. Per-message different-signal-only (the global default, explicit):
#     first + mobile repeat are receipts; the desktop repeat is additional.
REF_DIFF="smoke-repeat-diff-$(date +%s)"
reg_and_hit3 "{\"sending_account\":\"sender@example.com\",\"recipient\":\"recipient@example.com\",\"batch\":\"smoke-test-repeat\",\"message_ref\":\"$REF_DIFF\",\"include_repeat_same_signal\":false,\"include_repeat_different_signal\":true}"
[ "$(code)" = "201" ] && pass "register with per-message different-signal-only returns 201" || fail "register with per-message different-signal-only returns 201 (got $(code))"
printf '%s' "$REG_JSON" | grep -q '"mode":"different-signal-only"' \
  && pass "registration response names mode different-signal-only" || fail "registration response names mode different-signal-only"
printf '%s' "$REG_JSON" | grep -q '"level":"message"' \
  && pass "per-message choices record level message" || fail "per-message choices record level message"
assert_split 2 1 "first,same,different" "different-signal-only: 3 requests logged, 2 receipts + 1 additional, relations first/same/different"
api GET "/api/reports/token/$REG_TOKEN" | python3 -c "
import sys, json
r = json.load(sys.stdin)
labels = [e['label'] for e in r['receipt_events']]
ok = (labels[0] == 'first observed request'
      and labels[1] == 'additional request with a different app/device signal'
      and r['additional_observed_requests'][0]['label'] == 'additional observed request (same app/device signal)')
sys.exit(0 if ok else 1)" \
  && pass "different-signal-only: receipt labels use the documented wording" || fail "different-signal-only: receipt labels use the documented wording"

# 13. Per-message first-only: only the first request is a receipt.
REF_FIRST="smoke-repeat-first-$(date +%s)"
reg_and_hit3 "{\"sending_account\":\"sender@example.com\",\"recipient\":\"recipient@example.com\",\"batch\":\"smoke-test-repeat\",\"message_ref\":\"$REF_FIRST\",\"include_repeat_same_signal\":false,\"include_repeat_different_signal\":false}"
[ "$(code)" = "201" ] && pass "register with per-message first-only returns 201" || fail "register with per-message first-only returns 201 (got $(code))"
assert_split 1 2 "first,same,different" "first-only: 3 requests logged, 1 receipt + 2 additional"

# 14. Per-message all: every request is a receipt event.
REF_ALL="smoke-repeat-all-$(date +%s)"
reg_and_hit3 "{\"sending_account\":\"sender@example.com\",\"recipient\":\"recipient@example.com\",\"batch\":\"smoke-test-repeat\",\"message_ref\":\"$REF_ALL\",\"include_repeat_same_signal\":true,\"include_repeat_different_signal\":true}"
[ "$(code)" = "201" ] && pass "register with per-message all returns 201" || fail "register with per-message all returns 201 (got $(code))"
assert_split 3 0 "first,same,different" "all: 3 requests logged, 3 receipts, no additional list"

# 15. Per-message same-signal-only: first + desktop repeat are receipts;
#     the mobile (different-signal) repeat is additional.
REF_SAME="smoke-repeat-same-$(date +%s)"
reg_and_hit3 "{\"sending_account\":\"sender@example.com\",\"recipient\":\"recipient@example.com\",\"batch\":\"smoke-test-repeat\",\"message_ref\":\"$REF_SAME\",\"include_repeat_same_signal\":true,\"include_repeat_different_signal\":false}"
[ "$(code)" = "201" ] && pass "register with per-message same-signal-only returns 201" || fail "register with per-message same-signal-only returns 201 (got $(code))"
assert_split 2 1 "first,same,different" "same-signal-only: 3 requests logged, 2 receipts + 1 additional"

# 16. Three-level precedence (global -> batch -> message) and report-time
#     override (T15): changing the mode changes only what the report
#     shows — never the events or the first observed time.
# Batch setting for one batch: all repeats.
api POST /api/batches/smoke-precedence/settings '{"include_repeat_same_signal":true,"include_repeat_different_signal":true}' >/dev/null
[ "$(code)" = "200" ] && pass "batch setting stored (all)" || fail "batch setting stored (all) (got $(code))"
api GET /api/batches/smoke-precedence/settings | grep -q '"mode":"all"' \
  && pass "batch setting GET returns mode all" || fail "batch setting GET returns mode all"
# A registration in that batch that omits the choices inherits the batch setting.
REG_BATCH=$(api POST /api/messages "{\"sending_account\":\"sender@example.com\",\"recipient\":\"recipient@example.com\",\"batch\":\"smoke-precedence\",\"message_ref\":\"smoke-prec-batch-$(date +%s)\"}")
printf '%s' "$REG_BATCH" | grep -q '"mode":"all"' && printf '%s' "$REG_BATCH" | grep -q '"level":"batch"' \
  && pass "registration in the batch inherits batch setting (all, level batch)" || fail "registration in the batch inherits batch setting (all, level batch)"
# A per-message choice in the same batch overrides the batch setting.
REG_MSG=$(api POST /api/messages "{\"sending_account\":\"sender@example.com\",\"recipient\":\"recipient@example.com\",\"batch\":\"smoke-precedence\",\"message_ref\":\"smoke-prec-msg-$(date +%s)\",\"include_repeat_same_signal\":false,\"include_repeat_different_signal\":false}")
printf '%s' "$REG_MSG" | grep -q '"mode":"first-only"' && printf '%s' "$REG_MSG" | grep -q '"level":"message"' \
  && pass "per-message choice overrides the batch setting (first-only, level message)" || fail "per-message choice overrides the batch setting (first-only, level message)"
# A registration with no batch and no choices inherits the global default.
REG_GLOB=$(api POST /api/messages "{\"sending_account\":\"sender@example.com\",\"recipient\":\"recipient@example.com\",\"message_ref\":\"smoke-prec-glob-$(date +%s)\"}")
printf '%s' "$REG_GLOB" | grep -q '"mode":"different-signal-only"' && printf '%s' "$REG_GLOB" | grep -q '"level":"global"' \
  && pass "registration with no batch inherits the global default (different-signal-only, level global)" || fail "registration with no batch inherits the global default (different-signal-only, level global)"
# Report-time override on the first-only token from above: hit its pixel
# twice more, then re-run the report in 'all' mode — receipts change,
# events and first observed time do not.
TOKEN_MSG=$(printf '%s' "$REG_MSG" | python3 -c "import sys,json;print(json.load(sys.stdin).get('token',''))")
PIXEL_MSG=$(printf '%s' "$REG_MSG" | python3 -c "import sys,json;print(json.load(sys.stdin).get('pixel_url',''))")
curl -sf -o /dev/null "$PIXEL_MSG" -A "$UA_DESKTOP" || true
sleep 1
curl -sf -o /dev/null "$PIXEL_MSG" -A "$UA_MOBILE" || true
sleep 1
BASE_REPORT=$(api GET "/api/reports/token/$TOKEN_MSG")
OVERRIDE_REPORT=$(api GET "/api/reports/token/$TOKEN_MSG?include_same=1&include_different=1")
printf '%s' "$BASE_REPORT" | python3 -c "
import sys, json
r = json.load(sys.stdin)
sys.exit(0 if (r['repeat_setting']['mode'] == 'first-only' and r['receipt_count'] == 1 and r['observed_request_count'] == 2) else 1)" \
  && pass "stored first-only report shows 1 receipt of 2 logged requests" || fail "stored first-only report shows 1 receipt of 2 logged requests"
printf '%s' "$OVERRIDE_REPORT" | python3 -c "
import sys, json
r = json.load(sys.stdin)
sys.exit(0 if (r['repeat_setting']['mode'] == 'all' and r['repeat_setting']['level'] == 'report-override'
               and r['receipt_count'] == 2 and r['observed_request_count'] == 2) else 1)" \
  && pass "report-time override to all shows 2 receipts, level report-override" || fail "report-time override to all shows 2 receipts, level report-override"
printf '%s' "$BASE_REPORT" > /tmp/smoke-base.json
printf '%s' "$OVERRIDE_REPORT" > /tmp/smoke-override.json
python3 -c "
import sys, json
b = json.load(open('/tmp/smoke-base.json'))
o = json.load(open('/tmp/smoke-override.json'))
ok = (b['events'] == o['events']
      and b['first_observed_at'] == o['first_observed_at']
      and b['observed_request_count'] == o['observed_request_count'])
sys.exit(0 if ok else 1)" \
  && pass "override changes only what the report shows — events and first observed time are identical" || fail "override changes only what the report shows — events and first observed time are identical"
# A second run without the override returns to the stored mode.
api GET "/api/reports/token/$TOKEN_MSG" | grep -q '"mode":"first-only"' \
  && pass "re-running without the override returns to the stored first-only mode" || fail "re-running without the override returns to the stored first-only mode"
# An override with only one choice is rejected.
api GET "/api/reports/token/$TOKEN_MSG?include_same=1" >/dev/null
[ "$(code)" = "400" ] && pass "report-time override with one choice is rejected (400)" || fail "report-time override with one choice is rejected (400) (got $(code))"

# 17. An automatic repeat keeps its label in every mode (T16): a
#     GoogleImageProxy repeat has a different signal from the desktop
#     baseline, so it is included as a receipt under different-signal-only
#     — but it stays labelled automatic, never a recipient view. The
#     report note states the hard limit in words.
REF_AUTO="smoke-repeat-auto-$(date +%s)"
REG_AUTO=$(api POST /api/messages "{\"sending_account\":\"sender@example.com\",\"recipient\":\"recipient@example.com\",\"batch\":\"smoke-test-repeat\",\"message_ref\":\"$REF_AUTO\",\"include_repeat_same_signal\":false,\"include_repeat_different_signal\":true}")
TOKEN_AUTO=$(printf '%s' "$REG_AUTO" | python3 -c "import sys,json;print(json.load(sys.stdin).get('token',''))")
PIXEL_AUTO=$(printf '%s' "$REG_AUTO" | python3 -c "import sys,json;print(json.load(sys.stdin).get('pixel_url',''))")
curl -sf -o /dev/null "$PIXEL_AUTO" -A "$UA_DESKTOP" || true
sleep 1
curl -sf -o /dev/null "$PIXEL_AUTO" -A 'GoogleImageProxy' || true
sleep 1
REPORT_AUTO=$(api GET "/api/reports/token/$TOKEN_AUTO")
printf '%s' "$REPORT_AUTO" | python3 -c "
import sys, json
r = json.load(sys.stdin)
auto = [e for e in r['receipt_events'] if e['classification'] == 'automatic']
ok = (r['receipt_count'] == 2 and len(auto) == 1
      and auto[0]['signal_relation'] == 'different'
      and auto[0]['label'] == 'additional request with a different app/device signal'
      and 'only a clue' in r['note']
      and 'no repeat is ever reported as a proven second device' in r['note'])
sys.exit(0 if ok else 1)" \
  && pass "automatic different-signal repeat stays labelled automatic and the note states the hard limit" || fail "automatic different-signal repeat stays labelled automatic and the note states the hard limit"

# 18. Batch settings round-trip + clear, and invalid values are rejected.
api POST /api/batches/smoke-clear/settings '{"include_repeat_same_signal":false,"include_repeat_different_signal":false}' >/dev/null
[ "$(code)" = "200" ] && pass "batch setting stored for clear test" || fail "batch setting stored for clear test (got $(code))"
api DELETE /api/batches/smoke-clear/settings >/dev/null
[ "$(code)" = "200" ] && pass "batch setting cleared (DELETE)" || fail "batch setting cleared (DELETE) (got $(code))"
api GET /api/batches/smoke-clear/settings >/dev/null
[ "$(code)" = "404" ] && pass "cleared batch setting reads 404" || fail "cleared batch setting reads 404 (got $(code))"
api GET /api/batches/no-such-batch/settings >/dev/null
[ "$(code)" = "404" ] && pass "unknown batch setting reads 404" || fail "unknown batch setting reads 404 (got $(code))"
api POST /api/messages "{\"sending_account\":\"sender@example.com\",\"recipient\":\"recipient@example.com\",\"batch\":\"smoke-test-repeat\",\"message_ref\":\"smoke-repeat-legacy-$(date +%s)\",\"repeat_mode\":\"all\"}" >/dev/null
[ "$(code)" = "400" ] && pass "legacy repeat_mode field is rejected (400)" || fail "legacy repeat_mode field is rejected (400) (got $(code))"
api POST /api/messages "{\"sending_account\":\"sender@example.com\",\"recipient\":\"recipient@example.com\",\"batch\":\"smoke-test-repeat\",\"message_ref\":\"smoke-repeat-badbool-$(date +%s)\",\"include_repeat_same_signal\":\"yes\"}" >/dev/null
[ "$(code)" = "400" ] && pass "non-boolean include_repeat_same_signal is rejected (400)" || fail "non-boolean include_repeat_same_signal is rejected (400) (got $(code))"
api POST /api/settings '{"default_repeat_mode":"all"}' >/dev/null
[ "$(code)" = "400" ] && pass "legacy default_repeat_mode setting is rejected (400)" || fail "legacy default_repeat_mode setting is rejected (400) (got $(code))"
api POST /api/settings '{"default_include_repeat_same_signal":"yes"}' >/dev/null
[ "$(code)" = "400" ] && pass "non-boolean global default is rejected (400)" || fail "non-boolean global default is rejected (400) (got $(code))"
api POST /api/batches/smoke-test-repeat/settings '{}' >/dev/null
[ "$(code)" = "400" ] && pass "batch setting with no choices is rejected (400)" || fail "batch setting with no choices is rejected (400) (got $(code))"

say "== Done: $([ "$FAIL" = 0 ] && echo ALL PASS || echo FAILURES PRESENT) =="
exit "$FAIL"
