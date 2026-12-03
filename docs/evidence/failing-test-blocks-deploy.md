# Demo: a failing test blocks the deploy (Phase 4d)

- Pull request: https://github.com/ronirapria963-afk/stayeasy/pull/2 (branch `demo/failing-test`, one assertion broken on purpose in `rooms-service/tests/test_rooms.py`)
- CI run: https://github.com/ronirapria963-afk/stayeasy/actions/runs/46983840855

| Job | Result |
|---|---|
| Frontend nginx config test | success |
| Unit tests (rooms-service) | failure |
| Unit tests (bookings-service) | success |
| Docker build (matrix: rooms-service, bookings-service, frontend) | skipped (GitHub shows skipped matrix jobs under their unexpanded name) |
| Integration tests (Docker Compose) | skipped |
| Deploy to Elastic Beanstalk | skipped |

Failing test output (from the CI log):

```
2026-12-02T22:30:33.8188048Z E       AssertionError: assert {'service': '...status': 'ok'} == {'status': 'B...ooms-service'}
2026-12-02T22:30:33.8192229Z tests/test_rooms.py:21: AssertionError
2026-12-02T22:30:33.8199500Z FAILED tests/test_rooms.py::test_health_returns_ok - AssertionError: assert {'service': '...status': 'ok'} == {'status': 'B...ooms-service'}
2026-12-02T22:30:33.8203039Z ========================= 1 failed, 38 passed in 5.93s =========================
```

**Result:** the unit-test job failed, so `build`, `integration-tests` and `deploy` were skipped. Nothing was deployed. The PR was then closed without merging and the branch deleted.
