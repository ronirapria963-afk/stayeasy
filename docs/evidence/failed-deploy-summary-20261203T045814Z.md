# Failed deploy demo (20261203T045814Z)

| Check | Result |
|---|---|
| Broken release label | `broken-e9c8f59-20261203T045814Z` (BREAK_HEALTH=true -> /health returns 500) |
| Version before | `gh-5-b2fc198` |
| Version after | `gh-5-b2fc198` |
| `eb deploy` exit code | 4 |
| Release rejected and old version kept | **YES** |
| Smoke test after the attempt | PASS |
| Zero-downtime log | `docs/evidence/zero-downtime-during-failed-deploy-20261203T045814Z.log` |
| EB events | `docs/evidence/failed-deploy-events-20261203T045814Z.log` |

- finished: 2026-12-03T05:13:19Z
- total requests: 519
- failed requests: 6
- served by version unknown: 6
- served by version gh-5-b2fc198: 513
- RESULT: 6 FAILED REQUESTS

## Timeline (UTC, from the EB events file)

| Time | Event |
|---|---|
| 04:58:24 | `eb deploy` of `broken-e9c8f59-…` starts; Immutable policy launches one new instance in a temporary Auto Scaling group |
| 05:00:13 | New instance added to the load balancer; EB waits for it to pass health checks |
| 05:02:35 | Health **Degraded**: the new instance fails the ALB health check (`/health` → 500); the old instance keeps serving |
| 05:32:22 | **EB rejects the release on its own**: "did not pass health check after command execution. Aborting the operation." / "Failed to deploy application." (the 1800 s deploy timeout) |
| 05:32:29 | "Deployment failed. Terminating new instances and temporary Auto Scaling group." |
| 05:37:17 | Environment still on `gh-5-b2fc198`; smoke test PASS |

Note: an `abort-environment-update` call was sent at 05:32:41, 19 seconds **after** EB had already rejected the release, so it had no
effect on the outcome.

## About the 6 "failed requests" in the zero-downtime log

All 6 are status `000` between 05:01:11 and 05:01:15, each failing within 4–18 ms. curl got no HTTP response at all, which
fits a short network/DNS drop on the test laptop. The load balancer recorded **0** ELB 5xx, **0** target 5xx, **0** target
connection errors and **0** rejected connections for the whole deploy: see [`failed-deploy-alb-metrics.md`](failed-deploy-alb-metrics.md).
Every request that got a response (513) was answered by the old version `gh-5-b2fc198`.
