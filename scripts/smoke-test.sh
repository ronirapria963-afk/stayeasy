#!/usr/bin/env bash
# Smoke test a running StayEasy deployment.
#
# Usage: scripts/smoke-test.sh <base-url> [health-timeout-seconds]
#
# WHAT: 1) waits (with retries) until /health returns 200,
#       2) GET /api/rooms/ must return 200,
#       3) creates a room and deletes it again (proves writes reach DynamoDB).
# WHY:  a deploy that EB calls "Green" can still be broken in ways a health
#       check misses (for example missing DynamoDB permissions for writes).
#       The pipeline rolls back automatically if this script fails.
# Exit code 0 = pass, 1 = fail. Used by CI, rollback.sh and the demos.

set -uo pipefail

BASE_URL="${1:?usage: smoke-test.sh <base-url> [health-timeout-seconds]}"
BASE_URL="${BASE_URL%/}"
HEALTH_TIMEOUT="${2:-120}"

log() { printf '[smoke %s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }

# curl wrapper: prints only the HTTP status code; body goes to the given file.
http() { curl -s -o "${3:-/dev/null}" -w '%{http_code}' --max-time 10 -X "$1" "$2" "${@:4}"; }

body_file="$(mktemp)"
room_id=""
# On exit: remove the temp file, and if a test room was created but not yet
# deleted (a later check failed), delete it so no "S######" room stays in production.
cleanup() {
  [[ -n "$room_id" ]] && curl -s -o /dev/null --max-time 10 -X DELETE "$BASE_URL/api/rooms/$room_id"
  rm -f "$body_file"
}
trap cleanup EXIT

# 1) /health with retries: right after a deploy DNS/targets can need a moment.
deadline=$(( $(date +%s) + HEALTH_TIMEOUT ))
while true; do
  code=$(http GET "$BASE_URL/health" "$body_file")
  if [[ "$code" == "200" ]]; then
    log "PASS /health 200 $(cat "$body_file")"
    break
  fi
  if (( $(date +%s) >= deadline )); then
    log "FAIL /health returned $code after ${HEALTH_TIMEOUT}s: $(head -c 300 "$body_file")"
    exit 1
  fi
  log "waiting: /health returned $code, retrying in 5s"
  sleep 5
done

# 2) Read path through nginx -> rooms-service -> DynamoDB.
code=$(http GET "$BASE_URL/api/rooms/" "$body_file")
[[ "$code" == "200" ]] || { log "FAIL GET /api/rooms/ returned $code"; exit 1; }
log "PASS GET /api/rooms/ 200"

# 3) Write path: create then delete a throwaway room ("S" + 6 digits fits the 10-char limit).
number="S$(( RANDOM % 900000 + 100000 ))"
code=$(http POST "$BASE_URL/api/rooms/" "$body_file" -H 'Content-Type: application/json' \
  -d "{\"number\":\"$number\",\"type\":\"single\",\"price\":1}")
[[ "$code" == "201" ]] || { log "FAIL POST /api/rooms/ returned $code: $(head -c 300 "$body_file")"; exit 1; }
room_id=$(sed -n 's/.*"room_id": *"\([^"]*\)".*/\1/p' "$body_file")
[[ -n "$room_id" ]] || { log "FAIL could not read room_id from create response"; exit 1; }
log "PASS POST /api/rooms/ 201 (room $number)"

code=$(http DELETE "$BASE_URL/api/rooms/$room_id")
[[ "$code" == "204" ]] || { log "FAIL DELETE /api/rooms/<id> returned $code"; exit 1; }
room_id=""   # deleted successfully: nothing for the cleanup trap to do
log "PASS DELETE /api/rooms/<id> 204"

version=$(curl -s --max-time 10 "$BASE_URL/version.json")
log "ALL SMOKE TESTS PASSED (deployed $version)"
