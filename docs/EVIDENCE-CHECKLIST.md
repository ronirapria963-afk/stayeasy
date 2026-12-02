# Evidence checklist (screenshots for the report)

Take each screenshot below and save it with the given ID (for example `E06-beanstalk-health.png`).

> **Before every screenshot, redact:** the AWS account ID (12 digits, top-right menu in the console and inside
> ARNs), your lab username / federated user name, any email address (SNS email, GitHub), and browser
> bookmarks or tabs that show personal data. Use a solid box, not blur. The GitHub username in repository
> URLs identifies you, so crop or redact it if the submission must be anonymous.

| ID | What to capture | Where (exact page) | Must be visible |
|---|---|---|---|
| E1 | Repository structure and commit history | GitHub repo home page, then **Commits** (`/commits/main`) | Folder list (`.github/workflows`, `.ebextensions`, `frontend`, `rooms-service`, `bookings-service`, `scripts`, `tests`, `docs`); commits by `devops-student` |
| E2 | Green pipeline run graph | **Actions → CI/CD →** a green run on `main` (summary page with the job graph) | All jobs green: 2 unit-test matrix jobs, frontend check, 3 build matrix jobs, integration tests, deploy |
| E3 | Run summary with test results | Same run, scroll down to the job summaries | Unit-test table per service (tests, passed, coverage %), deployment table (previous/new version, smoke test = pass) |
| E4 | Failing test blocks deploy | The `demo/failing-test` pull request → **Checks** tab, and the run graph | Unit-test job red, build/integration/deploy **skipped**, PR shows "Some checks were not successful" |
| E5 | Secrets and environment | **Settings → Secrets and variables → Actions**, then **Settings → Environments → production** | Secret *names* only (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`); the `production` environment and its deployment history |
| E6 | Beanstalk healthy + versions + Immutable | Elastic Beanstalk console → **Environments → stayeasy-prod** (health **Green**); **Application versions** list; **Configuration → Updates, monitoring, and logging → Rolling updates and deployments** | Health Green, platform "Docker running on 64bit Amazon Linux 2023", version list with `gh-…` labels, Deployment policy **Immutable** |
| E7 | Live UI doing CRUD | The environment URL in a browser | Rooms table with seeded rooms, an added/edited room, a created booking, success message, footer `version gh-…` |
| E8 | DynamoDB items | DynamoDB console → **Tables → stayeasy-rooms → Explore table items** (and `stayeasy-bookings`) | The same rooms/bookings as in the UI |
| E9 | Zero-downtime log | `docs/evidence/zero-downtime-*.log` opened in an editor or terminal | Version switching from old to new label mid-log and the summary `failed requests: 0` |
| E10 | Failed deploy rejected | `docs/evidence/failed-deploy-summary-*.md` + Beanstalk **Events** page for the same time | Events showing the immutable deploy failing health checks and being rolled back; summary "Release rejected and old version kept: YES"; UI still working |
| E11 | Auto-rollback run | **Actions → CI/CD →** the run started with `simulate_smoke_failure=true` | Deploy job: smoke test forced fail, "Roll back to previous version" step green, final error message, summary table showing the rollback |
| E12 | CloudWatch logs + dashboard | CloudWatch → **Log groups** → `/aws/elasticbeanstalk/stayeasy-prod/...` log stream with JSON request lines; CloudWatch → **Dashboards → stayeasy** | JSON log lines (`service`, `method`, `path`, `status`, `duration_ms`); 4 dashboard widgets with data |
| E13 | Alarm + email | CloudWatch → **Alarms** → `stayeasy-target-5xx` in **In alarm**, plus the SNS email in your inbox | Alarm state history; email subject "ALARM: stayeasy-target-5xx…" (redact the address) |
| E14 | Setup/teardown scripts | `scripts/setup-aws.sh` and `scripts/teardown-aws.sh` in GitHub or an editor, plus the terminal output of a setup run | Comments explaining each step; idempotent checks ("already exists") |

## Optional extras

- **Manual rollback run** (Actions → Rollback): summary table with version before/after.
- **Beanstalk Monitoring tab** during a deploy, showing 2 instances briefly (the temporary Immutable instance).
- **SNS subscription** (SNS → Topics → stayeasy-alerts) with status *Confirmed* (redact the email).
