#!/usr/bin/env bash
# Remove StayEasy AWS resources to stop spending the lab budget.
#
# Usage: bash scripts/teardown-aws.sh [--delete-tables] [--delete-monitoring] [--yes]
#
# Default: terminates ONLY the Beanstalk environment (EC2, ALB, ASG, security
# groups). Application versions in S3 are kept so a redeploy/rollback is still
# possible, DynamoDB tables are kept (they cost nothing when idle).
#   --delete-tables      also delete both DynamoDB tables (ALL DATA LOST)
#   --delete-monitoring  also delete the alarms, dashboard and SNS topic
#   --yes                do not ask for confirmation (for automation only)
# Always lists what will be deleted and asks first (checkpoint M7).

set -euo pipefail
source "$(dirname "$0")/common.sh"

DELETE_TABLES=false; DELETE_MONITORING=false; ASSUME_YES=false
for arg in "$@"; do
  case "$arg" in
    --delete-tables) DELETE_TABLES=true ;;
    --delete-monitoring) DELETE_MONITORING=true ;;
    --yes) ASSUME_YES=true ;;
    *) die "Unknown option: $arg" ;;
  esac
done

require_aws

echo "The following will be DELETED:"
env_exists && echo "  - Elastic Beanstalk environment $ENV_NAME (its EC2 instances, load balancer, auto scaling group)" \
           || echo "  - (environment $ENV_NAME does not exist, nothing to terminate)"
$DELETE_TABLES && echo "  - DynamoDB tables $ROOMS_TABLE and $BOOKINGS_TABLE (ALL DATA)"
$DELETE_MONITORING && echo "  - CloudWatch alarms $ALARM_5XX, $ALARM_UNHEALTHY, dashboard $DASHBOARD_NAME, SNS topic $SNS_TOPIC_NAME"
echo "Kept: application $APP_NAME and its versions in S3, CloudWatch log groups (7-day retention)."

if ! $ASSUME_YES; then
  read -r -p "Type 'delete' to continue: " answer
  [[ "$answer" == "delete" ]] || { log "Cancelled; nothing deleted"; exit 0; }
fi

if env_exists; then
  log "Terminating $ENV_NAME"
  aws elasticbeanstalk terminate-environment --environment-name "$ENV_NAME" >/dev/null
  aws elasticbeanstalk wait environment-terminated --environment-names "$ENV_NAME" \
    || log "Still terminating; check later with: aws elasticbeanstalk describe-environments"
  log "Environment terminated"
fi

if $DELETE_TABLES; then
  for table in "$ROOMS_TABLE" "$BOOKINGS_TABLE"; do
    if aws dynamodb describe-table --table-name "$table" >/dev/null 2>&1; then
      aws dynamodb delete-table --table-name "$table" >/dev/null
      log "Deleted table $table"
    fi
  done
fi

if $DELETE_MONITORING; then
  aws cloudwatch delete-alarms --alarm-names "$ALARM_5XX" "$ALARM_UNHEALTHY"
  aws cloudwatch delete-dashboards --dashboard-names "$DASHBOARD_NAME" >/dev/null 2>&1 || true
  topic=$(aws sns list-topics --query "Topics[?ends_with(TopicArn, ':$SNS_TOPIC_NAME')].TopicArn | [0]" --output text)
  [[ "$topic" != "None" && -n "$topic" ]] && aws sns delete-topic --topic-arn "$topic"
  log "Deleted alarms, dashboard and SNS topic"
fi
log "Teardown complete"
