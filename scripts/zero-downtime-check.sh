#!/usr/bin/env bash
# Measure availability during a deploy: one request every 0.5 s, log each result.
#
# Usage: bash scripts/zero-downtime-check.sh <base-url> [seconds=600] [log-file]
#
# Each tick calls GET <url>/api/rooms/ (the full chain: ALB -> nginx ->
# rooms-service -> DynamoDB) and GET <url>/version.json (which release answered),
# in parallel, then waits so that a new tick starts every 0.5 s (or as soon as the
# previous one finished, if the requests took longer).
# Anything other than HTTP 200 from /api/rooms/ counts as a failure. Status 000
# means curl got no HTTP response at all (network/DNS problem on the client or a
# refused connection); the curl error is logged so it can be told apart from a
# server error, and server-side errors should be cross-checked with ALB metrics.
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
  echo "# Zero-downtime check against $URL for ${SECONDS_TO_RUN}s (target interval 0.5s), started $(date -u +%FT%TZ)"
  echo "# time_utc status_api latency_s version [FAIL curl-error]"
} | tee "$OUT"

tmp_dir=$(mktemp -d)
trap 'rm -rf "$tmp_dir"' EXIT
while (( $(date +%s) < end )); do
  tick_start=$(date +%s%N)
  # Both requests in parallel so one tick takes ~one request time, not two.
  # -w prints "status latency errormsg"; failures (timeouts, resets, DNS) give status 000.
  curl -s -o /dev/null -w '%{http_code} %{time_total} %{errormsg}' --max-time 5 "$URL/api/rooms/" > "$tmp_dir/api" 2>/dev/null &
  curl -s --max-time 5 "$URL/version.json" > "$tmp_dir/ver" 2>/dev/null &
  wait
  read -r status latency errormsg < "$tmp_dir/api"
  version=$(sed -n 's/.*"version":"\([^"]*\)".*/\1/p' "$tmp_dir/ver")
  version="${version:-unknown}"
  total=$((total + 1))
  versions["$version"]=$(( ${versions["$version"]:-0} + 1 ))
  marker=""
  if [[ "$status" != "200" ]]; then failures=$((failures + 1)); marker=" FAIL ${errormsg:-no-error-text}"; fi
  echo "$(date -u +%H:%M:%S.%3N) $status $latency $version$marker" | tee -a "$OUT"
  # Sleep only for what is left of the 0.5 s tick.
  elapsed_ms=$(( ($(date +%s%N) - tick_start) / 1000000 ))
  (( elapsed_ms < 500 )) && sleep "0.$(printf '%03d' $((500 - elapsed_ms)))"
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
