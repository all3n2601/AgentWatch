# Model drift and decay monitoring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure live input drift of the serving model against its own training distribution on a schedule, report it to Cloud Monitoring and Slack with pre-declared thresholds, and re-score the model on newer labelled evidence for decay.

**Architecture:** A reference of per-feature training bins is built at training time and stored in its own `attribution-reference` package. The worker gets one counting-only endpoint (`POST /v1/live/drift`). A pure script (`deploy/model-monitor/decide.py`) computes PSI and applies `drift-v1.toml`; a scheduled workflow wires fetch, count, decide, metrics, Slack and a versioned verdict file.

**Tech Stack:** Python 3.13 (standard library for the monitor, like `deploy/model-deploy/`), FastAPI and psycopg in the worker, numpy in the model pipeline, GitHub Actions, `gcloud`, Cloud Monitoring API.

**Spec:** `docs/superpowers/specs/2026-12-07-model-drift-monitoring-design.md`

**Status (2026-12-07):** tasks 1 to 6 and 9 were built on `feature/model-drift-monitoring` (not merged), plus a
retraining trigger (breach, then a `model.yaml` dispatch at most once per 24 hours) that this plan did not list; it
is task 3 of the deploy plan. **Scope changed:** task 7 (synthetic demo, `feature/drift-demo-script`) and task 8
(decay re-score, `feature/model-decay-rescore`) were handed to a teammate as separate PRs and are not built,
merged or verified here. See [ADR 0029](../../adr/0029-model-drift-monitoring.md).

## Global Constraints

- Thresholds are declared before any live evaluation in `deploy/model-monitor/drift-v1.toml` and changed only by a new version file: per-feature PSI warn 0.10 and breach 0.25; at least 500 live steps and at least 10 distinct runs for a verdict; at most 200 runs read per check, newest first; window 24 hours, checked every 6 hours; model `breach` at 3 or more breaching features, `warn` when any feature warns or breaches; PSI zero-share floor 0.0001.
- Decay thresholds: a macro F1 drop above 0.05 below the registered test macro F1 is `breach`; fewer than 1,000 labelled steps from at least 3 experiments is `no_new_evidence`.
- Verdict statuses are exactly `ok`, `warn`, `breach`, `insufficient_data`, `no_reference`. A missing reading is its own bin and is never counted as zero.
- No F1, precision or recall is ever computed from live traffic.
- The worker counts only; it holds no reference and applies no thresholds. The monitor never opens the database.
- The verdict file is `drift-verdict-v1`: `lane`, `model_package`, `model_version`, `reference_version`, `thresholds_version`, `window_hours`, `steps`, `runs`, `status`, and per feature `psi` and `status`.
- A bearer token never appears in a command line, output, log or verdict file.
- Follow AGENTS.md: ruff, annotations, no new dependencies, squash-merge PRs, `<type>: <change>` commit titles; update `docs/project-checklist.md` with what was and was not verified.

## Review Focus

- A constant feature (all train rows equal): deciles collapse to one value; the reference must stay valid (one bin) and live PSI must not divide by zero.
- A feature entirely missing in the window: counts land only in the missing bin and its PSI is finite.
- A window with zero closed runs, or runs with no terminal steps: `insufficient_data`, never an error and never `ok`.
- A reference whose `feature_version` or model identity differs from the served model: the worker returns 409 and the monitor reports it, never compares.
- An oversized or malformed request (too many features, edges not increasing, `window_hours` out of range): 422 with no database work.
- The previous verdict artifact is absent, from another model version, or malformed: treated as "no previous verdict".

---

## File structure

- Create `pipelines/model/src/agentwatch_model/reference_stats.py`: builds and validates `reference-stats.json`.
- Modify `pipelines/model/src/agentwatch_model/ci_report.py`, `.github/workflows/model.yaml`: stage and push the `attribution-reference` package.
- Create `services/worker/src/agentwatch_worker/drift.py`: request model and pure counting; modify `attribution_store.py`, `attribution_api.py`, `live_store.py`; modify `api/openapi/live.json`.
- Create `deploy/model-monitor/{drift-v1.toml,decide.py,run.py}` and `deploy/model-monitor/tests/`.
- Create `.github/workflows/monitor-model.yaml`; `deploy/model-monitor/demo_drift.py`.
- Modify `docs/cloud-run-deployment.md`, `docs/model-ci.md`, `docs/project-checklist.md`; create `docs/adr/0029-model-drift-monitoring.md`.
- Add `deploy/model-monitor/tests` to the root `pyproject.toml` pytest testpaths (as done for `deploy/model-deploy/tests`).

Tasks 1-5 are one PR (reference, endpoint, decision, driver). Tasks 6-7 a second (workflow, setup docs, demo). Task 8 a third (decay). Task 9 closes each PR's docs.

---

### Task 1: Reference statistics builder

**Files:**
- Create: `pipelines/model/src/agentwatch_model/reference_stats.py`
- Test: `pipelines/model/tests/test_reference_stats.py`
- Modify: `Makefile` (target `reference-stats`, same flags as `calibrate`: `SPLIT`, `EVALUATION_CONTRACT`, `VALIDATION_SCHEMA`, `CANDIDATES_OUTPUT`), `pipelines/model/run_pipeline.sh` (run it after `bias-check`)

**Interfaces:**
- Produces: `build_reference(rows: Sequence[Mapping[str, object]], inputs: Sequence[str], *, feature_version: str, model_identity: str, split_sha256: str, bins: int = 10) -> dict`, returning `{"version": "reference-stats-v1", "feature_version", "model_identity", "split_sha256", "rows": int, "features": {name: {"kind": "numeric", "edges": [float], "shares": [float], "missing_share": float} | {"kind": "category", "categories": [str], "shares": [float], "missing_share": float}}}`. For numeric, `edges` are the sorted unique interior decile cut points (m of them) and `shares` has m+1 entries: shares of non-missing rows in (-inf,c1], (c1,c2], ..., (cm,inf). `shares` plus `missing_share` sum to 1 within 1e-9. A constant feature gives `edges: []` and `shares: [1.0 - missing_share]`.
- Produces: `REFERENCE_FILE = "reference-stats.json"`, `VERSION = "reference-stats-v1"`, `main(argv: list[str] | None = None) -> int` (CLI: `--split`, `--contract`, `--frozen-schema`, `--candidates`, `--output`).

- [ ] **Step 1: Write failing tests** in `test_reference_stats.py`: `test_numeric_deciles_share_sum_to_one` (1,000 rows 0..999: 9 edges, 10 equal shares of 0.1 within 1e-9), `test_constant_feature_has_one_bin` (all 5.0: `edges == []`, `shares == [1.0]`), `test_missing_is_its_own_share_not_zero` (20% `None`: `missing_share == 0.2`, `shares` sum 0.8, no mass moved to the lowest bin), `test_boolean_and_string_become_categories` (`True/False` and `"a"/"b"` give sorted `categories` as strings), `test_rows_and_identity_recorded`, `test_empty_rows_raise_ValueError`, `test_non_finite_numeric_is_refused` (inf/NaN raise ValueError naming the feature).
- [ ] **Step 2: Run** `uv run pytest pipelines/model/tests/test_reference_stats.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `build_reference` and `main` in `reference_stats.py`. Use `numpy.quantile` on the non-missing values at 0.1..0.9, `numpy.unique` for the edges, `numpy.searchsorted(edges, values, side="left")` for bin assignment (so a value equal to an edge falls in the lower bin; the worker must use the same rule, Task 3). `main` reads the train rows through the same split loader `train_candidates.run` uses, the inputs from the candidates' `preprocessing.json` `features`, the identity from the candidates `report.json`, and writes `reference-stats.json` to `--output`.
- [ ] **Step 4: Run** the test file. Expected: PASS. Then `uv run ruff check pipelines/model && uv run ruff format --check pipelines/model`.
- [ ] **Step 5: Commit** `feature: build per-feature training reference bins for drift monitoring`.

### Task 2: Push the reference as its own package

**Files:**
- Modify: `pipelines/model/src/agentwatch_model/ci_report.py` (add `REFERENCE_PACKAGE = "attribution-reference"`; `stage_upload` also stages `reference-stats.json` into `upload-reference/` when present), `.github/workflows/model.yaml` (second upload loop for the reference package under the same `VERSION`, same skip-if-exists rule), `docs/model-ci.md`
- Test: `pipelines/model/tests/test_ci_report.py`

**Interfaces:**
- Consumes: Task 1's `REFERENCE_FILE`.
- Produces: `ci_report.stage(root: Path, output: Path) -> dict` additionally returns `"reference_staged": bool`; the staged folder is `<output>/upload-reference/reference-stats.json`.

- [ ] **Step 1: Write failing tests**: `test_reference_is_staged_when_present`, `test_missing_reference_is_not_an_error` (older runs push the model only; `reference_staged` is false), `test_reference_never_enters_the_model_upload` (the model package upload folder must not contain it, so the model package stays byte-identical).
- [ ] **Step 2: Run** `uv run pytest pipelines/model/tests/test_ci_report.py -v`; Expected: new tests FAIL.
- [ ] **Step 3: Implement** the staging in `ci_report.py` and the workflow loop; the reference is pushed for both packages' versions only when the model is pushed, with version `m-<12 hex>` of the model identity.
- [ ] **Step 4: Run** the tests; `actionlint .github/workflows/model.yaml` clean.
- [ ] **Step 5: Commit** `feature: push each model's drift reference as its own registry package`.

### Task 3: Counting-only drift endpoint

**Files:**
- Create: `services/worker/src/agentwatch_worker/drift.py`
- Modify: `services/worker/src/agentwatch_worker/attribution_store.py` (method `drift_counts`), `attribution_api.py` (route), `live_store.py` (method `closed_runs_since`), `api/openapi/live.json`
- Test: `services/worker/tests/test_drift.py` (pure counting), `services/worker/tests/test_drift_api.py` (route, isolated-schema database like `test_attribution_api.py`)

**Interfaces:**
- Produces in `drift.py`: `FeatureSpec(BaseModel)` with `name: str`, `kind: Literal["numeric","category"]`, `edges: list[float] = []` (strictly increasing, at most 64), `categories: list[str] = []` (at most 64); `DriftRequest(BaseModel)` with `feature_version: str`, `window_hours: int` (1..168), `max_runs: int` (1..500), `features: list[FeatureSpec]` (1..80); `bin_counts(values: Sequence[object], spec: FeatureSpec) -> tuple[list[int], int]` returning the per-bin counts and the missing count; numeric uses `bisect.bisect_left(edges, value)` (same rule as Task 1), a value not in `categories` after `str()` counts in an extra last category bin named by position (`len(categories)`, so `counts` has `len(categories)+1` entries for category kind).
- Produces in the store: `AttributionStore.drift_counts(request: DriftRequest) -> dict` returning `{"feature_version", "serving_key", "identity", "window_hours", "runs": int, "steps": int, "truncated": bool, "features": {name: {"counts": [int], "missing": int}}}`; raises `DriftRefusal(code: Literal["no_model","feature_version_mismatch"])`.
- Produces in `live_store.py`: `LiveStore.closed_runs_since(since: datetime, limit: int) -> list[UUID]`, newest closed first (read the closed time column from the `live_runs` migrations).
- Route: `POST /v1/live/drift`, `dependencies=[Depends(require_platform)]`, 200 body above, 409 `ErrorResponse` for either refusal, 422 for invalid bodies.

- [ ] **Step 1: Write failing pure tests** (`test_drift.py`): `test_value_equal_to_edge_goes_to_lower_bin`, `test_missing_none_is_counted_separately_not_in_lowest_bin`, `test_category_unseen_value_goes_to_overflow_bin`, `test_edges_must_increase` (422 via model validation), `test_too_many_features_refused`, `test_bool_values_use_str_true_false_categories`.
- [ ] **Step 2: Write failing API tests** (`test_drift_api.py`): `test_platform_only` (member token 403, no token 401), `test_counts_rows_of_closed_runs_in_window_only` (one run outside the window, one open run excluded), `test_truncated_when_max_runs_cut_the_window`, `test_zero_runs_returns_zero_counts_not_error`, `test_feature_version_mismatch_is_409_and_does_no_feature_work`, `test_no_serving_model_is_409`, `test_read_does_not_lock_runs` (the route calls `live_feature_rows(..., lock=False)`; assert via a spy).
- [ ] **Step 3: Run** both files; Expected: FAIL.
- [ ] **Step 4: Implement.** `drift_counts` reads each closed run's rows with `live_feature_rows(self.store, run_id, self.declared_interval_seconds(run_id), lock=False, isolate_invalid_steps=True, feature_version=self.feature_version)`, skips invalid steps, and counts the requested features only. No thresholds, no PSI, no reference in the worker. Log a count line, never row values.
- [ ] **Step 5: Regenerate `api/openapi/live.json`** with the repository's existing OpenAPI export (follow how `test_live_contracts.py` checks it) and run `uv run pytest services/worker/tests/test_drift.py services/worker/tests/test_drift_api.py services/worker/tests/test_live_contracts.py -v` with `AGENTWATCH_TEST_DATABASE_URL` set to a dedicated test database. Expected: PASS, none skipped.
- [ ] **Step 6: Commit** `feature: add a counting-only live drift endpoint to the worker`.

### Task 4: Drift decision and thresholds

**Files:**
- Create: `deploy/model-monitor/drift-v1.toml`, `deploy/model-monitor/decide.py`
- Test: `deploy/model-monitor/tests/test_decide.py`
- Modify: root `pyproject.toml` (testpaths)

**Interfaces:**
- Produces: `Thresholds` frozen dataclass loaded by `load_thresholds(path: Path) -> Thresholds` with the Global Constraints values; `psi(reference_shares: Sequence[float], live_counts: Sequence[int], floor: float) -> float` (sum over bins of `(l - r) * ln(l / r)` with shares floored at `floor`; `live_counts` sum zero raises `ValueError`); `decide(reference: Mapping, counts: Mapping | None, thresholds: Thresholds) -> Verdict` where `Verdict` is a frozen dataclass `status: str`, `steps: int`, `runs: int`, `features: dict[str, FeatureVerdict]`, `reason: str | None`, and `FeatureVerdict(psi: float, status: Literal["ok","warn","breach"])`. Each feature compares `shares + [missing_share]` with `counts + [missing]`.

- [ ] **Step 1: Write failing tests**: `test_thresholds_file_pins_declared_values` (asserts every Global Constraints number), `test_identical_distribution_has_zero_psi`, `test_floor_keeps_psi_finite_for_an_empty_live_bin`, `test_shifted_distribution_breaches` (all live mass in one bin of ten), `test_boundary_values` (PSI exactly 0.10 is `warn`, exactly 0.25 is `breach`), `test_three_breaching_features_breach_the_model`, `test_two_breaching_one_warning_is_warn`, `test_too_few_steps_is_insufficient_data`, `test_too_few_runs_is_insufficient_data`, `test_missing_reference_is_no_reference`, `test_all_missing_feature_is_finite`, `test_constant_feature_reference_one_bin`.
- [ ] **Step 2: Run** `uv run pytest deploy/model-monitor/tests/test_decide.py -v`; Expected: FAIL.
- [ ] **Step 3: Implement** `decide.py` (standard library only) and the TOML (`version = "drift-v1"`).
- [ ] **Step 4: Run** the tests; Expected: PASS. Then ruff.
- [ ] **Step 5: Commit** `feature: decide model drift verdicts from declared thresholds`.

### Task 5: Monitor driver

**Files:**
- Create: `deploy/model-monitor/run.py`
- Test: `deploy/model-monitor/tests/test_run.py`

**Interfaces:**
- Consumes: `decide.decide`, `decide.load_thresholds`.
- Produces: `fetch_reference(version: str, *, repository: str, location: str, project: str, run: Runner, workdir: Path) -> dict | None` (None when the package version does not exist; any other failure raises `MonitorError`); `call_drift(base_url: str, token: str, body: Mapping, fetch: Fetch) -> tuple[int, dict]` (token only in the header, no redirects, 30 s timeout, response capped at 1,000,000 bytes, like `deploy/model-deploy/smoke.py`); `verdict_document(...) -> dict` in the `drift-verdict-v1` shape; `metric_points(verdict_document: Mapping) -> list[dict]` for `custom.googleapis.com/agentwatch/drift/{psi_max,breached_features,rows}` with labels `lane` and `model_version`; `should_alert(previous: Mapping | None, current: Mapping, *, now: datetime) -> str | None` returning `"changed"`, `"reminder"` (a `warn` or `breach` unchanged for 24 hours since the previous alert) or None; `slack_payload(document: Mapping, reason: str, run_url: str) -> dict`; `main(argv: list[str] | None = None) -> int` with `--lane`, `--output-dir`, `--previous` (optional path), and `--dry-run`.

- [ ] **Step 1: Write failing tests** with a stubbed runner and fetch: `test_no_reference_package_gives_no_reference_verdict_without_calling_the_worker`, `test_409_is_reported_not_compared`, `test_token_is_never_in_arguments_output_or_verdict`, `test_redirect_is_refused`, `test_first_run_alerts_only_on_warn_or_breach`, `test_unchanged_breach_reminds_after_24_hours_not_before`, `test_return_to_ok_alerts`, `test_insufficient_data_never_alerts`, `test_previous_verdict_for_another_model_is_ignored`, `test_malformed_previous_is_ignored`, `test_metric_points_labels_and_values`, `test_dry_run_writes_the_verdict_but_posts_nothing`.
- [ ] **Step 2: Run** `uv run pytest deploy/model-monitor/tests/test_run.py -v`; Expected: FAIL.
- [ ] **Step 3: Implement** `run.py` (standard library only, `gcloud` through the injected runner as in `deploy/model-deploy/run.py`). `main` exits 0 for every verdict status including `breach` (a breach is a result, not a job failure) and 1 only for a setup or transport error.
- [ ] **Step 4: Run** all of `deploy/model-monitor/tests`; Expected: PASS. Ruff clean.
- [ ] **Step 5: Commit** `feature: add the drift monitor driver with versioned verdict files`.

### Task 6: Monitor workflow and one-time setup

**Files:**
- Create: `.github/workflows/monitor-model.yaml`
- Modify: `docs/cloud-run-deployment.md` (a "Monitoring" section: setup commands, braced `${VAR}` for zsh, owner-run), `.github/workflows` needs no change elsewhere

**Interfaces:**
- Consumes: Task 5's CLI. Uses `vars.GCP_WORKLOAD_IDENTITY_PROVIDER`, new `vars.GCP_MONITOR_SERVICE_ACCOUNT`, and `secrets.AGENTWATCH_DEPLOY_CHECK_TOKEN_CANDIDATE` and `_PRODUCTION` (the service tokens the deploy check already uses), `secrets.AGENTWATCH_ALERT_SLACK_WEBHOOK_URL`.

- [ ] **Step 1: Write the workflow:** `schedule: cron "17 */6 * * *"` and `workflow_dispatch` (inputs `lane`, `dry_run`; `main` only), matrix over the lanes, job `permissions: contents: read, id-token: write, actions: read`; steps: checkout, uv, auth, gcloud, read the lane's service URL with `gcloud run services describe`, download the previous `drift-verdict-<lane>` artifact with `gh run download` (tolerate none), run `deploy/model-monitor/run.py`, upload `drift-verdict.json` as an artifact, write metrics through the Monitoring API with `gcloud monitoring time-series create` or `curl` with the gcloud access token, post Slack only when `run.py` wrote `slack.json`. Skip the production lane quietly when no champion is serving.
- [ ] **Step 2: Document the owner-run setup** in the runbook: service account `agentwatch-model-monitor` with `roles/run.viewer`, `roles/artifactregistry.reader` on `agentwatch-models`, `roles/monitoring.metricWriter`, the workload-identity binding (reuse the pool condition), the GitHub variable, and three Cloud Monitoring alert policies (worker 5xx rate, p95 latency, uptime check on `/readyz`; Cloud Run reserves `/healthz`) as `gcloud` commands.
- [ ] **Step 3: Verify** `actionlint .github/workflows/monitor-model.yaml` is clean; run the workflow's script steps locally with `--dry-run` against the local worker (`localhost:8090`, started in open dev mode) and confirm a `drift-verdict.json` with status `no_reference` or `insufficient_data` is written.
- [ ] **Step 4: Commit** `feature: monitor the serving model for input drift on a schedule`.

### Task 7: Synthetic drift demo

**Files:**
- Create: `deploy/model-monitor/demo_drift.py`
- Test: `deploy/model-monitor/tests/test_demo_drift.py`

**Interfaces:**
- Produces: `main(argv: list[str] | None = None) -> int` with `--worker-url`, `--token-env` (the name of an environment variable holding the token), `--phase {baseline,shifted}`, `--runs N`; refuses a `--worker-url` whose host is the production service (name `agentwatch-worker.`) or is not the candidate service or a loopback address; every run it posts is registered with a `synthetic: true` marker in its registration metadata and an `agentwatch-demo-synthetic` task name.

- [ ] **Step 1: Write failing tests**: `test_refuses_the_production_service`, `test_refuses_an_unknown_host`, `test_posts_the_requested_number_of_runs_marked_synthetic`, `test_baseline_values_stay_inside_the_reference_range_and_shifted_values_do_not` (using a fixture reference), `test_token_is_read_from_the_named_variable_and_never_printed`.
- [ ] **Step 2: Run** the tests; Expected: FAIL. **Step 3: Implement** using the live ingestion contract the SDK documents (`docs/live-ingestion.md`), runs closed after posting. **Step 4: Run** tests; Expected: PASS.
- [ ] **Step 5: Verify locally:** against the local worker, post 12 baseline runs and 12 shifted runs, run `run.py` after each phase with a fixture reference, and record the `ok` then `breach` verdicts in the PR description.
- [ ] **Step 6: Commit** `feature: add a labelled synthetic drift demo for the candidate worker`.

### Task 8: Decay re-score (separate PR; spike first)

**Files:**
- Create: `pipelines/model/src/agentwatch_model/decay_rescore.py`, `docs/superpowers/specs/2026-12-07-model-drift-monitoring-design.md` gets a short addendum
- Test: `pipelines/model/tests/test_decay_rescore.py`
- Modify: `.github/workflows/monitor-model.yaml` (weekly job), `deploy/model-monitor/decide.py` (decay verdict), `deploy/model-monitor/drift-v1.toml` is not changed; decay thresholds live in `deploy/model-monitor/decay-v1.toml`

**Interfaces:**
- Produces: `decay_verdict(registered_macro_f1: float, rescored_macro_f1: float | None, labelled_steps: int, experiments: int, thresholds: DecayThresholds) -> DecayVerdict` with status `ok | breach | no_new_evidence`; `select_new_evidence(rows: Sequence[Mapping], training_experiments: AbstractSet[str], released_on: date) -> list[Mapping]` (experiments not in the training split and recorded after the release date).

- [ ] **Step 1: Spike (read-only, reported before coding):** find how a release row names its experiment and the recorded time, how the registered test macro F1 is stored in `registration.json`, and which scorer scores a labelled row set with a frozen pair (`held_out_model`, `score_held_out`). Write the findings into the addendum. If no recorded-time field exists, stop and report; do not invent one.
- [ ] **Step 2: Write failing tests**: `test_drop_over_declared_limit_breaches`, `test_drop_equal_to_limit_is_ok`, `test_fewer_than_1000_steps_is_no_new_evidence`, `test_fewer_than_3_experiments_is_no_new_evidence`, `test_experiments_in_the_training_split_are_never_selected`, `test_experiment_recorded_before_the_release_is_never_selected`, `test_verdict_says_rescore_on_recorded_evidence_not_live`.
- [ ] **Step 3: Implement** the module and the weekly job (cron `23 5 * * 1`); the job pulls the public DVC remote with no login, scores with the existing scorer, and writes `decay-verdict.json` (`decay-verdict-v1`).
- [ ] **Step 4: Run** the tests; Expected: PASS; ruff clean.
- [ ] **Step 5: Commit** `feature: re-score the serving model on newer labelled evidence for decay`.

### Task 9: ADR, checklist and runbook (with each PR)

**Files:**
- Create: `docs/adr/0029-model-drift-monitoring.md`
- Modify: `docs/project-checklist.md`, `docs/cloud-run-deployment.md`

- [ ] **Step 1: ADR 0029** records approach A over B and C, the separate reference package, counting-only worker, declared thresholds and the label-free stance on live traffic, in the repository's ADR format.
- [ ] **Step 2: Checklist entry** (2026-12-07 date, test counts as run, commands) listing what ran (unit tests, local dry run, local synthetic demo) and what did not (scheduled run on GitHub, Cloud Monitoring writes, alert policies, the endpoint against Cloud SQL, a real breach, production lane).
- [ ] **Step 3: Verify** every relative link and anchor added resolves; no application tests apply to this step.
- [ ] **Step 4: Commit** `docs: record the drift monitoring decision and what is verified`.

---

## Self-review

- **Spec coverage:** reference (Tasks 1-2), endpoint (3), decision and thresholds (4), driver, verdict file, alerts, metrics (5-6), service status alert policies (6), synthetic demo (7), decay (8), docs (9). Gaps: none found.
- **Type consistency:** `reference-stats-v1` field names are the same in Tasks 1, 4 and 5; the numeric bin rule (`searchsorted side="left"` equals `bisect_left`) is stated in Tasks 1 and 3; verdict statuses are the same five strings throughout.
- **Proportion:** the plan holds interfaces and tests; bodies are left to the implementer except the one algorithm (bin rule) that must match across two packages.
