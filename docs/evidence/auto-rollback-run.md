# Demo: automatic rollback in the pipeline (Phase 4c)

- Run: **CI/CD #7** (run id 47043960703), started with `gh workflow run ci-cd.yml -f simulate_smoke_failure=true` on `main` (commit 1c74b5a)
- Expected: deploy succeeds, the smoke test is forced to fail, the pipeline redeploys the previous version and marks the run failed.

## Jobs (UTC)

| Job | Result | Start | End |
|---|---|---|---|
| Frontend nginx config test | success | 05:37:47 | 05:38:04 |
| Unit tests (rooms-service) | success | 05:37:46 | 05:38:08 |
| Unit tests (bookings-service) | success | 05:37:46 | 05:38:05 |
| Docker build (rooms-service) | success | 05:38:12 | 05:38:35 |
| Docker build (frontend) | success | 05:38:12 | 05:38:22 |
| Docker build (bookings-service) | success | 05:38:11 | 05:38:25 |
| Integration tests (Docker Compose) | success | 05:38:38 | 05:39:24 |
| Deploy to Elastic Beanstalk | failure | 05:39:28 | 05:58:41 |

## Deploy job: key steps (UTC)

| Step | Result | Start | End |
|---|---|---|---|
| eb deploy (Immutable) | success | 05:39:47 | 05:49:09 |
| Smoke test | success | 05:49:09 | 05:49:09 |
| Roll back to previous version | success | 05:49:09 | 05:58:38 |
| Deployment summary | success | 05:58:38 | 05:58:39 |
| Fail if the release was rolled back | failure | 05:58:39 | 05:58:39 |

The "Smoke test" step itself succeeds: it only records `result=fail` (forced) so that the next steps decide what to do.

## Outcome

| Check | Result |
|---|---|
| Version before the run | `gh-5-b2fc198` |
| New release deployed (Immutable) | `gh-7-1c74b5a` |
| Smoke test | **forced FAIL** (`simulate_smoke_failure=true`) |
| Automatic rollback | **success**: `eb deploy --version gh-5-b2fc198`, wait for health, real smoke test PASS |
| Failed release marked | `gh-7-1c74b5a` description = "ROLLED-BACK: failed smoke test in run 7" (never chosen as "previous") |
| Run result | **failed on purpose** with: "Release gh-7-1c74b5a failed its smoke test and was rolled back to gh-5-b2fc198 (rollback step: success)." |
| Live version afterwards (checked with the AWS CLI and `/version.json`) | `gh-5-b2fc198` |
