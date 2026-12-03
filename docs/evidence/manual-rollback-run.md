# Demo: manual rollback workflow (Phase 4f)

- Run: **Rollback** workflow, run id 47046648339: https://github.com/ronirapria963-afk/stayeasy/actions/runs/47046648339
- Started with `gh workflow run rollback.yml --ref main -f version_label=` (empty label = "previous good version").
- `previous_version` skips releases marked `ROLLED-BACK` (gh-7) and `broken-*` labels (the 4b demo), so it chose `gh-3-c3899dd`.

## Steps (UTC)

| Step | Result | Start | End |
|---|---|---|---|
| Install EB CLI | success | 05:59:50 | 05:59:56 |
| Choose version ("Rolling back from gh-5-b2fc198 to gh-3-c3899dd") | success | 05:59:56 | 06:00:06 |
| Deploy chosen version (Immutable) | success | 06:00:06 | 06:09:44 |
| Wait for Green | success | 06:09:44 | 06:09:45 |
| Smoke test | success | 06:09:45 | 06:09:46 |
| Rollback summary | success | 06:09:46 | 06:09:47 |

## Outcome

| Check | Result |
|---|---|
| Version before | `gh-5-b2fc198` |
| Version chosen | `gh-3-c3899dd` (previous good release) |
| EB event | "Environment update completed successfully." 06:09:44 |
| Environment afterwards | Ready / **Green**, version `gh-3-c3899dd` (AWS CLI) |
| `/version.json` afterwards | `{"version":"gh-3-c3899dd"}` |
| Smoke test | PASS |
| Duration | ≈ 9 min 40 s for the redeploy, 10 min for the whole workflow |

Afterwards the latest code was redeployed by a normal push to `main` (see TEST-REPORT §5).
