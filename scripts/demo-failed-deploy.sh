#!/usr/bin/env bash
# Demo: prove that a broken release is REJECTED and the old version keeps serving.
#
# Usage: bash scripts/demo-failed-deploy.sh [zero-downtime-seconds=900]
#
# How it works:
#   1. Copies the committed code (git archive HEAD) to a temporary folder.
#   2. In that copy ONLY, sets BREAK_HEALTH="true" for bookings-service, so
#      /health returns 500 on the new instances. main is never changed.
#   3. Starts zero-downtime-check.sh in the background (proves users see no errors).
#   4. `eb deploy`s the broken bundle (label broken-<time>) with the Immutable policy.
#      EB launches a temporary instance, it never passes the ALB health check,
#      and EB discards it. The original instance keeps serving throughout.
#   5. Saves the EB events and a result summary to docs/evidence/.

set -uo pipefail
source "$(dirname "$0")/common.sh"
cd "$REPO_ROOT"
require_aws
mkdir -p "$EVIDENCE_DIR"

MONITOR_SECONDS="${1:-900}"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
LABEL="broken-$(short_sha)-$STAMP"
EVENTS_FILE="$EVIDENCE_DIR/failed-deploy-events-$STAMP.log"
SUMMARY_FILE="$EVIDENCE_DIR/failed-deploy-summary-$STAMP.md"
ZD_FILE="$EVIDENCE_DIR/zero-downtime-during-failed-deploy-$STAMP.log"

URL=$(env_url)
BEFORE=$(current_version)
START_ISO=$(date -u +%FT%TZ)
log "Environment currently runs: $BEFORE"

# ---- 1-2. Build the broken bundle in a temp folder -----------------------------
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
git archive HEAD | tar -x -C "$WORK"
# The default "${BREAK_HEALTH:-false}" becomes a hard-coded "true" in this copy only.
sed -i 's/BREAK_HEALTH: \${BREAK_HEALTH:-false}/BREAK_HEALTH: "true"/' "$WORK/docker-compose.yml"
grep -q 'BREAK_HEALTH: "true"' "$WORK/docker-compose.yml" || die "Could not inject BREAK_HEALTH into the bundle"
# No .git in the copy, so tell the EB CLI not to use git (it zips the folder via .ebignore).
sed -i 's/^  sc: git/  sc: null/' "$WORK/.elasticbeanstalk/config.yml"
(cd "$WORK" && REPO_ROOT="$WORK" write_version_file "$LABEL")
log "Broken bundle prepared (BREAK_HEALTH=true), label $LABEL"

# ---- 3. Watch availability while the deploy runs ----------------------------------
bash "$REPO_ROOT/scripts/zero-downtime-check.sh" "$URL" "$MONITOR_SECONDS" "$ZD_FILE" > /dev/null 2>&1 &
ZD_PID=$!
log "Zero-downtime monitor running for ${MONITOR_SECONDS}s (pid $ZD_PID)"

# ---- 4. Deploy the broken bundle (expected to FAIL) ----------------------------------
log "Deploying the broken release; Elastic Beanstalk should reject it"
(cd "$WORK" && eb deploy "$ENV_NAME" --label "$LABEL" --timeout 40)
DEPLOY_EXIT=$?
log "eb deploy exit code: $DEPLOY_EXIT (non-zero is the expected outcome)"

# Let EB finish cleaning up the temporary instance before checking the result.
wait_for_green 1200 || log "WARNING: environment not Green yet"
AFTER=$(current_version)

# ---- 5. Evidence -------------------------------------------------------------------------
aws elasticbeanstalk describe-events --environment-name "$ENV_NAME" --start-time "$START_ISO" \
  --query 'reverse(Events)[].[EventDate,Severity,Message]' --output text \
  | sed -E 's/[0-9]{12}/XXXXXXXXXXXX/g' > "$EVENTS_FILE"   # redact any account IDs
log "Events saved to ${EVENTS_FILE#$REPO_ROOT/}"

SMOKE_OUTPUT=$(bash "$REPO_ROOT/scripts/smoke-test.sh" "$URL" 60 2>&1); SMOKE_EXIT=$?
echo "$SMOKE_OUTPUT"

log "Waiting for the zero-downtime monitor to finish"
wait "$ZD_PID"

REJECTED=$([[ $DEPLOY_EXIT -ne 0 && "$AFTER" == "$BEFORE" ]] && echo "YES" || echo "NO")
cat > "$SUMMARY_FILE" <<EOF
# Failed deploy demo ($STAMP)

| Check | Result |
|---|---|
| Broken release label | \`$LABEL\` (BREAK_HEALTH=true -> /health returns 500) |
| Version before | \`$BEFORE\` |
| Version after | \`$AFTER\` |
| \`eb deploy\` exit code | $DEPLOY_EXIT |
| Release rejected and old version kept | **$REJECTED** |
| Smoke test after the attempt | $([[ $SMOKE_EXIT -eq 0 ]] && echo PASS || echo FAIL) |
| Zero-downtime log | \`${ZD_FILE#$REPO_ROOT/}\` |
| EB events | \`${EVENTS_FILE#$REPO_ROOT/}\` |

$(grep '^# ' "$ZD_FILE" | tail -6 | sed 's/^# /- /')
EOF
cat "$SUMMARY_FILE"
[[ "$REJECTED" == "YES" && $SMOKE_EXIT -eq 0 ]]
