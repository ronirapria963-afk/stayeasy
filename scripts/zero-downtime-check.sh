#!/usr/bin/env bash
# Measure availability during a deploy: one request every 0.5 s, log each result.
#
# Usage: bash scripts/zero-downtime-check.sh <base-url> [seconds=600] [log-file]
#
# Each tick calls GET <url>/api/rooms/ (the full chain: ALB -> nginx ->
# rooms-service -> DynamoDB) and GET <url>/version.json (which release answered).
# Anything other than HTTP 200 from /api/rooms/ counts as a failure.
# Output: one line per request + a summary, written to docs/evidence/ by default,
# so the log can be submitted as evidence of zero downtime.

set -uo pipefail
source "$(dirname "$0")/common.sh"

URL="${1:?usage: zero-downtime-check.sh <base-url> [seconds] [log-file]}"
URL="${URL%/}"
SECONDS_TO_RUN="${2:-600}"
mkdir -p "$EVIDENCE_DIR"
OUT="${3:-$EVIDENCE_DIR/zero-downtime-$(date -u +%Y%m%dT%H%M%SZ).log}"

total=0; failures=0
declare -A versions=()   # how many requests each release answered
end=$(( $(date +%s) + SECONDS_TO_RUN ))

{
  echo "# Zero-downtime check against $URL for ${SECONDS_TO_RUN}s (interval 0.5s), started $(date -u +%FT%TZ)"
  echo "# time_utc status_api latency_s version"
} | tee "$OUT"

while (( $(date +%s) < end )); do
  # -w prints "status latency"; failures (timeouts, resets) give status 000.
  read -r status latency < <(curl -s -o /dev/null -w '%{http_code} %{time_total}' --max-time 5 "$URL/api/rooms/")
  version=$(curl -s --max-time 5 "$URL/version.json" | sed -n 's/.*"version":"\([^"]*\)".*/\1/p')
  version="${version:-unknown}"
  total=$((total + 1))
  versions["$version"]=$(( ${versions["$version"]:-0} + 1 ))
  marker=""
  if [[ "$status" != "200" ]]; then failures=$((failures + 1)); marker=" FAIL"; fi
  echo "$(date -u +%H:%M:%S.%3N) $status $latency $version$marker" | tee -a "$OUT"
  sleep 0.5
done

{
  echo "# ---- SUMMARY ----"
  echo "# finished: $(date -u +%FT%TZ)"
  echo "# total requests: $total"
  echo "# failed requests: $failures"
  for v in "${!versions[@]}"; do echo "# served by version $v: ${versions[$v]}"; done
  if (( failures == 0 )); then echo "# RESULT: ZERO DOWNTIME (0 failed requests)"; else echo "# RESULT: $failures FAILED REQUESTS"; fi
} | tee -a "$OUT"
log "Log saved to ${OUT#$REPO_ROOT/}"
(( failures == 0 ))
