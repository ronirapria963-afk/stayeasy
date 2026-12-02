# StayEasy DevOps Project: master plan for Claude Code

> **For the human:** save this file as `C:\stayeasy\CLAUDE.md`. Open CMD in `C:\stayeasy`, run `claude --chrome`,
> then type: **"Read CLAUDE.md and execute every phase in order. Only stop at the MANUAL checkpoints."**
> Claude Code reads this file automatically at the start of every session, so after a break just say
> **"Continue from where you stopped. Check PROGRESS.md."**

---

## 1. Mission and definition of done

Build, deploy and prove a cloud-native microservices application on AWS with a fully automated CI/CD
pipeline, for university module SWE7303 DevOps (deadline 11 Dec 2026). The project is marked on:

| Marking criterion | Weight | What it needs from this build |
|---|---|---|
| DevOps Architecture (knowledge, pipeline, deployment, project) | 50% | Working pipeline, clear architecture, scalability, cloud-native design, polished code and docs |
| Practical Demonstrations | 20% | Real evidence that everything works: runs, logs, screenshots, demos |
| Personal Reflection & Role | 20% | (Written by the student; not your job) |
| Report formatting & References | 10% | (Written by the student; not your job) |

**Done means ALL of these are true and proven by saved evidence:**

1. Three microservices run on AWS Elastic Beanstalk and the web UI does full CRUD against DynamoDB.
2. Every push to `main` runs the GitHub Actions pipeline: tests, Docker build, integration tests, deploy, smoke test.
3. A failing test blocks the deploy (shown on a pull request).
4. A deploy causes zero failed requests (measured).
5. A broken release is rejected or rolled back automatically, and the old version keeps serving.
6. CloudWatch logs stream from the app; an alarm fires and sends an SNS email.
7. README, commented code, test report and evidence checklist are complete.
8. `PROGRESS.md` shows every phase ticked.

## 2. The brief's 7 requirements and how this build meets them

| # | Brief requirement | Our implementation |
|---|---|---|
| 1 | Popular DevOps tools (Git, Jenkins, Docker; AWS services such as CodeCommit, CodeBuild, Elastic Beanstalk) | Git + GitHub, GitHub Actions, Docker, Docker Compose, Elastic Beanstalk, DynamoDB, CloudWatch, SNS. (CodeBuild/CodePipeline are blocked in the lab; Jenkins replaced by GitHub Actions for simplicity: the report justifies this.) |
| 2 | Pipeline handles multiple microservices | Matrix jobs test and build each service separately |
| 3 | Automated testing | Unit (pytest + moto), frontend config test, integration (Docker Compose), post-deploy smoke test |
| 4 | Minimal downtime | Elastic Beanstalk **Immutable** deployments behind an application load balancer with health checks |
| 5 | Monitoring and logging | JSON logs to CloudWatch Logs, enhanced health, 2 CloudWatch alarms, SNS email, CloudWatch dashboard |
| 6 | Rollback on failure | (a) Immutable policy discards unhealthy new instances; (b) pipeline auto-redeploys previous version when smoke test fails; (c) manual rollback workflow |
| 7 | Well documented, easy to maintain | README, comments in every file, idempotent setup/teardown scripts, all config in the repo |

## 3. Environment and HARD constraints (never break these)

### Machine
- **Windows laptop.** Use **Git Bash** for shell work (scripts are bash). PowerShell is allowed for Windows-only tasks.
- **Docker is NOT installed locally.** All Docker builds and integration tests run in GitHub Actions only.
  Do not try to install Docker Desktop.
- Python via `py -3.12` or `python`. Use a virtual env in `.venv/` (gitignored).

### AWS Academy Learner Lab
- Region **us-east-1** only.
- **Cannot create IAM users or roles.** Use the existing role `LabRole`, instance profile `LabInstanceProfile`,
  key pair `vockey`.
- EC2 sizes nano to large only. **Never more than 4 EC2 instances running at once** (20+ deletes the whole account).
- **$50 total budget, and the budget display lags 8 to 12 hours.** Create the minimum. One environment only.
  No NAT gateways, no RDS, no extra environments, no "test" environments.
- **CodeBuild and CodePipeline are not available.**
- Credentials are temporary (access key + secret + **session token**) in `%USERPROFILE%\.aws\credentials`
  (`~/.aws/credentials` in Git Bash). They expire about every 4 hours.

### Secrets and anonymity (the submission is marked anonymously)
- **Never print, log, echo, commit or paste AWS credentials anywhere**, including docs/evidence and chat output.
- **Never read credentials from the AWS lab web page with the browser.** The human pastes them (MANUAL checkpoint).
- Repo-local git config: `user.name "devops-student"`, `user.email "devops-student@users.noreply.github.com"`.
- No real names, personal emails, Windows usernames, local paths (`C:\Users\...`), IP addresses or AWS account
  IDs anywhere in the repo or evidence files. Redact account IDs as `XXXXXXXXXXXX`.
- The SNS alert email lives only in a gitignored file `.alert-email` (never committed).

## 4. MANUAL checkpoints: the ONLY times you stop and wait

| ID | When | What the human does | How you prompt them |
|---|---|---|---|
| M1 | Installing tools | Clicks **Yes** on Windows admin (UAC) pop-ups | Say which installer is waiting |
| M2 | Before any AWS call, and whenever AWS says the token expired | Lab: Start Lab, AWS Details, AWS CLI: Show, copy, paste into the credentials file, save | Run `notepad "%USERPROFILE%\.aws\credentials"` (create folder/file first), then wait for "done" |
| M3 | GitHub login | Approves `gh auth login --web` in the browser | Start the command, show the one-time code, wait |
| M4 | Start of project | Gives the alert email address | Ask once; save to `.alert-email` |
| M5 | After SNS subscription is created | Clicks **Confirm subscription** in the email | Ask, then poll until confirmed |
| M6 | Login pages or CAPTCHAs in Chrome | Logs in manually | Pause and ask |
| M7 | Anything that deletes AWS resources | Approves the teardown | Ask first, list what will be deleted |

Everything else: do it yourself without asking. Fix your own errors. Keep going.

## 5. Architecture

```
 Developer (Windows laptop, Claude Code)
        |  git push
        v
 GitHub repo  --->  GitHub Actions (GitHub-hosted Ubuntu runners)
                     1 unit tests (matrix per service) + frontend config test
                     2 docker build (matrix per service)
                     3 integration tests (docker compose + moto server)
                     4 deploy: eb deploy (Immutable)  -->  AWS Learner Lab (us-east-1)
                     5 smoke test on live URL
                     6 auto-rollback if smoke test fails

 AWS Learner Lab
   Elastic Beanstalk env "stayeasy-prod" (Docker on Amazon Linux 2023, t3.small, ALB, min 1 / max 2)
     instance runs docker compose:  frontend (nginx :80) -> rooms-service, bookings-service
     app versions stored in S3 (used for rollback)
   DynamoDB: stayeasy-rooms, stayeasy-bookings (on-demand)
   CloudWatch: log groups, alarms (target 5xx, unhealthy hosts), dashboard "stayeasy"
   SNS: topic "stayeasy-alerts" -> email
 Guests (browser) -> ALB -> frontend
```

**Why these choices (keep the reasoning in README "Design decisions"):**
- GitHub Actions: no CI server to host or patch, built into the code host, free for public repos; the lab blocks CodeBuild/CodePipeline.
- Elastic Beanstalk builds the images on the instance from `docker-compose.yml`: no container registry to manage. Trade-off: the image tested in CI is rebuilt on the instance rather than promoted as the same artefact (document this honestly).
- Immutable deployments: new instances must pass health checks before taking traffic; a failed deploy is discarded automatically. Costs a temporary extra instance during deploys.
- DynamoDB: serverless, no instance to pay for or patch, works with the instance role (no stored keys).

## 6. Repository layout

```
stayeasy/
  CLAUDE.md                     this file
  PROGRESS.md                   phase checklist you keep updated
  README.md
  .gitignore  .gitattributes  .alert-email (gitignored)
  docker-compose.yml            used by Elastic Beanstalk (build: per service)
  docker-compose.test.yml       used by CI integration tests (adds motoserver)
  .ebextensions/                all Beanstalk settings
  .elasticbeanstalk/config.yml  committed, no secrets
  .github/workflows/ci-cd.yml
  .github/workflows/rollback.yml
  frontend/        Dockerfile, nginx.conf, html/ (index.html, app.js, style.css)
  rooms-service/   Dockerfile, app.py, requirements.txt, tests/
  bookings-service/Dockerfile, app.py, requirements.txt, tests/
  tests/integration/            pytest tests that hit the full stack through nginx
  scripts/                      setup-aws.sh, setup-monitoring.sh, teardown-aws.sh, rollback.sh,
                                refresh-github-aws-secrets.sh, zero-downtime-check.sh,
                                zero-downtime-check.ps1, demo-failed-deploy.sh, seed-data.sh
  docs/
    TEST-REPORT.md  EVIDENCE-CHECKLIST.md  REPORT-FACTS.md
    evidence/                   text logs of every demo (no secrets)
```

`.gitattributes` must force LF line endings for `*.sh *.py *.yml *.yaml *.conf *.config Dockerfile`.

## 7. Application spec: "StayEasy" hotel room reservation

### frontend
- nginx serving a simple, clean HTML + vanilla JS UI: list/add/edit/delete rooms; create/list/cancel bookings.
- Reverse proxy: `/api/rooms/` to `rooms-service:5000`, `/api/bookings/` to `bookings-service:5000`.
- `/health` proxies to `bookings-service:5000/health/deep` (so the load balancer health check covers the whole chain).
- Publishes host port 80.

### rooms-service (Python 3.12, Flask + gunicorn)
- `GET /rooms`, `POST /rooms`, `GET /rooms/<id>`, `PUT /rooms/<id>`, `DELETE /rooms/<id>`, `GET /health`.
- Room: `room_id` (uuid), `number`, `type` (single/double/suite), `price` (Decimal), `status` (available/maintenance).
- Validation with clear 400 errors; 404 when missing.

### bookings-service (Python 3.12, Flask + gunicorn)
- `GET /bookings`, `POST /bookings`, `GET /bookings/<id>`, `PUT /bookings/<id>`, `DELETE /bookings/<id>`, `GET /health`.
- `GET /health/deep`: 200 only if DynamoDB is reachable AND `rooms-service /health` returns 200; else 503.
- Booking: `booking_id`, `room_id`, `guest_name`, `check_in`, `check_out` (ISO dates; check_out > check_in).
- On create: call rooms-service to confirm the room exists (400 if not).
- Env var `BREAK_HEALTH=true` makes `/health/deep` return 500 (used ONLY by the failed-deploy demo).

### Shared rules
- boto3 default credential chain (instance profile on AWS, moto in tests). Region and table names from env vars:
  `AWS_REGION`, `ROOMS_TABLE`, `BOOKINGS_TABLE`, `ROOMS_SERVICE_URL`.
- Logs: one JSON object per line to stdout (timestamp, level, service, method, path, status, duration_ms).
- **Every file has comments explaining WHAT and WHY.** Commented code is assessed. Module docstrings, function
  docstrings, comments on non-obvious lines, comments in every YAML/config/Dockerfile/script.
- App version shown in the UI footer (from env var `APP_VERSION`, set at deploy time) so a deploy is visible in a demo.

## 8. Tests

| Layer | Tool | Where it runs | Pass bar |
|---|---|---|---|
| Unit | pytest + moto (`mock_aws`) + pytest-cov | Locally (venv) and in CI | All pass, coverage >= 80% per service, JUnit XML + coverage XML |
| Frontend config | `nginx -t` in the nginx image | CI only | Exit 0 |
| Integration | `docker compose -f docker-compose.test.yml` + `motoserver/moto`; pytest in `tests/integration` through nginx | CI only | Full CRUD + booking-for-missing-room rejected; stack always torn down |
| Smoke | curl/pytest against the live URL | CI deploy job | `/health` 200, `GET /api/rooms/` 200, create + delete a room |

## 9. Docker
- One Dockerfile per service: `python:3.12-slim` (APIs, non-root user, gunicorn 2 workers) and `nginx:alpine` (frontend).
- `docker-compose.yml` (AWS): `build:` from each folder; frontend publishes `80:80`; APIs internal only;
  `restart: unless-stopped`; env vars passed through.
- **Before the first deploy, check the AWS docs for the exact Docker Compose behaviour on the
  "Docker running on 64bit Amazon Linux 2023" platform** (port mapping, env vars, logs) and follow them.

## 10. Elastic Beanstalk configuration (all in `.ebextensions/*.config`)
- Application `stayeasy`, environment `stayeasy-prod`, latest "Docker running on 64bit Amazon Linux 2023".
- `aws:elasticbeanstalk:environment`: `LoadBalancerType: application`, `ServiceRole: LabRole`.
- `aws:autoscaling:launchconfiguration`: `IamInstanceProfile: LabInstanceProfile`, `EC2KeyName: vockey`,
  `InstanceType: t3.small`, **`DisableIMDSv1: false`** (containers need instance-role credentials; verify it works).
- `aws:autoscaling:asg`: `MinSize: 1`, `MaxSize: 2`.
- `aws:elasticbeanstalk:command`: `DeploymentPolicy: Immutable`, `Timeout: 1800`.
- `aws:elasticbeanstalk:healthreporting:system`: `SystemType: enhanced`.
- `aws:elasticbeanstalk:environment:process:default`: `HealthCheckPath: /health`.
- `aws:elasticbeanstalk:cloudwatch:logs`: `StreamLogs: true`, `RetentionInDays: 7`, `DeleteOnTerminate: false`.
- `aws:elasticbeanstalk:application:environment`: `AWS_REGION`, table names, `ROOMS_SERVICE_URL`.
- If `eb create` needs options on the command line (service role, instance profile), pass them there too.

## 11. Monitoring (`scripts/setup-monitoring.sh`, idempotent)
- SNS topic `stayeasy-alerts`, email subscription from `.alert-email` (MANUAL M5 to confirm).
- Alarm `stayeasy-target-5xx`: ALB `HTTPCode_Target_5XX_Count` Sum >= 5 over 1 minute, notify SNS.
- Alarm `stayeasy-unhealthy-hosts`: target group `UnHealthyHostCount` Maximum >= 1 for 2 minutes, notify SNS.
- Dashboard `stayeasy`: request count, target 5xx, target response time, healthy host count.
- Look up the environment's ALB and target group automatically.

## 12. CI/CD: `.github/workflows/ci-cd.yml`
- Triggers: `push` to `main`, `pull_request` to `main`, `workflow_dispatch` with boolean input
  `simulate_smoke_failure` (default false).
- `concurrency: { group: deploy, cancel-in-progress: false }`.
- Comment every job and step.

| Job | Needs | Does |
|---|---|---|
| `unit-tests` | none | Matrix `[rooms-service, bookings-service]`; pytest + coverage; upload JUnit/coverage artifacts; results table to `$GITHUB_STEP_SUMMARY` |
| `frontend-check` | none | `nginx -t` in a container |
| `build` | unit-tests, frontend-check | Matrix docker build per service, tag = short SHA |
| `integration-tests` | build | `docker compose -f docker-compose.test.yml up -d --build`, run tests, always `down -v` |
| `deploy` | integration-tests; only `main` push or `workflow_dispatch`; GitHub environment `production` | `aws-actions/configure-aws-credentials` (secrets incl. session token, us-east-1); `pip install awsebcli`; record current version label as PREV; `eb deploy stayeasy-prod --label gh-${run_number}-${short_sha} --timeout 30`; smoke test with retries for 2 minutes (forced fail if `simulate_smoke_failure`); **if smoke fails: `eb deploy stayeasy-prod --version $PREV`, wait for Green, then fail the job with a clear message**; write deploy + rollback outcome to the job summary |

Target total run time under 10 minutes.

`.github/workflows/rollback.yml`: `workflow_dispatch`, input `version_label` (empty = previous version);
deploys it, waits for Green, runs the smoke test, writes a summary.

## 13. Scripts (bash for Git Bash unless .ps1; all idempotent and commented)
- `refresh-github-aws-secrets.sh`: parse `[default]` in `~/.aws/credentials`; `gh secret set` AWS_ACCESS_KEY_ID,
  AWS_SECRET_ACCESS_KEY, AWS_SESSION_TOKEN. Never echo values. Run every lab session.
- `setup-aws.sh`: check `aws sts get-caller-identity`; create both tables; `eb init` (platform, us-east-1, no
  CodeCommit); `eb create` with all options if the env does not exist; wait for Green; run
  `setup-monitoring.sh`; run `seed-data.sh` (5 sample rooms).
- `teardown-aws.sh`: terminate the environment (keep application versions); `--delete-tables` flag. Ask first (M7).
- `rollback.sh [label]`: deploy the given or previous version, wait for Green, smoke test.
- `zero-downtime-check.sh URL [seconds]` and `zero-downtime-check.ps1 -Url -Seconds`: request every 0.5 s,
  log time + status, print totals and failures; save to `docs/evidence/`.
- `demo-failed-deploy.sh`: build a bundle with `BREAK_HEALTH=true`, `eb deploy` it straight to the environment
  (not via main), capture `eb events`, show the Immutable deploy was rejected and the old version still serves.
  Never commit the broken state to `main`.

## 14. Execution phases (update PROGRESS.md after each step)

### Phase 0: Setup (M1, M3, M4)
1. Create `PROGRESS.md` with every phase as checkboxes.
2. Check and install missing tools with `winget` (`Git.Git`, `Python.Python.3.12`, `Amazon.AWSCLI`, `GitHub.cli`)
   and `pip` (`awsebcli`). Fix PATH so `git`, `python`, `aws`, `eb`, `gh` work in Git Bash. Print versions.
3. `gh auth status`; if not logged in, `gh auth login --web` (M3).
4. Ask for the alert email (M4), save to `.alert-email`.
5. `gh repo create stayeasy --public` (skip if it exists), clone or init in `C:\stayeasy`, set the anonymous git identity.

**Accept:** all tools print versions; repo exists on GitHub; anonymous identity set.

### Phase 1: App and unit tests (no AWS)
Build all three services, Dockerfiles, compose files, UI, unit tests, `.gitignore`, `.gitattributes`.
Run unit tests locally in `.venv`. Commit and push.

**Accept:** unit tests pass locally with >= 80% coverage per service; code pushed.

### Phase 2: AWS deploy (M2, M5)
1. `aws sts get-caller-identity`; if it fails, run M2.
2. Run `setup-aws.sh`. Confirm with M5 when the SNS email arrives.
3. Open the live URL in Chrome; create, edit and delete a room and a booking; confirm items appear in DynamoDB
   (`aws dynamodb scan`). If the app cannot reach DynamoDB, fix IMDS/credentials before moving on.

**Accept:** environment Green; UI CRUD works on the live URL; data visible in DynamoDB.

### Phase 3: Pipeline
1. Run `refresh-github-aws-secrets.sh`; create the GitHub environment `production`.
2. Push the workflows; `gh run watch`; fix and push until a full run is green with a real deploy.
3. Confirm the new `APP_VERSION` shows in the live UI footer.

**Accept:** one fully green run on `main` including deploy and smoke test.

### Phase 4: Prove every requirement (save all output to `docs/evidence/`)
- (a) Zero downtime: start `zero-downtime-check.sh` (10 minutes), push a visible UI text change to `main`, wait for
  deploy; expect **0 failed requests**. Save the log.
- (b) Failed deploy rejected: run `demo-failed-deploy.sh`; save `eb events` and a zero-downtime log during it.
- (c) Auto-rollback: `gh workflow run ci-cd.yml -f simulate_smoke_failure=true`; confirm rollback restored the
  previous version; save the run URL and summary.
- (d) Failing test blocks deploy: branch `demo/failing-test`, break one assertion, open a pull request, confirm
  CI fails before deploy, save the run URL, then close the PR and delete the branch.
- (e) Alarm + email: `aws cloudwatch set-alarm-state --state-value ALARM` on `stayeasy-target-5xx`; confirm the
  email arrived (ask the human); reset to OK.
- (f) Manual rollback: run `rollback.yml` with the previous label; then redeploy the latest version.

**Accept:** six evidence files/run links exist and every result matches the expectation.

### Phase 5: Documentation
- `README.md`: overview, architecture diagram (ASCII), design decisions and trade-offs, tech stack, local
  setup, deploy, every-session credential refresh, CI/CD stages, rollback, monitoring, demo script, troubleshooting,
  known limitations, cost notes.
- `docs/TEST-REPORT.md`: from REAL results: test counts per service, coverage %, CI run durations per job,
  zero-downtime numbers, failed-deploy outcome, rollback outcomes, run links.
- `docs/EVIDENCE-CHECKLIST.md`: every screenshot the student must take (see section 15) with exact URL/page and
  what must be visible.
- `docs/REPORT-FACTS.md`: plain facts for the student's report: versions of every tool, resource names, settings,
  timings, problems hit and how they were fixed (this feeds the reflection). No invented numbers.

**Accept:** all four documents exist with real data; README renders correctly on GitHub.

### Phase 6: Budget check and handover (M7)
List every running AWS resource (Beanstalk env, EC2, ALB, tables, alarms, SNS) with rough hourly cost.
Ask whether to keep the environment running for screenshots or terminate it. Do not terminate without approval.

## 15. Evidence the student must screenshot (put in EVIDENCE-CHECKLIST.md)

E1 repo structure + commits; E2 green Actions run graph showing matrix jobs; E3 run summary with test table and
coverage; E4 failing PR blocked before deploy; E5 secrets page (names only) + production environment;
E6 Beanstalk healthy + version history + Immutable setting; E7 live UI doing CRUD; E8 DynamoDB items;
E9 zero-downtime log (0 failures); E10 failed deploy rejected (events) while app still serves; E11 auto-rollback
run; E12 CloudWatch log streams + dashboard; E13 alarm in ALARM + SNS email; E14 setup/teardown scripts.
Remind the student to redact account IDs, usernames and email addresses.

## 16. Using the browser (Claude in Chrome, when started with `--chrome`)
Allowed: open the live app to test CRUD; open GitHub pages (Actions runs, PRs, settings) to verify; open the AWS
console pages for Elastic Beanstalk, DynamoDB, CloudWatch and SNS to verify state.
Not allowed: reading, copying or typing AWS credentials (AWS Details panel); entering passwords; solving CAPTCHAs;
changing account or billing settings. On any login page, pause and ask (M6).

## 17. Every new work session (write this into README too)
1. Human: Start Lab (wait for green), then M2 (paste fresh credentials).
2. You: `aws sts get-caller-identity`, then `bash scripts/refresh-github-aws-secrets.sh`.
3. You: read `PROGRESS.md` and continue from the first unticked item.
4. Before ending: report anything running that costs money.

## 18. Known gotchas
- **ExpiredToken / InvalidClientTokenId** means the lab credentials expired: run M2, then refresh secrets.
- **App can't reach DynamoDB on AWS**: containers can't get IMDS credentials; keep `DisableIMDSv1: false`
  (or raise the IMDSv2 hop limit to 2). Verify with a CRUD call, not just `/health`.
- **CRLF line endings** break bash scripts and Dockerfiles on Linux: `.gitattributes` must force LF.
- **`eb` not found in Git Bash**: add Python's user Scripts folder to PATH, or call `python -m ebcli.core.ebcore`.
- **Immutable deploys need capacity for a temporary extra instance**: never raise MaxSize above 2.
- **Wrong region** gives access errors: always us-east-1.
- **winget not available**: fall back to downloading official installers and ask the human to run them (M1).

## 19. Final message to the human (when everything is done)
1. Live URL and GitHub repo URL.
2. Table: each of the 7 brief requirements, status, evidence file or run link.
3. Anything NOT fully met, stated plainly.
4. Manual steps still needed (screenshots, confirmations).
5. Running AWS resources and their cost risk.
