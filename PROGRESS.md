# StayEasy progress

Tick each item as it is finished and verified. Resume from the first unticked item.

## Phase 0: Setup
- [x] 0.1 PROGRESS.md created
- [x] 0.2 Tools installed (git, python, aws, eb, gh) and versions printed
- [x] 0.3 GitHub CLI logged in (M3)
- [x] 0.4 Alert email saved to `.alert-email` (M4)
- [x] 0.5 GitHub repo `stayeasy` created, local repo initialised, anonymous git identity set

## Phase 1: App and unit tests (no AWS)
- [x] 1.1 rooms-service + unit tests
- [x] 1.2 bookings-service + unit tests
- [x] 1.3 frontend (nginx + UI)
- [x] 1.4 Dockerfiles, docker-compose.yml, docker-compose.test.yml
- [x] 1.5 .gitignore, .gitattributes, .ebextensions, scripts
- [x] 1.6 Unit tests pass locally with >= 80% coverage per service
- [x] 1.7 Committed and pushed (workflows validated on PR #1: stages 1-3 green, deploy skipped)

## Phase 2: AWS deploy (M2, M5)
- [x] 2.1 AWS credentials valid (`aws sts get-caller-identity`)
- [x] 2.2 `setup-aws.sh` run: tables, EB environment Green, monitoring, seed data
- [ ] 2.3 SNS subscription confirmed (M5)
- [x] 2.4 Live CRUD verified via API (docs/evidence/live-crud-check.log); data visible in DynamoDB. Visual UI check pending (Chrome extension not connected)

## Phase 3: Pipeline
- [x] 3.1 GitHub secrets set; `production` environment created
- [x] 3.2 Fully green run on main incl. deploy + smoke test (run 46975457011, ~11 min)
- [x] 3.3 Live /version.json shows gh-2-590c2fd

## Phase 4: Evidence
- [x] 4a Zero-downtime deploy: 464 requests, 0 failed, gh-3 -> gh-5 (docs/evidence/zero-downtime-deploy.log, run 47036272920)
- [ ] 4b Failed deploy rejected by Immutable policy
- [ ] 4c Auto-rollback on smoke failure
- [x] 4d Failing test blocks deploy on PR #2 (docs/evidence/failing-test-blocks-deploy.md)
- [ ] 4e Alarm + SNS email
- [ ] 4f Manual rollback workflow

## Phase 5: Documentation
- [ ] 5.1 README.md
- [ ] 5.2 docs/TEST-REPORT.md
- [ ] 5.3 docs/EVIDENCE-CHECKLIST.md
- [ ] 5.4 docs/REPORT-FACTS.md

## Phase 6: Budget check and handover (M7)
- [ ] 6.1 Running resources listed with costs
- [ ] 6.2 Human decided keep/terminate
