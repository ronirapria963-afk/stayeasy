# Report facts (plain facts for the written report)

These are facts only, taken from the build and its logs, with no invented numbers. Use them for the
architecture, evidence and reflection sections. Account IDs, names and emails are deliberately left out.

## Tool versions

| Tool | Version |
|---|---|
| Git | 2.56.1 (Windows) |
| Python | 3.12.10 (local), 3.12 (CI runners and `python:3.12-slim` images) |
| AWS CLI | 2.43.1 |
| EB CLI | 3.27.7 |
| GitHub CLI | 2.106.0 |
| Flask / gunicorn | 3.1.3 / 27.0.1 |
| boto3 / requests | 1.44.18 / 2.34.2 |
| pytest / pytest-cov / moto | 9.2.0 / 7.1.0 / 5.2.6 |
| Elastic Beanstalk platform | 64bit Amazon Linux 2023 v4.14.4 running Docker |
| Base images | `python:3.12-slim`, `nginx:alpine`, `motoserver/moto:5.2.6` (CI only) |
| GitHub Actions | `actions/checkout@v4`, `actions/setup-python@v5`, `actions/upload-artifact@v4`, `aws-actions/configure-aws-credentials@v4`, `ubuntu-latest` runners |

## AWS resources (us-east-1)

| Resource | Name / setting |
|---|---|
| EB application | `stayeasy` |
| EB environment | `stayeasy-prod`, load-balanced, created 2026-12-02 21:15 UTC |
| URL | `http://stayeasy-prod.eba-m2a28zpv.us-east-1.elasticbeanstalk.com` |
| Load balancer | Application Load Balancer, internet-facing, health check `GET /health`, every 10 s, healthy after 2, unhealthy after 3, deregistration delay 20 s |
| Instances | t3.small, Auto Scaling min 1 / max 2, `LabInstanceProfile`, key `vockey`, IMDSv1 allowed (`DisableIMDSv1: false`) |
| Service role | `LabRole` (the lab cannot create IAM roles) |
| Deployment policy | **Immutable**, command timeout 1800 s |
| Rolling update type (config changes) | `.ebextensions` asks for `Immutable`, but the live environment reports `Health`. Code deploys use the Immutable `DeploymentPolicy`; only configuration-only changes roll by health. |
| Health reporting | Enhanced |
| DynamoDB | `stayeasy-rooms` (key `room_id`), `stayeasy-bookings` (key `booking_id`), on-demand |
| CloudWatch Logs | 10 log groups under `/aws/elasticbeanstalk/stayeasy-prod/`; app JSON logs in `.../eb-docker/containers/eb-current-app/stdouterr.log`; 7-day retention; kept on termination |
| Alarms | `stayeasy-target-5xx` (Sum ≥ 5 / 1 min), `stayeasy-unhealthy-hosts` (Max ≥ 1 for 2 min) |
| Dashboard | `stayeasy` (4 widgets) |
| SNS | topic `stayeasy-alerts`, one email subscription |
| GitHub | public repo, 3 Actions secrets (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`), environment `production` |

## Timings measured

| What | Time |
|---|---|
| `eb create` (start → Green) | ≈ 4 min (21:15:40 → 21:19:32) |
| DynamoDB table creation | ≈ 25–30 s each |
| CI stages 1–3 (tests, builds, integration) | ≈ 2 min |
| Immutable deploy job (incl. smoke test) | 9 min 0 s and 9 min 54 s in two runs |
| Whole pipeline, push → deployed | ≈ 11–12 min (11 min 0 s and 11 min 44 s) |
| Automatic rollback after a failed smoke test (redeploy previous version) | ≈ 9 min 30 s (05:49:09 → 05:58:38) |
| Manual rollback workflow (whole run) | ≈ 10 min (05:59:47 → 06:09:47) |
| Rejection of a broken Immutable deploy | ≈ 34 min (only after the 1800 s command timeout) |
| Old and new versions served side by side during a deploy | ≈ 4 min 20 s (04:38:45 → 04:43:05) |

## Problems hit and how they were fixed (useful for the reflection)

1. **`eb.exe` blocked by Windows Application Control.** pip's launcher executable could not run.
   Fix: a wrapper that runs the EB CLI through Python (`python -c "...ebcli.core.ebcore.main()"`); `scripts/common.sh`
   falls back to it automatically.
2. **First `git push` hung.** The Git Credential Manager was waiting on a hidden prompt. Fix: `gh auth setup-git` so
   git uses the GitHub CLI login.
3. **`eb create --label` does not exist** (only `eb deploy` has `--label`). Fix: removed it; EB names the first version itself.
4. **Environment creation failed validation:** `DeregistrationTimeout` in `aws:elasticbeanstalk:environment:process:default`
   was rejected as an unknown setting. Fix: removed it. The ALB target group's deregistration delay was already 20 s.
   A failed `eb create` cleans up after itself (the environment went to Terminated).
5. **Seed script exited silently:** with `set -o pipefail`, `grep` finding zero rooms returned exit code 1.
   Fix: `|| true` around the count.
6. **The EB CLI rewrites `.elasticbeanstalk/config.yml`** and drops comments. Fix: restored from Git and noted in the file.
7. **Credentials pasted without the `[default]` header** (or a stale block from the clipboard) → "Unable to parse
   config file" / `ExpiredToken`. Fix: re-copy the whole block after the lab restarts; added to troubleshooting.
8. **Laptop went to sleep during a demo.** The first zero-downtime measurement was invalid (29 requests across hours),
   and the lab session expired, which stopped the EC2 instance (site returned 502). Fix: discarded that log,
   restarted the lab, and re-ran the measurement with the laptop kept awake.
9. **Environment stuck at Yellow after the lab restart** with "Access denied while accessing Elastic Load Balancing
   using role LabRole" although the app was healthy (target healthy, `/health` 200). This is a Learner Lab
   permission quirk. Fix: `wait_for_green` accepts Yellow only when that is the sole cause and `/health` is 200.
   Deploys still succeeded.
10. **Evidence-only commits trigger a full deploy.** One such run was cancelled before its deploy stage so it would
    not collide with the failed-deploy demo. Lesson: use `[skip ci]` for documentation/evidence-only commits.
11. **Code review (by a second agent) found real bugs**, fixed before the final deploy: `room_id` was not URL-encoded in
    the call to rooms-service (`../health` could reach the health endpoint), a booking update could resurrect a booking
    cancelled at the same moment, the rollback workflow put its input straight into a shell script (command injection),
    the deployment summary could report the wrong live version after a rejected deploy, "roll back to previous" could
    pick a release that had failed its smoke test, rooms sorted "10" before "9", and the zero-downtime monitor actually
    ticked every ~1.7 s instead of 0.5 s (two sequential requests per tick; now parallel, ≈ 0.65 s).
12. **Git Bash path conversion:** `/aws/elasticbeanstalk/...` log group names were rewritten into Windows paths.
    Fix: `MSYS_NO_PATHCONV=1`.

## Design facts worth quoting

* Pull requests run tests and builds only; the `deploy` job has `if: github.ref == 'refs/heads/main' && (push || workflow_dispatch)`.
* `concurrency: { group: deploy, cancel-in-progress: false }` in both workflows: deploys and rollbacks never overlap.
* Version labels: `gh-<run number>-<short sha>`; the label is also injected as `APP_VERSION` and shown in the UI footer.
* Application bundles stay in S3 after every deploy, which is what makes rollback a simple redeploy.
* The pipeline masks the AWS account ID in public logs (checked: 0 occurrences in a 2,937-line run log).
* All containers run behind nginx; only port 80 is published on the instance. The API containers run as a non-root user (uid 10001).
