#!/usr/bin/env bash
# Create (or re-check) all StayEasy AWS resources. Safe to run again: every step
# checks what already exists and only creates what is missing.
#
# Usage: bash scripts/setup-aws.sh
#
# Steps:
#   1. verify credentials
#   2. DynamoDB tables (on-demand billing: pay per request, nothing when idle)
#   3. Elastic Beanstalk application
#   4. Elastic Beanstalk environment stayeasy-prod (only if it does not exist)
#   5. wait for Green
#   6. monitoring (SNS, alarms, dashboard)
#   7. seed 5 sample rooms (only if the rooms table is empty)
#
# Lab constraints honoured: us-east-1, LabRole / LabInstanceProfile / vockey,
# one environment, t3.small, max 2 instances.
#
# Note: `eb init` is not needed. Its result (application name, region us-east-1,
# platform, key pair, no CodeCommit) is committed in .elasticbeanstalk/config.yml,
# and the application itself is created idempotently with the AWS CLI below.

set -euo pipefail
source "$(dirname "$0")/common.sh"
cd "$REPO_ROOT"

log "1/7 Checking AWS credentials"
require_aws

# ---- 2. DynamoDB tables ----------------------------------------------------------
create_table() {
  local name="$1" key="$2"
  if aws dynamodb describe-table --table-name "$name" >/dev/null 2>&1; then
    log "Table $name already exists"
  else
    log "Creating table $name (partition key $key, on-demand)"
    aws dynamodb create-table --table-name "$name" \
      --attribute-definitions "AttributeName=$key,AttributeType=S" \
      --key-schema "AttributeName=$key,KeyType=HASH" \
      --billing-mode PAY_PER_REQUEST \
      --tags Key=project,Value=stayeasy >/dev/null
    aws dynamodb wait table-exists --table-name "$name"
    log "Table $name is ACTIVE"
  fi
}
log "2/7 DynamoDB tables"
create_table "$ROOMS_TABLE" room_id
create_table "$BOOKINGS_TABLE" booking_id

# ---- 3. Beanstalk application -------------------------------------------------------
log "3/7 Elastic Beanstalk application"
if [[ "$(aws elasticbeanstalk describe-applications --application-names "$APP_NAME" --query 'length(Applications)' --output text)" == "0" ]]; then
  aws elasticbeanstalk create-application --application-name "$APP_NAME" \
    --description "StayEasy hotel reservations (SWE7303 DevOps project)" >/dev/null
  log "Created application $APP_NAME"
else
  log "Application $APP_NAME already exists"
fi

# ---- 4. Beanstalk environment ------------------------------------------------------
log "4/7 Elastic Beanstalk environment"
if env_exists; then
  log "Environment $ENV_NAME already exists; not recreating it"
else
  # Newest "Docker running on 64bit Amazon Linux 2023" solution stack.
  STACK=$(aws elasticbeanstalk list-available-solution-stacks \
    --query "SolutionStacks[?contains(@, 'Amazon Linux 2023') && ends_with(@, 'running Docker')] | [0]" \
    --output text)
  [[ -n "$STACK" && "$STACK" != "None" ]] || die "Could not find a Docker on Amazon Linux 2023 platform"
  log "Platform: $STACK"

  LABEL="setup-$(short_sha)-$(date -u +%Y%m%d%H%M%S)"
  write_version_file "$LABEL"

  # Options are also in .ebextensions; the role/profile/size/type must be given on
  # the command line too because they are fixed when the environment is created.
  log "Creating $ENV_NAME (takes about 5-10 minutes)"
  eb create "$ENV_NAME" \
    --region "$REGION" \
    --platform "$STACK" \
    --elb-type application \
    --service-role LabRole \
    --instance_profile LabInstanceProfile \
    --instance_type t3.small \
    --keyname vockey \
    --min-instances 1 --max-instances 2 \
    --timeout 30
  # (eb create has no --label option; EB names this first version itself.
  #  $LABEL is still shown in the UI footer through APP_VERSION.)
fi

# ---- 5. Wait for Green -----------------------------------------------------------
log "5/7 Waiting for the environment to be Ready and Green"
wait_for_green 1800 || die "Environment did not become Green. Check: eb events / eb health"
URL=$(env_url)
log "Environment URL: $URL"

# ---- 6. Monitoring ---------------------------------------------------------------
log "6/7 Monitoring"
bash "$REPO_ROOT/scripts/setup-monitoring.sh"

# ---- 7. Seed data ----------------------------------------------------------------
log "7/7 Seed data"
bash "$REPO_ROOT/scripts/seed-data.sh" "$URL"

log "Setup complete. Open $URL"
