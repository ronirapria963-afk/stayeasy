# Demo: CloudWatch alarm → SNS email (Phase 4e)

- Alarm: `stayeasy-target-5xx` (ALB `HTTPCode_Target_5XX_Count` Sum ≥ 5 in 1 minute), actions → SNS topic `stayeasy-alerts`
- SNS topic confirmed email subscriptions: **1** (address kept only in the gitignored `.alert-email`)
- Method: `aws cloudwatch set-alarm-state --state-value ALARM` forces the alarm without breaking the app, which tests the
  whole notification path (alarm → SNS → email). The alarm was then reset with `--state-value OK`.

## Alarm history (UTC, 2026-12-03)

| Time | Type | Summary |
|---|---|---|
| 05:28:27 | StateUpdate | Alarm updated from OK to ALARM |
| 05:28:27 | Action | Successfully executed action arn:aws:sns:us-east-1:XXXXXXXXXXXX:stayeasy-alerts |
| 05:29:44 | StateUpdate | Alarm updated from ALARM to OK |
| 05:29:44 | Action | Successfully executed action arn:aws:sns:us-east-1:XXXXXXXXXXXX:stayeasy-alerts |

- State after the demo: **OK**
- "Successfully executed action … stayeasy-alerts" means CloudWatch published to SNS, and SNS delivers it to the
  confirmed email subscription. The ALARM email (subject "ALARM: stayeasy-target-5xx in US East (N. Virginia)") and the
  following OK email are screenshot **E13** (redact the address).
