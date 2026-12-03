# StayEasy test report

All numbers below come from real runs: local pytest, GitHub Actions run logs, and the evidence logs in
[`docs/evidence/`](evidence/). Times are UTC. The AWS account ID is redacted everywhere.

## 1. Unit tests

| Service | Tests | Passed | Failed | Line coverage | Gate |
|---|---|---|---|---|---|
| rooms-service | 41 | 41 | 0 | **100%** (168/168 statements) | ≥ 80% ✅ |
| bookings-service | 48 | 48 | 0 | **100%** (202/202 statements) | ≥ 80% ✅ |
| **Total** | **89** | **89** | **0** | | |

(The first CI runs had 39 + 45 = 84 tests. Five tests were added after a code review: natural room-number sorting,
URL-encoding of `room_id` in the rooms-service call, and conditional booking updates.)

Tools: pytest 9.2.0, pytest-cov 7.1.0, moto 5.2.6 (`mock_aws`, no real AWS calls). The same results came from
the local venv (Python 3.12.10, Windows) and from every CI run (Ubuntu). Each CI run uploads JUnit and
coverage XML as artifacts (`test-reports-rooms-service`, `test-reports-bookings-service`).

What the tests cover: full CRUD for both APIs, every validation rule (400), not-found (404), double-booking
(409), rooms-service down or erroring (503), DynamoDB errors (503 without leaking details), scan pagination,
the deep health check (DynamoDB down, rooms-service down/unhealthy, `BREAK_HEALTH`), the JSON log format,
path-traversal input (`room_id = "../health"`), and an update racing with a cancellation.

## 2. Frontend config test

`nginx -t` inside the real `frontend` image, with the template rendered by the image entrypoint: **passes** in
every run.

## 3. Integration tests (Docker Compose + moto server)

8 tests in `tests/integration/test_stack.py`, run through nginx on the CI runner against `docker-compose.test.yml`
(frontend, rooms-service, bookings-service, `motoserver/moto:5.2.6`):

| Test | Checks |
|---|---|
| `test_ui_is_served` | nginx serves the UI |
| `test_version_endpoint_reports_app_version` | `APP_VERSION` reaches the UI through the nginx template |
| `test_health_covers_whole_chain` | `/health` → bookings `/health/deep` → DynamoDB (moto) + rooms-service |
| `test_room_crud` | create, list, update, delete, then 404 |
| `test_room_validation_through_nginx` | 400 with a JSON error passes through the proxy |
| `test_booking_crud_uses_rooms_service` | create/read/update/delete booking; real HTTP call to rooms-service; overlap → 409 |
| `test_booking_for_missing_room_is_rejected` | booking for a non-existent room → 400 |
| `test_unknown_api_path_returns_json_404` | 404s are JSON |

Result: **8/8 passed** in every run. The stack is always torn down (`down -v`, `if: always()`).

## 4. Smoke test (live, after each deploy)

`scripts/smoke-test.sh`: `/health` 200 (retried for up to 2 minutes), `GET /api/rooms/` 200, then `POST` a
room (201) and `DELETE` it (204). Passed after every successful deploy (runs 46975457011 and 47036272920).

## 5. Pipeline runs and durations

| Run | Trigger | Result | Link |
|---|---|---|---|
| 46965139194 | PR #1 (pipeline added) | ✅ stages 1–3 green, deploy skipped (PRs never deploy) | https://github.com/ronirapria963-afk/stayeasy/actions/runs/46965139194 |
| 46975457011 | push to `main` | ✅ first full run incl. deploy `gh-2-590c2fd` | https://github.com/ronirapria963-afk/stayeasy/actions/runs/46975457011 |
| 46983794271 | push to `main` | ✅ deploy `gh-3-c3899dd` | https://github.com/ronirapria963-afk/stayeasy/actions/runs/46983794271 |
| 46983840855 | PR #2 (failing test) | ❌ unit tests failed → build, integration, deploy **skipped** | https://github.com/ronirapria963-afk/stayeasy/actions/runs/46983840855 |
| 47036272920 | push to `main` | ✅ deploy `gh-5-b2fc198` (zero-downtime measurement) | https://github.com/ronirapria963-afk/stayeasy/actions/runs/47036272920 |
| 47048080080 | push to `main` (final docs) | ✅ all stages green, deploy `gh-8-fd5eb6a` (latest code restored after the rollback demos), 10 min 46 s | https://github.com/ronirapria963-afk/stayeasy/actions/runs/47048080080 |
| 47046648339 | Rollback workflow (manual) | ✅ `gh-5-b2fc198` → `gh-3-c3899dd`, Green, smoke test PASS | https://github.com/ronirapria963-afk/stayeasy/actions/runs/47046648339 |
| 47043960703 | manual, `simulate_smoke_failure=true` | ❌ on purpose: `gh-7-1c74b5a` deployed, smoke test forced to fail, **auto-rolled back** to `gh-5-b2fc198` | https://github.com/ronirapria963-afk/stayeasy/actions/runs/47043960703 |

Job durations, run 47036272920 (typical):

| Job | Duration |
|---|---|
| Unit tests (rooms-service / bookings-service), in parallel | 22 s / 23 s |
| Frontend nginx config test (parallel with unit tests) | 11 s |
| Docker build ×3, in parallel | 12–20 s |
| Integration tests (Docker Compose) | 51 s |
| Deploy (eb deploy Immutable + smoke test) | 9 min 54 s |
| **Whole run (push → deploy finished)** | **≈ 11 min 40 s** |

Run 46975457011: tests and builds took 2 min 0 s, deploy 9 min 0 s, whole run ≈ 11 min.

The project plan targets < 10 minutes. The test and build stages take about 2 minutes. The Immutable deploy alone takes
8–10 minutes (a new instance launches, the images build on it, it passes health checks, and the old instance
drains). That is the price of zero-downtime, self-rejecting deploys.

## 6. Zero downtime during a deploy (requirement 4)

Evidence: [`evidence/zero-downtime-deploy.log`](evidence/zero-downtime-deploy.log), measured during run 47036272920.

| Metric | Value |
|---|---|
| Requests (GET `/api/rooms/` full chain + `/version.json`) | **464** |
| Failed requests | **0** |
| Answered by old version `gh-3-c3899dd` | 204 |
| Answered by new version `gh-5-b2fc198` | 260 |
| Overlap (ALB served both versions) | 04:38:45 – 04:43:05 |
| Largest gap between requests while measuring | < 5 s (no interruptions 04:34:32 – 04:48:22) |

The script waits 0.5 s between ticks, and each tick makes two HTTP calls of about 0.45 s, so the real
cadence was one tick every ~1.7 s. The summary line says "finished 04:57:13" because the measuring process
was paused after its last request at 04:48:22, two minutes after the deploy had completed (04:46:19).
Every request during the deploy succeeded.

An earlier attempt was discarded: the laptop went to sleep during it, so it was not a valid measurement.

## 7. Failed deploy rejected (requirement 6a)

Evidence: [`evidence/failed-deploy-summary-20261203T045814Z.md`](evidence/failed-deploy-summary-20261203T045814Z.md),
[`evidence/failed-deploy-events-20261203T045814Z.log`](evidence/failed-deploy-events-20261203T045814Z.log),
[`evidence/failed-deploy-alb-metrics.md`](evidence/failed-deploy-alb-metrics.md),
[`evidence/zero-downtime-during-failed-deploy-20261203T045814Z.log`](evidence/zero-downtime-during-failed-deploy-20261203T045814Z.log).

`scripts/demo-failed-deploy.sh` built a bundle with `BREAK_HEALTH=true` (so `/health` returns 500) and deployed it straight
to EB (never through `main`).

| Check | Result |
|---|---|
| New instance launched by the Immutable policy | yes, in a temporary Auto Scaling group (04:58:49) |
| New instance health | failed the ALB health check from 05:02:35 |
| Release rejected by EB | **yes**, 05:32:22 "did not pass health check … Failed to deploy application" (after the 1800 s deploy timeout) |
| Temporary instance terminated | yes (05:32:29) |
| Version before / after | `gh-5-b2fc198` / `gh-5-b2fc198` |
| `eb deploy` exit code | 4 (failure, as intended) |
| Smoke test afterwards | PASS |
| Requests answered during the attempt | 513, all by the old version `gh-5-b2fc198` |
| Server-side errors (ALB metrics) | **0** ELB 5xx, 0 target 5xx, 0 connection errors |
| Client-side `000` (no response) | 6, in a 4-second window at 05:01:11; laptop network, not the app (see the ALB metrics) |

Lesson: EB needs the full deploy timeout (30 min here) before it rejects an unhealthy Immutable deploy. A shorter
`aws:elasticbeanstalk:command Timeout` (for example 900 s) would detect a bad release faster, at the cost of less time for a
slow but healthy build.

## 8. Automatic rollback in the pipeline (requirement 6b)

Evidence: [`evidence/auto-rollback-run.md`](evidence/auto-rollback-run.md). Run 47043960703 (CI/CD #7) was started with
`gh workflow run ci-cd.yml -f simulate_smoke_failure=true`.

| Check | Result |
|---|---|
| Stages 1–3 (unit, nginx, build, integration) | all passed (05:37:46 – 05:39:24) |
| New release `gh-7-1c74b5a` deployed (Immutable) | success, 05:39:47 – 05:49:09 |
| Smoke test | **forced FAIL** |
| Automatic redeploy of the previous version `gh-5-b2fc198` | success, 05:49:09 – 05:58:38 (≈ 9.5 min), real smoke test PASS afterwards |
| Failed release marked | `gh-7-1c74b5a` description "ROLLED-BACK: failed smoke test in run 7", so it is never picked as "previous" |
| Run result | **failed on purpose**: "Release gh-7-1c74b5a failed its smoke test and was rolled back to gh-5-b2fc198 (rollback step: success)." |
| Live version afterwards | `gh-5-b2fc198` (AWS CLI and `/version.json`) |

## 9. Failing test blocks the deploy

Evidence: [`evidence/failing-test-blocks-deploy.md`](evidence/failing-test-blocks-deploy.md). PR #2 broke one
assertion in `test_rooms.py`. Run 46983840855 ended with `1 failed, 38 passed` in rooms-service. Docker
build, integration tests and deploy were **skipped**. The PR was closed without merging.

## 10. Alarm and email (requirement 5)

Evidence: [`evidence/alarm-sns-email.md`](evidence/alarm-sns-email.md).

| Time (UTC) | Event |
|---|---|
| 05:28:27 | `stayeasy-target-5xx` forced OK → **ALARM** (`aws cloudwatch set-alarm-state`) |
| 05:28:27 | Action "Successfully executed … stayeasy-alerts": SNS published the ALARM notification |
| 05:29:44 | Reset ALARM → **OK**; SNS published the OK notification |

The SNS topic has 1 confirmed email subscription, so both notifications were delivered by email (screenshot E13).
`stayeasy-unhealthy-hosts` uses the same SNS topic. JSON container logs stream to CloudWatch Logs
(`.../eb-docker/containers/eb-current-app/stdouterr.log`), and the `stayeasy` dashboard shows requests, 5xx,
latency and host health.

## 11. Manual rollback (requirement 6c)

Evidence: [`evidence/manual-rollback-run.md`](evidence/manual-rollback-run.md). The `rollback.yml` workflow was started with an
empty `version_label` (= "previous good version"). Run 47046648339:

| Check | Result |
|---|---|
| Version chosen | `gh-3-c3899dd`. It skipped `gh-7` (marked ROLLED-BACK) and the `broken-*` demo bundle |
| Redeploy (Immutable) | success, 06:00:06 – 06:09:44 (≈ 9 min 40 s) |
| Health afterwards | Green |
| Smoke test | PASS |
| Live version (`/version.json`) | `gh-3-c3899dd` |

The same can be done locally with `bash scripts/rollback.sh [label]`.

## 12. Live CRUD check

Evidence: [`evidence/live-crud-check.log`](evidence/live-crud-check.log). Against the live URL: room created,
edited and deleted; booking created, listed and cancelled; overlap → 409; missing room → 400. Each change was
confirmed in DynamoDB with `aws dynamodb get-item`.
