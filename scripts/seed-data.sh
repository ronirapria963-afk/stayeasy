#!/usr/bin/env bash
# Add 5 sample rooms through the public API, but only if there are no rooms yet.
#
# Usage: bash scripts/seed-data.sh [base-url]   (default: the environment URL)
#
# WHY through the API instead of writing to DynamoDB directly: it exercises the
# real path (ALB -> nginx -> rooms-service -> DynamoDB) and its validation, and
# a demo starts with realistic data.

set -euo pipefail
source "$(dirname "$0")/common.sh"

URL="${1:-}"
if [[ -z "$URL" ]]; then
  require_aws
  URL=$(env_url)
fi
URL="${URL%/}"

body=$(curl -s --fail --max-time 10 "$URL/api/rooms/") || die "GET $URL/api/rooms/ failed; is the app healthy?"
# `|| true`: grep exits 1 when there are no rooms, which pipefail would treat as an error.
count=$( { grep -o '"room_id"' <<<"$body" || true; } | wc -l | tr -d ' ')
if [[ "$count" != "0" ]]; then
  log "Rooms table already has $count room(s); not seeding"
  exit 0
fi

# number:type:price:status
for room in "101:single:79.00:available" "102:double:109.00:available" "201:double:119.00:available" \
            "202:suite:229.00:available" "301:suite:259.00:maintenance"; do
  IFS=: read -r number type price status <<<"$room"
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X POST "$URL/api/rooms/" \
    -H 'Content-Type: application/json' \
    -d "{\"number\":\"$number\",\"type\":\"$type\",\"price\":$price,\"status\":\"$status\"}")
  [[ "$code" == "201" ]] || die "Seeding room $number failed with HTTP $code"
  log "Seeded room $number ($type, $price, $status)"
done
log "Seed data done"
