#!/usr/bin/env bash
# Create monitoring for stayeasy-prod. Idempotent: re-running updates in place.
#
# Usage: bash scripts/setup-monitoring.sh
#
# Creates:
#   - SNS topic stayeasy-alerts + email subscription (address from .alert-email,
#     which is gitignored so the address never reaches the public repo)
#   - alarm stayeasy-target-5xx: ALB HTTPCode_Target_5XX_Count Sum >= 5 in 1 minute
#   - alarm stayeasy-unhealthy-hosts: UnHealthyHostCount Max >= 1 for 2 minutes
#   - dashboard "stayeasy": requests, 5xx, response time, healthy hosts
# The load balancer and target group are looked up from the environment, so
# nothing is hard-coded. (Immutable deploys reuse the same ALB/target group, so
# the alarms stay valid across deploys.)

set -euo pipefail
source "$(dirname "$0")/common.sh"
require_aws

# ---- SNS topic and email subscription --------------------------------------------
TOPIC_ARN=$(aws sns create-topic --name "$SNS_TOPIC_NAME" --query TopicArn --output text)  # returns existing ARN if present
log "SNS topic $SNS_TOPIC_NAME ready"

EMAIL_FILE="$REPO_ROOT/.alert-email"
if [[ -s "$EMAIL_FILE" ]]; then
  EMAIL=$(tr -d '[:space:]' < "$EMAIL_FILE")
  existing=$(aws sns list-subscriptions-by-topic --topic-arn "$TOPIC_ARN" \
    --query "Subscriptions[?Endpoint=='$EMAIL'].SubscriptionArn | [0]" --output text)
  if [[ "$existing" == "None" || -z "$existing" ]]; then
    aws sns subscribe --topic-arn "$TOPIC_ARN" --protocol email --notification-endpoint "$EMAIL" >/dev/null
    log "Email subscription created: CONFIRM it from your inbox (checkpoint M5)"
  elif [[ "$existing" == "PendingConfirmation" ]]; then
    log "Email subscription is still waiting for confirmation (checkpoint M5)"
  else
    log "Email subscription is confirmed"
  fi
else
  log "WARNING: .alert-email missing or empty; alarms will be created without an email subscriber"
fi

# ---- Find the environment's ALB and target group --------------------------------
ALB_ARN=$(aws elasticbeanstalk describe-environment-resources --environment-name "$ENV_NAME" \
  --query 'EnvironmentResources.LoadBalancers[0].Name' --output text)
[[ "$ALB_ARN" == arn:* ]] || die "Could not find the load balancer of $ENV_NAME"
TG_ARN=$(aws elbv2 describe-target-groups --load-balancer-arn "$ALB_ARN" \
  --query 'TargetGroups[0].TargetGroupArn' --output text)
# CloudWatch dimensions use the ARN suffixes: "app/<name>/<id>" and "targetgroup/<name>/<id>".
LB_DIM="${ALB_ARN#*:loadbalancer/}"
TG_DIM="${TG_ARN##*:}"
log "Load balancer and target group found"

# ---- Alarms -------------------------------------------------------------------------
# 5xx from the app: 5 or more server errors in one minute means users are affected.
aws cloudwatch put-metric-alarm \
  --alarm-name "$ALARM_5XX" \
  --alarm-description "StayEasy: 5 or more HTTP 5xx responses from the app in 1 minute" \
  --namespace AWS/ApplicationELB --metric-name HTTPCode_Target_5XX_Count \
  --dimensions "Name=LoadBalancer,Value=$LB_DIM" \
  --statistic Sum --period 60 --evaluation-periods 1 \
  --threshold 5 --comparison-operator GreaterThanOrEqualToThreshold \
  --treat-missing-data notBreaching \
  --alarm-actions "$TOPIC_ARN" --ok-actions "$TOPIC_ARN"
log "Alarm $ALARM_5XX ready"

# Unhealthy instance behind the ALB for 2 consecutive minutes.
aws cloudwatch put-metric-alarm \
  --alarm-name "$ALARM_UNHEALTHY" \
  --alarm-description "StayEasy: at least one unhealthy target for 2 minutes" \
  --namespace AWS/ApplicationELB --metric-name UnHealthyHostCount \
  --dimensions "Name=LoadBalancer,Value=$LB_DIM" "Name=TargetGroup,Value=$TG_DIM" \
  --statistic Maximum --period 60 --evaluation-periods 2 \
  --threshold 1 --comparison-operator GreaterThanOrEqualToThreshold \
  --treat-missing-data notBreaching \
  --alarm-actions "$TOPIC_ARN" --ok-actions "$TOPIC_ARN"
log "Alarm $ALARM_UNHEALTHY ready"

# ---- Dashboard ----------------------------------------------------------------------
widget() {  # widget <x> <y> <title> <metric-json> <stat>
  cat <<EOF
{"type":"metric","x":$1,"y":$2,"width":12,"height":6,
 "properties":{"title":"$3","region":"$REGION","view":"timeSeries","stat":"$5","period":60,
 "metrics":[$4]}}
EOF
}
LB='"LoadBalancer","'"$LB_DIM"'"'
TG='"TargetGroup","'"$TG_DIM"'"'
BODY=$(cat <<EOF
{"widgets":[
 $(widget 0 0 "Requests per minute" "[\"AWS/ApplicationELB\",\"RequestCount\",$LB]" Sum),
 $(widget 12 0 "Target 5xx errors" "[\"AWS/ApplicationELB\",\"HTTPCode_Target_5XX_Count\",$LB]" Sum),
 $(widget 0 6 "Target response time (s)" "[\"AWS/ApplicationELB\",\"TargetResponseTime\",$LB]" Average),
 $(widget 12 6 "Healthy / unhealthy hosts" "[\"AWS/ApplicationELB\",\"HealthyHostCount\",$TG,$LB],[\"AWS/ApplicationELB\",\"UnHealthyHostCount\",$TG,$LB]" Maximum)
]}
EOF
)
aws cloudwatch put-dashboard --dashboard-name "$DASHBOARD_NAME" --dashboard-body "$BODY" >/dev/null
log "Dashboard $DASHBOARD_NAME ready"
log "Monitoring setup complete"
