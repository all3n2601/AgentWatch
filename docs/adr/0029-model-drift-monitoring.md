# 0029: Monitor the serving model for input drift from a scheduled workflow

Date: December 7, 2026. Status: proposed in the `feature/model-drift-monitoring` PR (merged as #154; live results of 2026-12-07 are in the consequences below).

The two-lane deploy ([ADR 0028](0028-two-lane-model-deploy.md)) puts a model on Cloud Run, and
nothing says whether the data it now scores still looks like the data it was trained on. The course
asks for monitoring of the deployed model for decay and data shift, with thresholds declared in
advance and a notification. Live runs carry no ground-truth labels, so **this change measures input
drift only**. Whether the model has decayed is a separate check that this change does not build; it
is covered by the weekly decay paragraph under Decision.

**Decision.**

- **A scheduled GitHub workflow plus a counting-only worker endpoint (approach A).** The worker
  counts: `POST /v1/live/drift` (platform principals only) bins the served model's live feature rows
  from closed runs into the bin edges and categories the caller sends and returns counts, the
  number of steps and runs, and the served identity. It holds no reference, computes no PSI and
  applies no threshold. The repository decides: `deploy/model-monitor/decide.py` computes each
  feature's population stability index (PSI) and applies the declared thresholds, and
  `monitor-model.yaml` reports the result. This reuses the deploy workflow's workload-identity
  pool, service token and Slack webhook, and `workflow_dispatch` works with the job's built-in
  token, so the retraining trigger needed no new credential.
- **Not a Cloud Run Job with Cloud Scheduler (B).** It could read Cloud SQL directly and is
  GCP-native, but it needs a GitHub token in Secret Manager to start retraining, new IAM and another
  image, for the same result.
- **Not Evidently or TFDV on exported data (C).** The live database is not reachable from GitHub, so
  it would need an export step and copies of live rows outside it.
- **The reference is its own registry package, bound to the model by hash.** Registry versions are
  immutable, so a file cannot be added to a model version that exists. The per-input training bins
  (`reference-stats.json`, from `make reference-stats`) go to a third package,
  `attribution-reference`, under the same `m-<12 hex>` version as the model, pushed by model CI only
  when the model is pushed. The two model packages and the model's identity hash are unchanged.
  The reference records the SHA-256 of `classifier.txt`; the monitor compares it with the
  classifier hash the worker reports for the serving model and reports `no_reference` on a
  mismatch, so a reference is never held against another model's rows. The version name alone is
  not trusted.
- **Thresholds are declared before evaluation and are not tuned.** They live in
  `deploy/model-monitor/drift-v1.toml` (version `drift-v1`): PSI warn at 0.10 and breach at 0.25
  per feature, a model `breach` when at least 3 features breach, a verdict only with at least 500
  live steps from at least 10 runs (steps of one run are correlated), a 24 hour window checked every
  6 hours, at most 200 runs read per check, and a 0.0001 share floor so an empty bin keeps PSI
  finite. A change is a new file with a new version, not an edit. The owner approved the values
  before any live evaluation.
- **Verdicts say what was and was not measured.** `ok`, `warn` and `breach` follow from the PSI
  values. `insufficient_data` (too few steps or runs) and `no_reference` (no model version label,
  no registered reference, a reference that does not match the served classifier, or a worker that
  refused to count) are their own results, quiet in Slack, and never read as "no drift". A missing
  feature reading is its own bin, never counted as zero, and a verdict that did not read a value
  publishes no metric for it. A `breach` is a result, so the job stays green; it fails only when
  the check could not run. A PSI says the inputs moved, not that predictions got worse, and an
  uncontrolled comparison like this one does not say why.
- **The counted population is completed steps only.** The worker counts the steps the model scores
  (state `completed`, the same filter the attribution pass uses) from runs in a terminal state
  inside the window, newest first, up to `max_runs` and a 20 second deadline; a read cut by either
  is marked `truncated_by` in the response and the verdict. Failed and cancelled steps are not
  counted. Whether the training reference's rows have the same step population is not confirmed
  (see Consequences). The three inputs the worker cannot measure live come back all missing.
- **No F1, precision or recall on live traffic.** Live runs have no labels, so such figures would be
  fabricated telemetry. The decay check, a re-score of the serving model on newer labelled recorded
  evidence, is designed in the [spec](../superpowers/specs/2026-12-07-model-drift-monitoring-design.md),
  was merged as a module in #158 and is scheduled by the weekly decay workflow below.
- **The decay re-score runs weekly in its own workflow, `monitor-decay.yaml`.** A separate file
  keeps the working 6-hourly drift path untouched and gives the weekly job its own state artifact
  and inputs (the serving model package and the public DVC dataset). It re-scores the production
  model on labelled replay experiments recorded after its training release, in task groups it never
  trained on, and compares macro F1 with the registered test macro F1 (decay-v1, thresholds declared
  before any real run). `no_new_evidence` is a quiet, honest state: no metric (an unmeasured drop
  is not a zero), no Slack message, no retrain. Only `ok` and `breach` publish
  `agentwatch/decay/macro_f1_drop`; a `breach` alerts Slack and may start retraining through the
  same `retrain.py`, production lane only, under the same 24 hour cooldown and concurrency group as
  drift. The job trusts the verdict file's `status`, never the exit code alone.
- **A production breach can start retraining, at most once a day.** `deploy/model-monitor/retrain.py`
  decides, in a separate `retrain` job of the monitor workflow that alone holds `actions: write`
  (no Google Cloud identity; it reads only the run's verdict artifacts). A `breach` of a real run on
  the `production` lane dispatches `model.yaml` on `main`; a `candidate` breach is reported but
  starts nothing unless the manual `retrain_on_candidate` input is set, because the candidate lane
  sees synthetic demo traffic. The 24 hour cooldown counts only `workflow_dispatch` runs of
  `model.yaml`, whatever their status (a push or pull-request run never blocks), and a dispatch
  whose creation time is unreadable blocks (it fails closed). Both lanes are decided in one pass
  and dispatch at most once. Nothing in the monitor promotes or deploys a model: the pipeline's own
  gates decide eligibility and the existing deploy workflow deploys only what the pipeline pushed.
  Until new data is versioned the pipeline retrains from the pinned dataset and reproduces the same
  model, so **the trigger path is automated, the data refresh is not**.
- **State is a verdict file per run.** `drift-verdict-v1` is kept as an artifact for 30 days. The
  next run reads the newest unexpired `drift-verdict-<lane>` artifact from a `schedule` or
  `workflow_dispatch` run of the workflow on `main`, found by artifact name through `gh api`, so it
  does not depend on that run having succeeded; Slack is told when the verdict changes and once a
  day while a `warn` or `breach` persists. A dry run reads and decides but writes nothing and
  uploads under another name.
- **Monitor identity.** A separate service account on the existing workload-identity pool with its
  `main`-only condition, holding read access to the Cloud Run services and the models repository
  and permission to write custom metrics, nothing that changes a service. The owner runs the IAM
  steps ([runbook](../cloud-run-deployment.md#one-time-setup-for-the-monitor-the-owner-ran-these-on-2026-12-07)).

**Consequences.** The code is tested without the cloud: 516 unit tests of the monitor and deploy
drivers with stubbed `gcloud`, worker and Monitoring calls (`uv run pytest deploy/model-monitor/tests
deploy/model-deploy/tests -q`), the worker suite and the model pipeline suite (2070 passed against a
dedicated PostgreSQL test database, none skipped), and `actionlint` on the workflows. **None of it
has run on GitHub or GCP when it was written; what ran live afterwards is recorded in the next list.**

- **Run live on 2026-12-07** ([runbook](../cloud-run-deployment.md#live-results-on-2026-12-07)):
  after #154 merged and the owner created the monitor service account and its workload-identity
  binding, four dry runs and one real run (`lane=both`, 47928714475) succeeded. Both lanes read
  `insufficient_data` with 0 steps and 0 runs, because no traffic has reached either worker, so
  **no real drift measurement has been made and no `breach` observed**. The Monitoring write created
  `custom.googleapis.com/agentwatch/drift/rows` (GAUGE/DOUBLE, one point per lane, confirmed through
  the Monitoring API); no Slack message was sent; the `retrain` job's `download-artifact` with a
  pattern worked and decided `trigger=false`. The first two dry runs failed for 2 to 3 minutes of IAM
  propagation after the binding was created. Not yet observed: the schedule firing by itself, a
  breach on real traffic, the previous-verdict artifact download after a real verdict,
  `download-artifact` when no lane produced an artifact, and the delivery of any alert-policy
  notification. Since then (2026-12-08) five Cloud Monitoring alert policies exist (the four
  service policies and one on the production lane's `breached_features`), an email channel is
  attached to all five, and a dashboard "AgentWatch model monitoring" exists; none of the policies
  has ever fired, so delivery is unverified, and the dashboard's drift charts show only demo and
  manual runs. The configuration is in `deploy/monitoring/`.
- The schedule is not yet observed: `monitor-model.yaml` has been on `main` since #154 (merged
  2026-12-07 21:15 UTC) and by 2026-12-08 00:50 UTC the 00:17 window had passed with no
  `schedule`-event run (all runs so far are `workflow_dispatch`). GitHub can delay or drop
  scheduled runs, so this is one missed window, not a conclusion
  (`gh run list --workflow monitor-model.yaml --event schedule`).
- **Breach demo, live (2026-12-07, candidate service, synthetic labelled runs from
  `deploy/diagnostics/demo_drift.py`, not real traffic).** Baseline monitor run 47941131784 read
  `ok` (620 steps, 31 runs, max PSI 0.001, no alert). Shifted monitor run 47941597268 with
  `retrain_on_candidate=true` read `breach` (1,220 steps, 61 runs, 5 features breaching, top PSI
  about 1.05 on queue, execution and duration seconds), sent the Slack alert, decided
  `trigger=true` and dispatched `model.yaml` with `GITHUB_TOKEN` (Model pipeline run 47941812469,
  `workflow_dispatch`, completed success). A production-lane `breach` has not been seen.
- The drift endpoint has been tested only against the isolated test database and the synthetic
  demo volume above, not against real traffic on Cloud SQL.
- Found by that demo: the pipeline run created with a `GITHUB_TOKEN` (47941812469) did not trigger
  the deploy workflow, because GitHub does not fire `workflow_run` for runs a workflow's own token
  creates (the push-triggered runs 47940367418 and 47948240221 did start deploy runs 47941078179 and
  47949210766). So the `retrain` job (of the drift monitor, and of the weekly
  decay workflow, which dispatches the pipeline the same way) does not rely on that trigger: after
  dispatching the pipeline it finds the run, waits for it (at most 50 minutes) and, only if it
  succeeded, dispatches the deploy workflow for each lane with `automatic=true`, which decides like
  an automatic run (a rollback pin is respected, never cleared). The cost is a retrain job that
  holds its concurrency group and a runner for the wait; the alternative, a token that is allowed to
  trigger workflows, would add a long-lived secret. That wait and dispatch (#163, merged as
  `418cc927`) are tested against a fake `gh` and by tests that read the workflows, and have not run
  on GitHub; they need a real retrain.
- A reference exists only for a model pushed after this change. There is no backfill command: a
  version that already exists is skipped on a rerun. The candidate's reference `m-008af1ca3879` was
  pushed by the Model pipeline after #154 merged (run 47920813687); the champion's was built from the
  split-v10 training data and uploaded by hand (`m-a44672268ac2`; split and `steps.parquet` SHA-256
  values matched the evaluation record, and a second build was byte-identical). Before it was
  uploaded, production's first dry run read `no_reference`.
- Inputs that are 100% missing in training (`workload_iterations`, `tests_per_step`,
  `worker_capacity`) cannot read as drift against live traffic, and 24 of the champion's 57 inputs
  are more than 50% missing in training. A local rehearsal (no cloud, synthetic references; not a
  recorded run) read `ok` for a baseline and `breach` for a shifted phase against a matching-pattern
  reference, but a baseline breached against a reference with real values for inputs a timings-only
  feed cannot fill; a small shifted phase is diluted by the 24 hour window.
- Neither worker receives real traffic (the candidate has its own empty database), so real checks
  report `insufficient_data` until traffic exists.
- Whether the training reference's step population matches the completed-steps rule is not
  confirmed.
- The decay check is scheduled weekly (`monitor-decay.yaml`, #162; see the decay paragraph under
  Decision). It was dispatched once as a dry run on `main` (run 47953630198: signed in as the
  monitor service account, read the serving model, downloaded the champion, pulled the public DVC
  data, ran the re-score, uploaded `decay-verdict-dry-run`) and read `no_new_evidence`, because no
  labelled evidence newer than the training release exists; the retrain job was skipped. The
  schedule (Mondays 05:23 UTC) is not yet observed to have fired, no `ok` or `breach` decay verdict has been produced and no decay metric
  has been published, so the "model performance" half of monitoring is wired and exercised only as
  a dry run, not measured.
- A run with one red lane gives the other lane no previous state, so its next run may repeat an
  alert. Both lanes breaching in the same minute can dispatch the pipeline twice, which the
  pipeline's concurrency group runs once and queues once.
- A check wakes both workers every 6 hours and adds a cold start. Eligibility rules, gates and
  thresholds of model CI are unchanged.

Spec: [model drift monitoring](../superpowers/specs/2026-12-07-model-drift-monitoring-design.md).
Plan: [implementation plan](../superpowers/plans/2026-12-07-model-drift-monitoring.md).
Runbook: [Monitoring](../cloud-run-deployment.md#monitoring), including
[Retraining](../cloud-run-deployment.md#retraining).
