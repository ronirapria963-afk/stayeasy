#!/usr/bin/env bash
# Copy the current AWS Academy lab credentials into GitHub Actions secrets.
#
# Usage: bash scripts/refresh-github-aws-secrets.sh
#
# WHY: lab credentials are temporary (about 4 hours) and include a session token,
#      so the pipeline's secrets must be refreshed every lab session before a deploy.
# SAFETY: values are read from ~/.aws/credentials and piped straight into
#      `gh secret set` on stdin. They are never echoed, logged or put on a command
#      line (where other processes could see them).
# Also makes sure the GitHub environment "production" exists (idempotent).

set -euo pipefail
source "$(dirname "$0")/common.sh"

CREDS_FILE="${AWS_SHARED_CREDENTIALS_FILE:-$HOME/.aws/credentials}"
[[ -f "$CREDS_FILE" ]] || die "No credentials file at ~/.aws/credentials (run checkpoint M2 first)"
command -v gh >/dev/null || die "GitHub CLI (gh) not found"
gh auth status >/dev/null 2>&1 || die "gh is not logged in: run 'gh auth login --web'"

# Read one key from the [default] section. tr strips Windows CR characters.
read_key() {
  tr -d '\r' < "$CREDS_FILE" | awk -v key="$1" '
    /^\[/ { in_default = ($0 == "[default]") }
    in_default {
      split($0, kv, "=")
      name = kv[1]; gsub(/[ \t]/, "", name)
      if (name == key) { sub(/^[^=]*=[ \t]*/, ""); sub(/[ \t]+$/, ""); print; exit }
    }'
}

# Check the credentials work before uploading them (fails fast on stale ones).
require_aws

repo=$(gh repo view --json nameWithOwner -q .nameWithOwner)
for pair in "AWS_ACCESS_KEY_ID:aws_access_key_id" "AWS_SECRET_ACCESS_KEY:aws_secret_access_key" "AWS_SESSION_TOKEN:aws_session_token"; do
  secret_name="${pair%%:*}"
  key="${pair##*:}"
  value="$(read_key "$key")"
  [[ -n "$value" ]] || die "$key not found in [default] of the credentials file"
  printf '%s' "$value" | gh secret set "$secret_name" --repo "$repo" >/dev/null
  log "Updated secret $secret_name (value not shown)"
done
unset value

# GitHub environment used by the deploy job (protects and labels production deploys).
gh api --method PUT "repos/$repo/environments/production" >/dev/null
log "GitHub environment 'production' exists"
log "Done. Secrets refreshed for $repo"
