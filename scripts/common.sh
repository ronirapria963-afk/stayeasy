#!/usr/bin/env bash
# Shared settings and helper functions, sourced by the other scripts and by CI.
#
# WHY one shared file: resource names, the "wait for Green" loop and the version
# lookup must be identical everywhere (setup, deploy, rollback, demos), otherwise
# a rename in one place silently breaks another.
#
# Nothing in here prints credentials or AWS account IDs.

# ---- Names (single source of truth) ----------------------------------------
APP_NAME="stayeasy"
ENV_NAME="stayeasy-prod"
REGION="us-east-1"
ROOMS_TABLE="stayeasy-rooms"
BOOKINGS_TABLE="stayeasy-bookings"
SNS_TOPIC_NAME="stayeasy-alerts"
DASHBOARD_NAME="stayeasy"
ALARM_5XX="stayeasy-target-5xx"
ALARM_UNHEALTHY="stayeasy-unhealthy-hosts"

export AWS_DEFAULT_REGION="$REGION"
export AWS_PAGER=""   # never open a pager (it would hang non-interactive scripts)

# Repo root, so scripts work no matter which folder they are started from.
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVIDENCE_DIR="$REPO_ROOT/docs/evidence"

# On Windows (Git Bash) the installers put aws/gh outside the default PATH, and a
# non-interactive shell does not read ~/.bashrc. Harmless on Linux.
export PATH="$HOME/bin:$PATH:/c/Program Files/Amazon/AWSCLIV2:/c/Program Files/GitHub CLI"

# If the `eb` launcher cannot run (Windows Application Control blocks pip's eb.exe
# on some machines), call the EB CLI through Python instead.
# sys.argv[0] is set to "eb" because the EB CLI reads its own program name from it
# (for help and error messages); otherwise it would show "-c".
if ! eb --version >/dev/null 2>&1; then
  eb() { python -c "import sys; sys.argv[0]='eb'; from ebcli.core.ebcore import main; sys.exit(main())" "$@"; }
fi

# ---- Logging ------------------------------------------------------------------
log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
die() { log "ERROR: $*" >&2; exit 1; }

# ---- AWS helpers --------------------------------------------------------------

# Fail early with a clear message if the lab credentials are missing or expired.
require_aws() {
  if ! aws sts get-caller-identity --query Arn --output text >/dev/null 2>&1; then
    die "AWS credentials are missing or expired. Start the lab, paste fresh credentials into ~/.aws/credentials (checkpoint M2), then retry."
  fi
}

# True if the environment exists and is not terminated.
env_exists() {
  local status
  status=$(aws elasticbeanstalk describe-environments --application-name "$APP_NAME" \
    --environment-names "$ENV_NAME" --no-include-deleted \
    --query 'Environments[0].Status' --output text 2>/dev/null)
  [[ -n "$status" && "$status" != "None" && "$status" != "Terminated" && "$status" != "Terminating" ]]
}

# Public URL of the environment (http://<cname>).
env_url() {
  local cname
  cname=$(aws elasticbeanstalk describe-environments --environment-names "$ENV_NAME" --no-include-deleted \
    --query 'Environments[0].CNAME' --output text)
  [[ -n "$cname" && "$cname" != "None" ]] || die "Environment $ENV_NAME not found"
  echo "http://$cname"
}

# Version label currently deployed to the environment.
current_version() {
  aws elasticbeanstalk describe-environments --environment-names "$ENV_NAME" --no-include-deleted \
    --query 'Environments[0].VersionLabel' --output text
}

# The version created just before the one now running. Skips versions that must
# never be restored: labels starting with "broken-" (failed-deploy demo bundles) and
# versions the pipeline marked "ROLLED-BACK" in their description (failed smoke test).
previous_version() {
  local current
  current=$(current_version)
  aws elasticbeanstalk describe-application-versions --application-name "$APP_NAME" \
    --query "reverse(sort_by(ApplicationVersions,&DateCreated))[?VersionLabel=='$current' || !starts_with(Description || '', 'ROLLED-BACK')].VersionLabel" --output text \
    | tr '\t' '\n' | tr -d '\r' | grep -v '^broken-' \
    | awk -v cur="$current" 'found { print; exit } $0 == cur { found = 1 }'
}

# Wait until the environment is Ready + Green. Prints each status change.
# Arg 1: timeout in seconds (default 1200). Returns 1 on timeout.
wait_for_green() {
  local timeout="${1:-1200}" start last="" status health
  start=$(date +%s)
  while true; do
    read -r status health < <(aws elasticbeanstalk describe-environments --environment-names "$ENV_NAME" \
      --no-include-deleted --query 'Environments[0].[Status,Health]' --output text | tr -d '\r')
    if [[ "$status $health" != "$last" ]]; then
      log "Environment $ENV_NAME: status=$status health=$health"
      last="$status $health"
    fi
    [[ "$status" == "Ready" && "$health" == "Green" ]] && return 0
    # Learner Lab quirk: after a lab session expires, EB's health monitor can keep
    # reporting "Access denied ... LabRole" (Yellow) although the app is healthy.
    # Accept Yellow only when that is the ONLY cause and the app's /health is 200.
    if [[ "$status" == "Ready" && "$health" == "Yellow" ]]; then
      local other_causes
      other_causes=$(aws elasticbeanstalk describe-environment-health --environment-name "$ENV_NAME" \
        --attribute-names Causes --query 'Causes' --output text | tr '\t' '\n' | grep -v '^Access denied while accessing' | grep -c . || true)
      if [[ "$other_causes" == "0" ]] && curl -sf --max-time 10 -o /dev/null "$(env_url)/health"; then
        log "Accepting Yellow: only cause is the Learner Lab 'Access denied ... LabRole' monitor warning; /health is 200"
        return 0
      fi
    fi
    if (( $(date +%s) - start > timeout )); then
      log "Timed out after ${timeout}s waiting for Ready/Green"
      return 1
    fi
    sleep 15
  done
}

# Write the version label into a generated .ebextensions file. EB applies it as
# the APP_VERSION environment property during the deploy, docker-compose passes
# it to nginx, and the UI footer shows it. The file is gitignored.
write_version_file() {
  local label="$1"
  cat > "$REPO_ROOT/.ebextensions/99-app-version.config" <<EOF
# GENERATED at deploy time by scripts/common.sh (write_version_file). Do not commit.
option_settings:
  aws:elasticbeanstalk:application:environment:
    APP_VERSION: "$label"
EOF
}

# Short git commit id, used in version labels.
short_sha() { git -C "$REPO_ROOT" rev-parse --short=7 HEAD 2>/dev/null || echo "nogit"; }
