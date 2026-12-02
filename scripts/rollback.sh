#!/usr/bin/env bash
# Manually roll the environment back to an earlier application version.
#
# Usage: bash scripts/rollback.sh [version-label]
#   no label -> the version created before the one currently running
#              (failed-deploy demo bundles, "broken-*", are skipped)
#
# WHY: every deploy uploads an immutable, labelled bundle to S3, so rolling back
# is just redeploying an old label. It uses the same Immutable policy, so the
# rollback itself is zero-downtime. Afterwards the smoke test must pass.

set -euo pipefail
source "$(dirname "$0")/common.sh"
cd "$REPO_ROOT"
require_aws

CURRENT=$(current_version)
TARGET="${1:-$(previous_version)}"
[[ -n "$TARGET" ]] || die "No previous version found to roll back to"
[[ "$TARGET" != "$CURRENT" ]] || die "Version $TARGET is already deployed"

log "Rolling back $ENV_NAME: $CURRENT -> $TARGET"
eb deploy "$ENV_NAME" --version "$TARGET" --timeout 30
wait_for_green 1800 || die "Environment not Green after rollback"
bash "$REPO_ROOT/scripts/smoke-test.sh" "$(env_url)" 120 || die "Smoke test failed after rollback"
log "Rollback complete: $ENV_NAME now runs $(current_version)"
