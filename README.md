# StayEasy

A cloud-native hotel room reservation system, built for the SWE7303 DevOps module. Three
microservices run on **AWS Elastic Beanstalk** with **DynamoDB** behind them. Every push to `main` goes
through a **GitHub Actions** pipeline: unit tests, Docker builds, integration tests, a zero-downtime
**Immutable** deploy, a smoke test, and an automatic rollback if the smoke test fails.

| | |
|---|---|
| Live URL (while the lab environment runs) | `http://stayeasy-prod.eba-m2a28zpv.us-east-1.elasticbeanstalk.com` |
| Pipeline | [`.github/workflows/ci-cd.yml`](.github/workflows/ci-cd.yml) · [manual rollback](.github/workflows/rollback.yml) |
| Results | [Test report](docs/TEST-REPORT.md) · [Evidence logs](docs/evidence/) · [Screenshot checklist](docs/EVIDENCE-CHECKLIST.md) · [Report facts](docs/REPORT-FACTS.md) |

---

## Contents

1. [Architecture](#architecture)
2. [Design decisions and trade-offs](#design-decisions-and-trade-offs)
3. [Tech stack](#tech-stack)
4. [Repository layout](#repository-layout)
5. [The application](#the-application)
6. [Local setup and tests](#local-setup-and-tests)
7. [Deploying to AWS](#deploying-to-aws)
8. [Every new lab session](#every-new-lab-session)
9. [CI/CD pipeline](#cicd-pipeline)
10. [Rollback](#rollback)
11. [Monitoring and logging](#monitoring-and-logging)
12. [Demo script](#demo-script)
13. [Troubleshooting](#troubleshooting)
14. [Known limitations](#known-limitations)
15. [Cost notes](#cost-notes)

---

## Architecture

```
 Developer laptop
      |  git push / pull request
      v
 GitHub repository ──► GitHub Actions (GitHub-hosted Ubuntu runners)
                        1  unit-tests        matrix: rooms-service, bookings-service (pytest + moto, ≥80% coverage)
                           frontend-check    nginx -t inside the real frontend image
                        2  build             matrix: docker build per service, tagged with the short SHA
                        3  integration-tests docker compose (3 services + moto server), tests through nginx
                        4  deploy            main/manual only: eb deploy (Immutable) ─► smoke test
                                             └─ smoke test fails ─► redeploy previous version, fail the run
                                   |
                                   v
 AWS Academy Learner Lab, us-east-1
 ┌───────────────────────────────────────────────────────────────────────────────────┐
 │ Elastic Beanstalk application "stayeasy", environment "stayeasy-prod"             │
 │   Application Load Balancer ── health check GET /health                           │
 │        │                                                                          │
 │   Auto Scaling group (t3.small, min 1 / max 2), Docker on Amazon Linux 2023       │
 │   ┌─ EC2 instance: docker compose ──────────────────────────────────────────────┐ │
 │   │  frontend (nginx :80)  ──/api/rooms/──►  rooms-service (gunicorn :5000)     │ │
 │   │        │               ──/api/bookings/► bookings-service (gunicorn :5000)  │ │
 │   │        └──/health──► bookings /health/deep ─► DynamoDB + rooms /health      │ │
 │   └──────────────────────────────────────────────────────────────────────────────┘ │
 │   App versions (zip bundles) in S3: every deploy is kept, so rollback = redeploy  │
 │                                                                                   │
 │ DynamoDB: stayeasy-rooms, stayeasy-bookings (on-demand)                           │
 │ CloudWatch: container logs (JSON), alarms (target 5xx, unhealthy hosts), dashboard│
 │ SNS topic stayeasy-alerts ──► email                                               │
 └───────────────────────────────────────────────────────────────────────────────────┘
 Guests (browser) ──► ALB ──► nginx (static UI + reverse proxy)
```

**Request path:** the browser loads the UI from nginx and calls `/api/rooms/...` and `/api/bookings/...`
on the same origin. nginx forwards those calls to the two Flask services on the internal Docker network.
The services use boto3 to read and write DynamoDB, with credentials from the EC2 instance role.
`bookings-service` also calls `rooms-service` over HTTP to check that a room exists before it stores a booking.

**Health path:** the load balancer probes `/health` on nginx. nginx forwards that to `bookings-service
/health/deep`, which returns 200 only when DynamoDB answers *and* `rooms-service /health` returns 200.
One probe therefore covers the whole chain, so a release with any broken link never receives traffic.

## Design decisions and trade-offs

| Decision | Why | Trade-off |
|---|---|---|
| **GitHub Actions** instead of Jenkins or CodePipeline | No CI server to host, patch or pay for; built into the code host; free for public repos. The Learner Lab blocks CodeBuild and CodePipeline, and a Jenkins server would use the scarce EC2 budget. | Pipeline is tied to GitHub; lab credentials must be copied into GitHub secrets each session (script provided). |
| **Elastic Beanstalk (Docker platform, Compose)** | Managed load balancer, auto scaling, health checks, versioned deploys and rollback with very little configuration. It works with the lab's fixed `LabRole`. | Less control than ECS/EKS; all three containers share one instance (they scale together). |
| **Images built on the instance** from `docker-compose.yml` | No container registry to create or secure (ECR works in the lab, but it is one more moving part). | The image tested in CI is *rebuilt* on the instance rather than promoted as the same artefact. Pinned dependency versions and identical Dockerfiles keep the builds equivalent, but they are not byte-identical. |
| **Immutable deployment policy** | New instances must pass the ALB health check before they get traffic; a bad release is thrown away automatically, and the old instances are never touched. Measured result: 0 failed requests during a deploy. | Each deploy takes ~8–10 minutes and briefly runs a second instance (so MaxSize stays at 2, within the lab's 4-instance limit). |
| **DynamoDB (on-demand)** | Serverless: nothing to patch, no instance cost, scales automatically, pay per request (≈ free at demo volume); access via the instance role, no stored keys. | Scans are used for listing and overlap checks (fine at this size; a production system would add a GSI on `room_id`). |
| **Microservice split: rooms / bookings / frontend** | Each owns its data and can change independently; the booking→room HTTP call is a real service-to-service dependency. | More moving parts than a monolith; cross-service checks need timeouts and 503 handling (implemented). |
| **Deep health check through nginx** | The ALB tests the whole request path, not just "a process is listening". | A DynamoDB outage makes every instance unhealthy at once (the ALB then fails open and still routes traffic, which is the safe outcome). |
| **Config as code** (`.ebextensions`, `docker-compose.yml`, scripts) | The whole environment can be rebuilt from the repo; every setting is reviewed in Git. | Some options (load balancer type, service role) only apply when the environment is created. |

## Tech stack

| Area | Tools |
|---|---|
| Source control | Git, GitHub (pull requests, environments, secrets) |
| CI/CD | GitHub Actions (matrix jobs, artifacts, job summaries, concurrency groups) |
| Containers | Docker, Docker Compose, `python:3.12-slim`, `nginx:alpine` |
| Services | Python 3.12, Flask 3.1, gunicorn, boto3, requests |
| Tests | pytest, pytest-cov, moto (unit: in-process mock; integration: `motoserver/moto` container) |
| AWS | Elastic Beanstalk (Docker on AL2023), EC2, ALB, Auto Scaling, S3 (versions), DynamoDB, CloudWatch Logs/Alarms/Dashboards, SNS |
| CLIs | AWS CLI v2, EB CLI, GitHub CLI |

## Repository layout

```
.github/workflows/ci-cd.yml     pipeline (test → build → integration → deploy → smoke → auto-rollback)
.github/workflows/rollback.yml  manual rollback to any version label
.ebextensions/                  all Elastic Beanstalk settings (Immutable, health check, logs, IMDS, sizes)
.elasticbeanstalk/config.yml    EB CLI project settings (no secrets)
.ebignore                       what goes into the deploy bundle
docker-compose.yml              production stack (used by Elastic Beanstalk)
docker-compose.test.yml         CI integration stack (adds moto server, dummy credentials)
frontend/                       nginx Dockerfile, templates/default.conf.template (the nginx config; a template so
                                ${APP_VERSION} is filled in at start-up), static UI in html/ (HTML/JS/CSS)
rooms-service/                  Flask API + Dockerfile + unit tests
bookings-service/               Flask API + Dockerfile + unit tests
tests/integration/              end-to-end tests through nginx
scripts/                        setup, monitoring, seed, smoke test, rollback, demos, teardown;
                                common.sh holds the shared names and helpers they all use
docs/                           test report, evidence checklist, report facts, evidence logs
```

## The application

**UI:** list, add, edit and delete rooms; create, list and cancel bookings. The footer shows the deployed
version (`APP_VERSION`) so a deploy is visible.

**rooms-service** (`/api/rooms/` through nginx)

| Method | Path | Result |
|---|---|---|
| GET | `/rooms` | all rooms, sorted by number |
| POST | `/rooms` | create: `number` (1–10 chars), `type` (single/double/suite), `price` (> 0), `status` (available/maintenance, default available) → 201 |
| GET | `/rooms/<id>` | one room or 404 |
| PUT | `/rooms/<id>` | partial update → 200, 400 on bad data, 404 if missing |
| DELETE | `/rooms/<id>` | 204 or 404 |
| GET | `/health` | 200 (liveness) |

**bookings-service** (`/api/bookings/` through nginx)

| Method | Path | Result |
|---|---|---|
| GET | `/bookings` | all bookings, newest check-in first |
| POST | `/bookings` | `room_id`, `guest_name`, `check_in`, `check_out` (ISO dates, check-out after check-in, ≤ 365 nights). Room must exist (asks rooms-service) → 400 if not; overlapping stay in the same room → 409; rooms-service down → 503 |
| GET / PUT / DELETE | `/bookings/<id>` | read, partial update (re-validated), cancel |
| GET | `/health` | 200 (liveness) |
| GET | `/health/deep` | 200 only if DynamoDB and rooms-service are OK, else 503. `BREAK_HEALTH=true` forces 500 (failed-deploy demo only) |

**Logging:** each service writes one JSON object per line to stdout:
`{"timestamp","level","service","method","path","status","duration_ms"}`. nginx uses the same shape
(`duration_s`).

## Local setup and tests

Requirements: Python 3.12, Git. Docker is **not** needed locally; all Docker work runs in GitHub Actions.

```bash
python -m venv .venv
source .venv/Scripts/activate            # Git Bash on Windows (Linux/macOS: .venv/bin/activate)
pip install -r rooms-service/requirements-dev.txt -r bookings-service/requirements-dev.txt

cd rooms-service    && pytest --cov=app --cov-report=term-missing && cd ..
cd bookings-service && pytest --cov=app --cov-report=term-missing && cd ..
```

Unit tests use moto's `mock_aws`, so they never touch AWS. With Docker available, the full stack runs with
`docker compose -f docker-compose.test.yml up -d --build --wait`, then `pytest tests/integration`
(UI at http://localhost:8080), then `docker compose -f docker-compose.test.yml down -v`.

## Deploying to AWS

One-time setup (Learner Lab, us-east-1):

```bash
echo "you@example.com" > .alert-email        # gitignored; receives alarm emails
bash scripts/setup-aws.sh                    # tables, EB app + env, wait for Green, monitoring, seed data
bash scripts/refresh-github-aws-secrets.sh   # GitHub secrets + "production" environment
```

`setup-aws.sh` is idempotent: it checks every resource and only creates what is missing. It uses the lab's
`LabRole`, `LabInstanceProfile` and `vockey`, because the lab cannot create IAM roles. Confirm the SNS email
(link in your inbox) to receive alarms.

After that, **every push to `main` deploys automatically.** To remove everything that costs money:

```bash
bash scripts/teardown-aws.sh                 # terminates the environment (asks first; keeps versions + tables)
bash scripts/teardown-aws.sh --delete-tables --delete-monitoring   # remove everything
```

## Every new lab session

Lab credentials last about 4 hours, and EC2 instances stop when a session ends (they restart with the next one).

1. AWS Academy: **Start Lab** and wait for the green dot. Then **AWS Details → AWS CLI: Show**, and paste the
   whole `[default]` block (including the `[default]` line) into `~/.aws/credentials`.
2. `aws sts get-caller-identity` checks the credentials (expect your `voclabs` role ARN).
3. `bash scripts/refresh-github-aws-secrets.sh` copies them into GitHub (values are never printed).
4. Before stopping, note what is running (see [Cost notes](#cost-notes)).

## CI/CD pipeline

`ci-cd.yml` runs on every push to `main`, every pull request to `main`, and manually (`workflow_dispatch`).

| Stage | Job | What it proves |
|---|---|---|
| 1 | `unit-tests` (matrix ×2) | Each API's logic and validation; fails under 80% coverage; JUnit + coverage XML uploaded; results table in the run summary |
| 1 | `frontend-check` | The rendered nginx config is valid (`nginx -t` in the real image) |
| 2 | `build` (matrix ×3) | Every Dockerfile builds; images tagged with the short commit SHA |
| 3 | `integration-tests` | The three containers work together through nginx (CRUD, booking for missing room → 400, overlap → 409, health chain). The stack is always torn down. |
| 4 | `deploy` | Only on `main` push or a manual run, in the `production` environment: record the current version, `eb deploy --label gh-<run>-<sha>` (Immutable), smoke test with 2 min of retries, **automatic rollback** to the recorded version if the smoke test fails, deployment table in the summary |

* **Pull requests never deploy.** A failing test stops the run before the build (demonstrated on PR #2).
* `concurrency: deploy` (no cancel) means two deploys never overlap and a running deploy is never killed halfway.
* `workflow_dispatch` with `simulate_smoke_failure=true` forces the smoke test to fail, to demonstrate the rollback.
* The AWS account ID is masked in logs (`mask-aws-account-id`), and secrets are never echoed.
* A typical full run takes **≈ 11–12 minutes**: about 2 minutes of tests and builds, then 8–10 minutes for the Immutable deploy.
  The project plan's target was under 10 minutes; the Immutable deploy alone exceeds it (see Known limitations).

## Rollback

There are three layers:

1. **Automatic, inside Elastic Beanstalk:** with the Immutable policy, new instances start in a temporary Auto
   Scaling group. If they fail health checks, EB terminates them and the original instances keep
   serving. Users never see the bad release. Demo: `scripts/demo-failed-deploy.sh`.
2. **Automatic, in the pipeline:** if the post-deploy smoke test fails, the deploy job redeploys the
   previous version label (kept in S3), waits for it to become healthy, re-runs the smoke test and marks the run failed.
3. **Manual:** Actions → **Rollback** → Run workflow (empty label = previous version), or
   `bash scripts/rollback.sh [label]`. List labels with `aws elasticbeanstalk describe-application-versions --application-name stayeasy --query 'ApplicationVersions[].VersionLabel'`.

## Monitoring and logging

| What | Where |
|---|---|
| Container logs (JSON, all three services) | CloudWatch Logs → `/aws/elasticbeanstalk/stayeasy-prod/var/log/eb-docker/containers/eb-current-app/stdouterr.log` (7-day retention, kept after termination) |
| Platform logs | Same prefix: `eb-engine.log`, `docker-events.log`, `docker-compose-events.log`, `environment-health.log` |
| Enhanced health | Elastic Beanstalk console → stayeasy-prod → Health |
| Alarm `stayeasy-target-5xx` | ALB `HTTPCode_Target_5XX_Count` Sum ≥ 5 in 1 minute → SNS email |
| Alarm `stayeasy-unhealthy-hosts` | `UnHealthyHostCount` Max ≥ 1 for 2 minutes → SNS email |
| Dashboard `stayeasy` | Requests per minute, target 5xx, response time, healthy/unhealthy hosts |

Example CloudWatch Logs Insights query on the container log group:

```
fields @timestamp, @message
| filter @message like /"status": ?5/
| sort @timestamp desc
```

`scripts/setup-monitoring.sh` finds the environment's load balancer and target group and creates or updates all
of the above. Test the alarm path with
`aws cloudwatch set-alarm-state --alarm-name stayeasy-target-5xx --state-value ALARM --state-reason "test"`.

## Demo script

| # | Requirement shown | How |
|---|---|---|
| 1 | Working app | Open the live URL; add, edit and delete a room; create and cancel a booking; check DynamoDB items in the console |
| 2 | Pipeline, multiple services, automated tests | Push a small UI change; show the run graph (matrix jobs) and the summary tables |
| 3 | Zero downtime | `bash scripts/zero-downtime-check.sh <url> 900` during that deploy → `failed requests: 0`, version switches mid-log |
| 4 | Failing test blocks deploy | Open a PR that breaks a test → unit tests red, everything after them skipped |
| 5 | Broken release rejected | `bash scripts/demo-failed-deploy.sh` → EB events show the Immutable deploy failing health checks; the old version keeps serving |
| 6 | Auto-rollback | `gh workflow run ci-cd.yml -f simulate_smoke_failure=true` → the rollback step restores the previous version |
| 7 | Monitoring | CloudWatch log group (JSON lines), dashboard, `set-alarm-state` → ALARM email |
| 8 | Manual rollback | Actions → Rollback → Run workflow |

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `ExpiredToken` / `InvalidClientTokenId` | Lab credentials expired: new lab session, paste fresh credentials, run `refresh-github-aws-secrets.sh` |
| `Unable to parse config file ~/.aws/credentials` | The `[default]` header line is missing from the pasted block |
| Deploy job fails at "Configure AWS credentials" | GitHub secrets hold old credentials: run `refresh-github-aws-secrets.sh` |
| Site returns 502 right after a lab restart | Instances were stopped with the lab; wait a few minutes for the containers to start |
| Environment Yellow: "Access denied … LabRole" | Learner Lab permission quirk after a session change; the app is fine if `/health` is 200. Scripts accept this case explicitly |
| `eb: Permission denied` on Windows | Windows Application Control blocks pip's `eb.exe`; the scripts fall back to running the EB CLI via Python |
| `docker compose` fails in CI with "unhealthy" | Run the "Show container logs" step output; usually a missing env var or a crashed gunicorn |
| App works but writes fail with 503 | Containers cannot get instance-role credentials: keep `DisableIMDSv1: false` (see below) |
| Bash scripts fail with `\r` errors | CRLF line endings; `.gitattributes` forces LF, so re-checkout the file |
| Git Bash turns `/aws/...` into a Windows path | Prefix the command with `MSYS_NO_PATHCONV=1` |

## Known limitations

* **IMDSv1 is enabled** (`DisableIMDSv1: false`). Containers on Docker's bridge network are one extra network
  hop from the instance metadata service, and the default IMDSv2 hop limit of 1 blocks them. The secure
  alternative is IMDSv2-only with a hop limit of 2, but in the lab that cannot be set through EB options.
* **Single region, small scale:** one environment with 1–2 instances. Scans are fine for demo data but would need
  indexes at scale. There are no separate staging or test environments, because the lab budget allows only one.
* **No HTTPS:** the lab has no domain or certificate. A real deployment would add an ACM certificate on the ALB.
* **Rebuilt, not promoted, images** (see Design decisions).
* **Temporary credentials:** the pipeline can deploy only while a lab session is active and the secrets are fresh.
* **No authentication** in the app (out of scope for the brief).
* **Enhanced health warning** in the lab ("Access denied … LabRole") can leave the environment Yellow although the app is healthy.
* **Configuration-only changes are not immutable:** `.ebextensions` sets `RollingUpdateType: Immutable`, but the live
  environment reports `Health`. Code deploys, which is everything the pipeline does, use the Immutable `DeploymentPolicy`.
* **Pipeline duration ≈ 11–12 min**, above the 10-minute target: Immutable deploys need a fresh instance and an image build on it.
* **Concurrent writes:** overlap checks use a scan and are not atomic, so two simultaneous bookings for the same room could both
  pass. A production system would use a conditional write on a per-room/date key. Updates are conditional, so a
  cancelled booking cannot be brought back.
* **Client-side monitor:** status `000` in the zero-downtime logs means the request never got an HTTP response
  (the test laptop's network). Server-side errors are cross-checked with the ALB's own metrics.

## Cost notes

Approximate us-east-1 on-demand prices. The lab budget is $50, and its display lags 8–12 hours.

| Resource | Running cost |
|---|---|
| 1 × t3.small EC2 (2 during an Immutable deploy, ~10 min) | ≈ $0.021/hour |
| Application Load Balancer | ≈ $0.0225/hour + small LCU charge |
| EBS 8 GB gp3 per instance | ≈ $0.001/hour |
| Public IPv4 addresses (2 on the ALB + 1 on the instance) | ≈ $0.015/hour |
| DynamoDB on-demand, CloudWatch alarms/dashboard, SNS email, S3 versions | cents per month at demo volume |
| **Total while running** | **≈ $0.06/hour ≈ $1.45/day** |

Instances stop when the lab session ends, but the ALB keeps billing. Terminate the environment with
`scripts/teardown-aws.sh` when it is no longer needed.
