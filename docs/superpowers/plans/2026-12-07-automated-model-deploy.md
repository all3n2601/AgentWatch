# Automated Model Deploy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new model version in Artifact Registry is built into a worker image, verified, and deployed to Cloud Run with no manual step, in two lanes (champion to production, candidate to a separate not-promoted service).

**Architecture:** A GitHub Actions workflow reacts to the model pipeline finishing on `main` and calls a small Python driver. The driver holds all decisions in pure functions (which version, skip or deploy, pin) and shells out to `gcloud` through an injected runner, so every branch is unit-tested with a stub. It builds with the existing `deploy/cloudbuild/worker.yaml`, deploys a no-traffic tagged revision, checks the model status route with the worker's service token, then moves traffic or leaves the previous revision serving.

**Tech Stack:** Python 3.13 (stdlib only, ruff, pytest), GitHub Actions, `gcloud` (Artifact Registry, Cloud Build, Cloud Run), Secret Manager.

**Spec:** `docs/superpowers/specs/2026-12-07-automated-model-deploy-design.md`

## Global Constraints

- Production lane deploys only a version in the `attribution-champion` package; candidate lane only `attribution-candidate`, served with `AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1` and labelled not promoted.
- Services: `agentwatch-worker` (production, unchanged until the first champion exists) and `agentwatch-worker-candidate` (new). Region `us-central1`, project `agentwatch-512815` (workflow reads them from the existing repository variables `GCP_PROJECT_ID`, `GCP_LOCATION`).
- Registry versions are `m-<12 hex>`; the pointer is "newest version in the package by creation time" (recorded as a choice in the ADR).
- Production traffic moves only after the tagged no-traffic revision passes the status check; a failure leaves the previous revision serving. After the shift the check runs again against the service URL; on failure traffic returns to the previous revision and the run fails.
- A manual rollback pins production (`pinned=true` revision label). Automatic runs skip a pinned service. A manual run with no `version`, or `unpin=true`, clears the pin.
- Automatic runs: `workflow_run` of "Model pipeline" only when `conclusion` is `success`, `head_branch` is `main` and `event` is `push` or `workflow_dispatch`.
- `dry_run` makes no GCP change. The deploy service account gets no Cloud SQL admin rights; the owner creates the candidate database, user and secrets once.
- No change to eligibility rules, gates or thresholds. Secrets are never printed. Every external call has a timeout. Synthetic fixtures live only in tests and are labelled so; the checklist says the production lane is unverified against a real champion.

## Review Focus

- The `attribution-champion` package does not exist (404 from Artifact Registry): the production job reports "no champion" and succeeds as a skip; it never errors or deploys. (Task 1, Task 4)
- First deploy of a lane: the service has no labels or does not exist yet. Treated as "nothing serving", not a crash. (Task 1, Task 4)
- The status route answers 401, non-JSON, a timeout, or the wrong identity: the check fails, traffic does not move (or moves back), and the run is red. (Task 3, Task 4)
- Two runs at once (a pipeline run and a manual dispatch) must not interleave on one service: one concurrency group per lane, not cancelled. (Task 5)
- The service token and check credentials never appear in logs, summaries, Slack text or error messages. (Task 3, Task 4)

---

## File Structure

- Create `deploy/model-deploy/decide.py`: pure decision logic.
- Create `deploy/model-deploy/smoke.py`: the status check (HTTP injected).
- Create `deploy/model-deploy/run.py`: the driver (gcloud runner injected) and CLI entry point.
- Create `deploy/model-deploy/tests/test_decide.py`, `test_verify_model.py`, `test_smoke.py`, `test_run.py`.
- Modify `deploy/cloudbuild/verify_model.py` and `deploy/cloudbuild/worker.yaml`: lane-aware checks.
- Modify `pyproject.toml`: add `deploy/model-deploy/tests` to `testpaths` (shared config; say so in the PR).
- Create `.github/workflows/deploy-model.yaml`.
- Create `docs/adr/0028-two-lane-model-deploy.md`; modify `docs/cloud-run-deployment.md`, `docs/model-ci.md`, `docs/project-checklist.md`.

### Task 1: Decision logic

**Files:**
- Create: `deploy/model-deploy/decide.py`
- Test: `deploy/model-deploy/tests/test_decide.py`
- Modify: `pyproject.toml` (`testpaths`)

**Interfaces:**
- Produces:
  - `Lane = Literal["candidate", "production"]`
  - `@dataclass(frozen=True) RegistryVersion(name: str, created: str)` (`created` is RFC 3339 UTC)
  - `@dataclass(frozen=True) Serving(version: str | None, pinned: bool)`
  - `@dataclass(frozen=True) Decision(action: Literal["deploy", "skip"], version: str | None, reason: str, pin: bool)`
  - `class DecisionError(ValueError)`
  - `def decide(lane: Lane, versions: Sequence[RegistryVersion], serving: Serving, requested: str | None, unpin: bool, manual: bool) -> Decision`
  - `PACKAGES: Mapping[Lane, str]` (`attribution-candidate`, `attribution-champion`)

- [ ] **Step 1: Write the failing tests** in `test_decide.py`, one per rule, asserting the whole `Decision`:
  `test_no_versions_skips_with_no_champion_reason_for_production`, `test_no_versions_skips_for_candidate`, `test_automatic_run_deploys_newest_when_different`, `test_automatic_run_skips_when_newest_is_serving`, `test_automatic_run_skips_when_pinned`, `test_manual_run_of_older_version_deploys_and_pins`, `test_manual_run_of_newest_version_does_not_pin`, `test_manual_run_without_version_deploys_newest_and_clears_pin`, `test_unpin_clears_pin_even_when_version_given_is_newest`, `test_requested_version_missing_from_registry_raises_decision_error`, `test_nothing_serving_deploys_newest`. Use versions `m-aaaaaaaaaaaa` (older) and `m-bbbbbbbbbbbb` (newer).
- [ ] **Step 2:** Run `uv run pytest deploy/model-deploy/tests/test_decide.py -v`. Expected: collection error (module missing).
- [ ] **Step 3: Implement `decide`** per the Global Constraints. "Newest" is the max by `created`, ties broken by `name`. Pin is true only for a manual run whose requested version is not the newest. A pinned service is skipped only by automatic runs. Add `deploy/model-deploy/tests` to `testpaths` and make `decide.py` importable from tests the way `deploy/diagnostics/tests` reaches its scripts (by path, no package install).
- [ ] **Step 4:** Run the file again. Expected: all pass. Run `uv run ruff check deploy && uv run ruff format --check deploy`.
- [ ] **Step 5: Commit** `feature: decide which model version a lane deploys`.

### Task 2: Lane-aware build checks

**Files:**
- Modify: `deploy/cloudbuild/verify_model.py`, `deploy/cloudbuild/worker.yaml`
- Test: `deploy/model-deploy/tests/test_verify_model.py`

**Interfaces:**
- Consumes: the existing `verify_model.py <folder> <calibration SHA-256>`.
- Produces: `verify_model.py <folder> <calibration SHA-256> --lane candidate|production` (lane required); `main(argv: list[str]) -> int` as before. The folder now also holds `registration.json` at its root.

- [ ] **Step 1: Write the failing tests** (build a fixture folder in `tmp_path`, as the earlier manual check did): `test_candidate_accepts_blocking_calibration`, `test_candidate_refuses_non_blocking_calibration`, `test_production_accepts_eligible_non_blocking_pair`, `test_production_refuses_blocking_calibration`, `test_production_refuses_registration_not_eligible`, `test_production_refuses_registration_blocks_promotion`, `test_refuses_calibration_version_that_differs_from_registration`, `test_refuses_registration_identity_that_differs_from_version_name` (a `--version m-...` argument), `test_missing_registration_json_refused`, `test_lane_argument_required`. Registration fields live under `registration["model"]`: `eligible`, `blocks_promotion`, `calibration_version`, `identity_sha256`. Calibration's own version is `calibration.json["version"]`.
- [ ] **Step 2:** Run the file. Expected: failures on the missing option.
- [ ] **Step 3: Implement** the options `--lane` and `--version`, the registration cross-checks above, and the existing hash checks unchanged. Messages name the failed check, never file contents. In `worker.yaml` add substitutions `_LANE: candidate` and `_VERSION_NAME` (default `_MODEL_VERSION`), fetch `registration.json` into `model/` with the other files, pass `--lane "$_LANE" --version "$_MODEL_VERSION"` to the verify step, and set the package substitution so the champion lane downloads from `attribution-champion`.
- [ ] **Step 4:** Run the tests and ruff. Expected: pass.
- [ ] **Step 5: Commit** `feature: check the model pair per deploy lane`.

### Task 3: Status check

**Files:**
- Create: `deploy/model-deploy/smoke.py`
- Test: `deploy/model-deploy/tests/test_smoke.py`

**Interfaces:**
- Produces:
  - `Fetch = Callable[[str, Mapping[str, str], float], tuple[int, str]]` (url, headers, timeout seconds → status, body)
  - `@dataclass(frozen=True) ExpectedModel(state: str, classifier_sha256: str, calibration_version: str, blocks_promotion: bool)`
  - `def check_model_status(fetch: Fetch, base_url: str, token: str, expected: ExpectedModel, timeout_seconds: float = 10.0) -> list[str]` returns problems (empty means pass). It GETs `/v1/live/attribution/model` with `Authorization: Bearer <token>`.
  - `def expected_from_registration(registration: Mapping, lane: Lane) -> ExpectedModel` (`state` is `ready_not_promoted` for candidate, `ready_promoted` for production).

- [ ] **Step 1: Write the failing tests**: `test_matching_status_passes`, `test_wrong_state_reports_problem`, `test_wrong_classifier_hash_reports_problem`, `test_unauthorized_response_reports_problem_without_token_in_message`, `test_non_json_body_reports_problem`, `test_missing_identity_reports_problem`, `test_fetch_exception_reports_problem`, `test_token_never_appears_in_any_problem`. Status JSON follows `ModelStatusView` (`state`, `identity.classifier_sha256`, `identity.calibration_version`, `identity.blocks_promotion`).
- [ ] **Step 2:** Run. Expected: fail (module missing).
- [ ] **Step 3: Implement** both functions plus a default `urllib`-based `fetch`. All failure paths return problems; none raise.
- [ ] **Step 4:** Run tests and ruff. Expected: pass.
- [ ] **Step 5: Commit** `feature: check a deployed worker reports the expected model`.

### Task 4: Driver

**Files:**
- Create: `deploy/model-deploy/run.py`
- Test: `deploy/model-deploy/tests/test_run.py`

**Interfaces:**
- Consumes: Task 1 `decide`, Task 3 `check_model_status`/`expected_from_registration`/`Fetch`.
- Produces:
  - `Runner = Callable[[Sequence[str]], str]` (runs a command with a timeout, returns stdout, raises `GcloudError` on non-zero exit or timeout)
  - `class GcloudError(RuntimeError)`
  - `@dataclass(frozen=True) Result(outcome: Literal["deployed","skipped","rolled_back","failed"], lane: Lane, version: str | None, reason: str)`
  - `def run(lane: Lane, *, runner: Runner, fetch: Fetch, env: Mapping[str, str], requested: str | None, unpin: bool, manual: bool, dry_run: bool) -> Result`
  - `def main(argv: list[str], env: Mapping[str, str]) -> int` writing `result.json` and `summary.md` into `--output-dir`; exit 0 for deployed, skipped, and dry-run; 1 for failed and rolled_back.

- [ ] **Step 1: Write the failing tests** with a recording stub `Runner` and fake `Fetch`: `test_no_champion_package_skips_and_makes_no_change` (stub raises `GcloudError` with "NOT_FOUND" on the package listing), `test_candidate_happy_path_builds_deploys_no_traffic_checks_then_shifts`, `test_check_failure_before_shift_leaves_traffic_and_fails`, `test_check_failure_after_shift_moves_traffic_back_and_reports_rolled_back`, `test_already_serving_version_skips_without_building`, `test_pinned_production_skips_automatic_run`, `test_manual_older_production_version_sets_pinned_label`, `test_dry_run_makes_no_mutating_call` (assert the stub saw only list/describe commands), `test_first_deploy_with_no_service_creates_it`, `test_service_token_never_in_result_or_summary`, `test_registry_version_without_files_fails_before_building`. Mutating commands are `builds submit`, `run deploy`, `run services update-traffic`.
- [ ] **Step 2:** Run. Expected: fail.
- [ ] **Step 3: Implement `run`**: list versions for the lane's package (`gcloud artifacts versions list --format=json`); read the serving version and `pinned` label from `gcloud run services describe` (absent service means `Serving(None, False)`); `decide`; stop for skip or dry run; fetch `registration.json` for `expected_from_registration`; `gcloud builds submit --config deploy/cloudbuild/worker.yaml` with the lane's substitutions, taking the image tag from the build's `id`; read the calibration SHA-256 from the registry file's metadata hashes (if the metadata has none, hash the downloaded file and say in the summary that the check is then self-consistency only); `gcloud run deploy --no-traffic --tag` with labels `model-package`, `model-version`, `deploy-run`, `pinned`, the candidate flag and secrets (`AGENTWATCH_SERVICE_TOKEN` and `DATABASE_URL` from Secret Manager), then the check against the tagged URL; then `update-traffic --to-latest`; then the check against the service URL; on failure `update-traffic --to-revisions=<previous>=100`. Token comes from `env["AGENTWATCH_DEPLOY_CHECK_TOKEN"]`; the project, region and run URL from `env`. Names of secrets and services are module constants. Write `slack.json` for the workflow's Slack step (text only: lane, version, outcome, run link).
- [ ] **Step 4:** Run tests and ruff. Expected: pass.
- [ ] **Step 5: Commit** `feature: drive a verified two-lane model deploy`.

### Task 5: Workflow

**Files:**
- Create: `.github/workflows/deploy-model.yaml`

**Interfaces:**
- Consumes: Task 4 CLI (`python deploy/model-deploy/run.py --lane ... --output-dir ...`); repository variables `GCP_PROJECT_ID`, `GCP_LOCATION`, `GCP_WORKLOAD_IDENTITY_PROVIDER` (existing) and new `GCP_DEPLOY_SERVICE_ACCOUNT`; secrets `AGENTWATCH_DEPLOY_CHECK_TOKEN_PRODUCTION`, `AGENTWATCH_DEPLOY_CHECK_TOKEN_CANDIDATE`, and the existing `AGENTWATCH_ALERT_SLACK_WEBHOOK_URL`.

- [ ] **Step 1: Write the workflow**: triggers and the `if` filter from the Global Constraints; `workflow_dispatch` inputs `lane`, `version`, `dry_run`, `unpin`; `permissions: contents: read, id-token: write`; a matrix of both lanes for `workflow_run` runs (one lane for dispatch); `concurrency: group: deploy-model-${{ matrix.lane }}`, `cancel-in-progress: false`; checkout at `workflow_run.head_sha` (default ref for dispatch); GCP auth with the deploy service account; run the driver; append `summary.md` to `$GITHUB_STEP_SUMMARY`; upload `result.json`; Slack step in the style of `model.yaml` (skipped when the webhook secret is empty); a final step that fails the job when `result.json` says `failed` or `rolled_back`. Pin third-party actions to the same SHAs `model.yaml` uses.
- [ ] **Step 2: Verify**: `actionlint .github/workflows/deploy-model.yaml` reports nothing (install with the project's usual method if absent). Run the driver's unit tests once more.
- [ ] **Step 3: Commit** `feature: deploy new model versions to Cloud Run from CI`.

### Task 6: Docs and records

**Files:**
- Create: `docs/adr/0028-two-lane-model-deploy.md`
- Modify: `docs/cloud-run-deployment.md`, `docs/model-ci.md`, `docs/project-checklist.md`

- [ ] **Step 1: ADR 0028**: the two lanes, "newest in the package" as the pointer, the pin, the service-token check instead of accounts, and the consistency-only limit of the calibration check.
- [ ] **Step 2: Runbook**: add "Automatic deploys": the one-time owner steps as commands with placeholders (deploy service account and its roles: Cloud Build editor, Cloud Run developer, Service Account User on `agentwatch-run`, Artifact Registry reader on the models repo and writer on the images repo; workload-identity binding with the same `main`-only condition; candidate database, user and `DATABASE_URL` secret; the two service-token secrets; the repository variable and secrets), how to run or dry-run the workflow, how to roll back, and how to read a result.
- [ ] **Step 3:** In `docs/model-ci.md` replace the rollback "Open" note with a link to the runbook section. In `docs/project-checklist.md` add a dated entry: what ran (unit tests, actionlint), and that the production lane is **unverified against a real champion** and the candidate lane is unverified against Cloud Run until Task 7.
- [ ] **Step 4: Verify** all relative links resolve and the Markdown renders; run `make` targets for docs only if they exist.
- [ ] **Step 5: Commit** `docs: record the two-lane model deploy and its setup`.

### Task 7: Live check of the candidate lane (needs the owner)

- [ ] **Step 1:** Owner runs the one-time setup from Task 6 (the agent does not change IAM unasked).
- [ ] **Step 2:** Run the workflow by hand with `lane=candidate`, `dry_run=true`, then `dry_run=false`. Expected: the candidate service exists, its status route reports `ready_not_promoted` and the registry version's classifier hash, and Slack shows the outcome.
- [ ] **Step 3:** Run it again. Expected: "skipped, already serving".
- [ ] **Step 4:** Record the dates, run links and results in the checklist, including anything that failed.

## Self-Review

- Spec coverage: lanes (Tasks 1, 4, 5), build checks (2), verification and rollback (3, 4), pin and rollback (1, 4), record and Slack (4, 5), setup and docs (6), live evidence (7). Monitoring and retraining stay out of scope.
- The spec's "check account" was replaced by the service token; the design doc says so.
- Types: `Lane`, `Decision`, `Serving`, `ExpectedModel`, `Result` are defined once and reused by name.
