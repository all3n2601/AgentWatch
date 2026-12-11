<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="apps/web/public/brand/agentwatch-wordmark-dark.svg">
  <img src="apps/web/public/brand/agentwatch-wordmark-light.svg" alt="AgentWatch" width="340">
</picture>

### 🥈 2nd Place · Expo Day, DADS 7305 MLOps, December 2026

**When an AI agent step is slow, AgentWatch tells you whether it was working or waiting, and what it waited on:**
**the GPU, a CPU sandbox, or retrieval.** Every step gets a verdict with calibrated confidence, and the
model abstains when the evidence is too thin to answer.

[![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)](services/worker)
[![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)](apps/web)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](services/worker)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)](services/worker/src/agentwatch_worker/migrations)
[![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-spans%20per%20step-425CC7?logo=opentelemetry&logoColor=white)](services/agent)
[![LightGBM + MLflow](https://img.shields.io/badge/LightGBM%20%2B%20MLflow-0194E2?logo=mlflow&logoColor=white)](docs/model-pipeline.md)
[![Airflow + DVC](https://img.shields.io/badge/Airflow%20%2B%20DVC-017CEE?logo=apacheairflow&logoColor=white)](pipelines/README.md)
[![Cloud Run](https://img.shields.io/badge/Google%20Cloud%20Run-4285F4?logo=googlecloud&logoColor=white)](docs/cloud-run-deployment.md)
[![Held-out macro F1](https://img.shields.io/badge/held--out%20macro%20F1-0.92%20vs%200.21%20rules-5fd63d)](#results)
[![2nd place](https://img.shields.io/badge/%F0%9F%A5%88%202nd%20place-Expo%20Day-6b7280)](#award)

<img src="docs/images/readme/landing.png" alt="The AgentWatch landing page: See where your agent's time actually goes" width="880">

<sub>The deployed app on Google Cloud Run (captured 2026-12-10).</sub>

<img src="docs/images/readme/hero.gif" alt="AgentWatch in 20 seconds: a run_tests step grows from 1.4 s to 9.7 s; is it working or waiting, and waiting on the GPU, a CPU sandbox or retrieval? Guess wrong and you order more GPUs. AgentWatch answers that question for every step." width="880">

</div>

---

## Award

AgentWatch, an eight-week final project for the DADS 7305 MLOps course, won **2nd place at Expo
Day** in December 2026.

---

## The problem

An AI agent runs many steps: model calls, tool calls such as running tests in a sandbox, and
retrieval. When one step is slow, the step's timer cannot tell you why. It might be doing real
work, or it might be **waiting**: queued behind another request on the GPU, stuck for a CPU
sandbox worker, or blocked on retrieval.

A wrong guess means the wrong fix. Teams buy more GPUs when the CPU sandbox was the bottleneck,
or tune prompts when the agent was waiting in a queue the whole time.

**AgentWatch measures first, then attributes.** For every agent step:

1. **Measure.** An OpenTelemetry span for the step, plus CPU pressure and cgroup counters every
   250 ms, vLLM request timing and GPU readings where available.
2. **Attribute.** A LightGBM classifier names the resource the step waited on (`inference`,
   `cpu_sandbox`, `retrieval` or `none`), and a regressor estimates how much of the step's time
   was excess waiting. Threshold rules run beside it as the baseline.
3. **Know when not to answer.** Confidence is temperature-calibrated. Below the threshold the
   model abstains instead of guessing.
4. **Show the evidence.** The dashboard keeps measured queue delay, execution wall time, CPU time
   and estimated waiting apart, and never fills a missing reading with zero.

## Results

Every number below comes from the **held-out test split**: 16,266 steps from **five coding tasks
the model never trained on**. These tasks were declared test before any of them was recorded, and
nothing was tuned or rerun after the results were read
([evaluation record](docs/model-evaluation/2026-12-06-step-features-v5-split-v10/README.md)).

<p align="center">
  <img src="docs/images/readme/results.jpg" alt="On tasks it had never seen: the AgentWatch model scores 0.92 macro F1 against 0.21 for simple threshold rules, more than four times the rules' score, and answers within 2.6 seconds for 95 of every 100 steps" width="760">
</p>

| Measure (held-out tasks) | AgentWatch model | Threshold rules |
| :--- | ---: | ---: |
| Macro F1 across the four classes | **0.919** | 0.212 |
| Macro F1 on 357 mixed-contention steps (more than one resource contended) | **0.508** | 0.026 |
| Clean steps correctly left alone (4,899 clean steps) | **99.98%** | |
| Calibration error (top-label ECE) | **0.0062** | |
| Steps where the model abstained | **0.26%** | |
| Excess-waiting estimate, mean absolute error (share of step time) | **0.065** | |
| Time to a verdict after a step ends, p95 over 203 steps | **2.54 s** | |

Macro F1 is 0.916 after calibration, with abstentions counted as misses; the per-class figures
below use that calibrated scoring over 16,191 scored steps.

| Class | Recall | Precision | F1 |
| :--- | ---: | ---: | ---: |
| `inference` (GPU model server) | 0.879 | 1.000 | **0.936** |
| `retrieval` | 0.979 | 0.867 | **0.920** |
| `cpu_sandbox` | 0.871 | 0.780 | **0.823** |
| `none` (not waiting) | 0.983 | 0.991 | **0.987** |

| Champion model, held-out test | Threshold rules, same steps |
| :---: | :---: |
| <img src="docs/images/readme/confusion-champion.png" alt="Confusion matrix of the champion on the held-out test split: none 98%, cpu_sandbox 88%, inference 89%, retrieval 98% correct" width="420"> | <img src="docs/images/readme/confusion-rules.png" alt="Confusion matrix of the threshold rules on the same steps: almost every contended step is labelled none, and no inference or retrieval step is caught" width="420"> |
| 232 of 13,624 `none` steps flagged by mistake; 133 contended steps missed as `none`. | The rules label almost everything `none` and never catch inference or retrieval. |

<sub>Test predictions of the champion before calibration (macro F1 0.919), from the
[split-v10 evaluation](docs/model-evaluation/2026-12-06-step-features-v5-split-v10/README.md);
rows are the true label, each row's percentages sum to 100%.</sub>

The production champion `m-a44672268ac2` (step-features-v5, 57 inputs) passed **all 11
promotion gates**, declared before evaluation: gain over the rules, gain on mixed contention,
two clean-run false-alarm limits, excess-latency error, calibration, abstention, unseen tasks, a
held-out injection method, instrumentation overhead and attribution latency. It also passed the
separate bias check (worst slice disparity 0.058, no slice flagged).

**What it does not prove.** These are observed results under injected contention, not causal
claims. On the 12 overload replays copied to the live demo, the model flagged the CPU and
retrieval runs correctly and raised no false alarms on clean runs, but it missed the GPU-inference
overload in all 3 runs. GPU readings were measured on one team laptop
([GPU measurement record](docs/gpu-measurement-access.md)).

## See it in action

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/readme/dashboard-home.jpg" alt="Home page: Qwen3 1.7B performance across 10,231 recorded runs, run outcomes 10,218 passed and 13 failed, call types and excess-wait labels"><br>
      <b>Home.</b> 10,231 recorded runs of the Qwen3 1.7B agent: outcomes, call types and
      excess-wait labels by resource.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/readme/dashboard-run.jpg" alt="Run diagnosis: model-call-1 waited longest, 12.40 s in queue; steps ranked by queue delay with queue versus execution for the selected step"><br>
      <b>Diagnosis.</b> Steps ranked by measured queue delay. Here the slowest model call spent
      12.40 s in queue and 2.12 s executing.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/readme/dashboard-run-resources.jpg" alt="Resources tab: CPU pressure, CPU throttled per sample, CPU stall per sample and runner cgroup CPU charts on the step timeline"><br>
      <b>Resources.</b> CPU pressure, throttling and cgroup CPU samples on the same clock as the
      step timeline.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/readme/dashboard-run-attribution.jpg" alt="Attribution tab: the serving model, rules against model per step, and step evidence with verdicts and measured timings"><br>
      <b>Attribution.</b> The serving model, the rules verdict and the model verdict for each step,
      with the evidence behind them. A missing model output reads "unavailable", never a guess.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/readme/dashboard-experiments.jpg" alt="Experiments: mixed contention shows the largest observed impact, 6.1 times clean, across 807 experiments; condition impact for CPU, retrieval, inference and mixed"><br>
      <b>Experiments.</b> 807 controlled experiments. Mixed contention showed the largest observed
      slowdown: a median 6.1× its own clean replay.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/readme/dashboard-quality.jpg" alt="Data quality: quality gate passed, 0 blocking anomalies, telemetry coverage split into present, missed step and no samples"><br>
      <b>Data quality.</b> Telemetry coverage per step. "Missed" and "no samples" stay distinct
      from a measured zero.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/readme/dashboard-analysis.jpg" alt="Analysis: 497 of 9,807 runs were unusually slow; 94% of the 4,172 seconds of extra time was the model working"><br>
      <b>Analysis.</b> 497 of 9,807 runs were unusually slow, and 94% of their extra time was the
      model working, not waiting.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/readme/dashboard-live.jpg" alt="Live runs: recent runs from the live API, run status, feed closed, and final step totals for queue delay and execution wall time"><br>
      <b>Live runs.</b> Runs reported to the live API as they happen, with queue delay and
      execution time totals and a check for late evidence.
    </td>
  </tr>
</table>

<p align="center">
  <sub>Dashboard captures: 2026-12-07, over the team's recorded run history.</sub>
</p>

## How it works

**One agent step, from measurement to verdict:**

```mermaid
flowchart LR
    A["Agent step<br/>model call · tool · retrieval"] --> B["OpenTelemetry span<br/>+ CPU / GPU samples every 250 ms"]
    B --> C["Live ingestion API<br/>FastAPI + PostgreSQL"]
    C --> D{"Rules + LightGBM<br/>calibrated"}
    D -->|confident| E["Waited on: inference ·<br/>cpu_sandbox · retrieval · none<br/>+ excess-wait estimate"]
    D -->|low confidence| F["Abstain"]
    E --> G["Dashboard and<br/>attribution API"]
    F --> G
```

**The model's lifecycle, from experiments to production and back:**

```mermaid
flowchart LR
    R["Controlled experiments<br/>clean + injected contention"] --> P["Airflow DAG<br/>TFDV gate · DVC · split by task"]
    P --> T["LightGBM + MLflow<br/>calibration · bias check"]
    T --> G{"11 promotion gates<br/>declared in advance"}
    G -->|all pass| AR["Artifact Registry<br/>candidate · champion"]
    G -->|any fail| K["Kept, blocked<br/>from promotion"]
    AR --> CR["Cloud Run, two lanes<br/>check before traffic · rollback"]
    CR --> M["Drift every 6 h<br/>decay check weekly"]
    M -->|breach| T
```

<p align="center">
  <img src="docs/images/airflow-gantt-2026-10-24.png" alt="Airflow Gantt chart of the agentwatch_dataset DAG: acquire, build, validate, split, version, push, summarize" width="880"><br>
  <sub>The <code>agentwatch_dataset</code> DAG in Airflow: one manual run on 2026-10-24. Its
  <code>push</code> step was skipped by design (<a href="pipelines/README.md">data pipeline</a>).</sub>
</p>

<a href="docs/architecture.png"><img src="docs/architecture.png" alt="AgentWatch architecture: measure, store and attribute, show, learn, deploy and monitor" width="100%"></a>

<sub>The full architecture. Solid boxes are built; grey dashed boxes are stubs or placeholders. Click
for full size.</sub>

| Part | Choice |
| :--- | :--- |
| Agent | Qwen3 1.7B tool-calling coding agent (Ollama or vLLM), tool allowlist and argument validation |
| Measurement | OpenTelemetry spans; Linux PSI and cgroup v2 CPU counters every 250 ms; vLLM request timing; NVML/DCGM GPU readings; BM25 retrieval timing |
| Contention | Bounded CPU, inference, retrieval and mixed injectors on designated test capacity |
| Ingestion and history | FastAPI worker, PostgreSQL with ordered migrations, atomic and idempotent live ingestion, enterprise accounts and SDK keys |
| Data pipeline | Airflow DAG, TFDV schema gate, DVC versioning, task-grouped leakage-safe splits, bias slices, Slack alerts |
| Model | LightGBM classifier and excess-latency regressor, temperature scaling with abstention, MLflow tracking and registry |
| Dashboard | Next.js 16, React 19, Tailwind CSS, shadcn/ui, Recharts |
| Cloud | Cloud Run (worker in two lanes, web), Cloud SQL, Artifact Registry, Cloud Build, Secret Manager, Cloud Monitoring |
| CI/CD | GitHub Actions: `javascript`, `python`, `go` and `infrastructure` checks; model pipeline, model deploy, web deploy, drift and decay monitors |

## What makes it different

**Missing is never zero.** A step with no host sample is marked "missed" or "no samples", not
0%. Unavailable GPU or CPU telemetry is reported as unavailable; no telemetry is synthesized to
fill a chart.

**Waiting is kept apart from working.** Measured queue delay, execution wall time, process CPU
time, estimated excess waiting and resource saturation are separate numbers. Worker-capacity
contention alone is never reported as host CPU saturation.

**Tested on tasks it never saw.** Splits are grouped by task, so no test task appears in training
or validation. Injection logs and labels never reach the features.

**Thresholds before results.** Every promotion gate, overhead limit and alert threshold is
declared in a versioned contract before the evaluation runs. Failed and inconclusive evidence is
kept, not rerun until it passes.

**It can say "I don't know".** Calibrated confidence with an abstention threshold: 0.26% of
held-out steps abstained, at most 2.5% in any scope.

**A model ships only when it is at least as good.** The champion rule keeps the current model
unless a new one passes every gate and scores at least as well on the same split; a failed
pre-traffic check rolls the deploy back.

## Built for the MLOps brief

| Requirement | Where |
| :--- | :--- |
| Data acquisition and pipeline orchestration | Airflow DAG `agentwatch_dataset` in [`pipelines/orchestration`](pipelines/README.md) |
| Data validation and schema | TFDV gate against `steps-v1.7.pbtxt` ([data card](docs/data-card.md)) |
| Data versioning | DVC (`data/datasets.dvc`, `data/evidence.dvc`) with a GCS remote |
| Bias detection | Slice report in the DAG and `bias_check` before registration ([model bias](docs/model-bias.md)) |
| Training, tuning and experiment tracking | [`pipelines/model`](docs/model-training.md), MLflow |
| Model validation and calibration | [Evaluation contract](docs/evaluation-contract.md), [model calibration](docs/model-calibration.md) |
| Model registry | MLflow registry locally; Artifact Registry `agentwatch-models` in the cloud |
| CI/CD for the model | [Model CI](docs/model-ci.md): pipeline on merge, then a deploy of each lane |
| Deployment | [Cloud Run runbook](docs/cloud-run-deployment.md), [submission guide](docs/deployment-submission.md) |
| Monitoring, drift and decay | [ADR 0029](docs/adr/0029-model-drift-monitoring.md), `deploy/model-monitor/`, Cloud Monitoring |
| Retraining on a breach and notifications | `deploy/model-monitor/retrain.py`, Slack alerts |
| Replication on a new project | [GCP bootstrap](docs/gcp-bootstrap.md) (`deploy/gcp/bootstrap.sh`) |

## By the numbers

| Number | What it measures |
| ---: | :--- |
| **111,256** | labelled agent steps in the current dataset release (`steps-v1.7`) |
| **1,134** | recorded experiments in the DVC evidence store |
| **16,266** | held-out test steps from 5 tasks the model never trained on |
| **11 / 11** | promotion gates passed by the production champion |
| **0.92 vs 0.21** | held-out macro F1, model against threshold rules |
| **2.54 s** | p95 time from a step ending to its verdict |
| **250 ms** | resource sampling interval |
| **6 h** | input-drift check interval (PSI against the training data) |
| **2** | Cloud Run model lanes, production champion and candidate |
| **4,534** | Python test functions, plus 1,222 TypeScript tests |
| **34** | architecture decision records in [`docs/adr`](docs/adr) |
| **165** | merged pull requests |

## Live deployment on Google Cloud

- **Serving:** the worker runs on Cloud Run as `agentwatch-worker` (the production champion) and
  `agentwatch-worker-candidate` (the candidate lane). The model files come from the
  `agentwatch-models` Artifact Registry repository and are hash-checked before each build.
- **Web app:** `agentwatch-web` on Cloud Run, deployed automatically with a check before traffic
  moves and a rollback. The **Our stack** page shows Cloud Run and Cloud SQL health.
- **CI/CD:** a merge to `main` that changes the model pipeline runs the Model pipeline workflow;
  when it succeeds, the Deploy model workflow deploys each lane's newest version
  ([model CI](docs/model-ci.md)).
- **Monitoring:** an input-drift check every 6 hours (verified live on a synthetic feed, with a
  retrain triggered from the candidate lane), and a weekly decay re-score on newer labelled
  evidence (scheduled; its one dry run found no newer evidence yet).
- **Verify it yourself:** section 4 of the [submission guide](docs/deployment-submission.md) calls
  the deployed endpoint and reads back the model's predictions with
  [`deploy/diagnostics/verify_inference.py`](deploy/diagnostics/verify_inference.py).
- **New project:** [GCP project bootstrap](docs/gcp-bootstrap.md) creates the environment in a new
  Google Cloud project with `deploy/gcp/bootstrap.sh`.

The [project checklist](docs/project-checklist.md) keeps the item-by-item record, with dates and
run ids, including what is still unverified.

## Run it locally

The repository also runs locally: the CPU and coding experiments, the dashboard, the worker with
PostgreSQL, and a local LLM. The dashboard's pages, filters and measurement definitions are in
[the dashboard guide](docs/dashboard.md).


### Local LLM with tool support

Run `make llm-up` to start Docker Ollama and download Qwen3 1.7B. With PostgreSQL and the
ingestion API running, `make agent-run` executes one fixed coding task with the instrumented
agent and reports its model calls, tool calls and retrieval as live steps; see
[the agent runner guide](services/agent/README.md). The dashboard's **Agent** tab shows agent
evidence saved by the earlier tool-calling demo. See [the Docker LLM guide](docs/llm-demo.md)
for model setup and limits.
`AGENTWATCH_LLM_GPU=1 make llm-up` adds optional NVIDIA GPU access; the measured signals on the
team's GPU laptop are in [the GPU measurement access record](docs/gpu-measurement-access.md).

## First working experiment

With `uv` installed, run:

```sh
make demo-cpu
```

Open `.data/cpu-demo/report.html` to compare the same CPU task with an idle and busy worker.
The command runs five clean baseline repetitions, then submits a competing CPU task ahead of
the measured task to a single-worker process pool. It uses real enqueue/start timestamps to
attribute sandbox queue delays, without giving the attribution rule injection metadata.

The report includes directly measured queue time, execution wall time, and resource attribution.
`results.json` preserves measurements and experiment checks; `spans.jsonl` contains the
OpenTelemetry spans. Each rerun replaces these local artifacts.

The experiment passes when baseline execution variability is below 15%, the task outputs match,
the clean step is classified `none`, and the busy-worker step has an increased queue delay
classified `cpu_sandbox`. A noisy run exits unsuccessfully and keeps its evidence for inspection.

This first proof measures CPU **worker capacity contention**, not host CPU saturation. Execution
wall time is not pure working time, and the rule does not provide learned or calibrated confidence.
No Docker, cloud account, GPU, or model download is required. See
[the CPU demo guide](docs/cpu-demo.md) for details.

### Coding test-tool experiment

```sh
make demo-coding
```

Open `.data/coding-demo/report.html`. This replaces the hash-only step with an actual test-tool
invocation: a separate Python interpreter executes three checks in a fixed small project.
It uses the same clean/busy-worker replay and exports `sandbox.run_tests` spans.
This is a deterministic tool fixture; the model-driven coding agent is `make agent-run` above.

Both experiments sample Linux host CPU pressure and cgroup v2 CPU counters every 250 ms into
`samples.jsonl` and attach summaries for each evaluation step's time window. On macOS or systems
without those files, metrics are explicitly unavailable. Attribution still uses directly measured
worker queue time; missing hardware telemetry is never replaced with synthetic measurements.

## Dashboard

```sh
make dev-web
```

Open `http://localhost:3000` to explore the recorded CPU and coding experiments. The dashboard
uses Tailwind CSS, shadcn/ui, and Recharts. Switch experiments, compare execution and queue time,
inspect the trace waterfall, filter steps, and open the evidence panel for each attribution.
The telemetry view distinguishes missing CPU pressure readings from measured zero values.

For persistent history, start PostgreSQL and the ingestion API:

```sh
make infra-up
make dev-worker
```

In another terminal, import existing evidence or record a new run:

```sh
make import-runs
make record-coding
```

Use **Refresh**, choose a saved run, and optionally compare it with another run of the same kind.
Each run retains its own results, OpenTelemetry spans, and CPU samples. Downloads follow the selected
run even after new experiments replace the local files. Duplicate imports do not duplicate records.

The dashboard reads history through the FastAPI service at `http://127.0.0.1:8090`.
`AGENTWATCH_API_URL` overrides this address on the Next.js server and publishing client.
If the API is unavailable, the dashboard explicitly falls back to the latest local artifacts;
`AGENTWATCH_DATA_DIR` overrides their directory. Without recorded experiments, setup instructions
appear instead of synthetic charts. See [the ingestion guide](docs/ingestion-api.md) for saved
history and [live ingestion](docs/live-ingestion.md) for live runs, which are scored as each step
completes.

## Repository layout

- `apps/web` — Next.js product UI and presentation BFF
- `apps/control-plane` — Go health API scaffold
- `apps/cli` — Go command-line client
- `services/worker` — FastAPI ingestion, live scoring and drift service, profiling, and
  experiment tooling
- `services/agent` — the instrumented Qwen3 tool-calling agent
- `services/injectors` — bounded CPU, inference and retrieval contention injectors
- `services/sandbox` — Python sandbox runtime scaffold
- `api` — OpenAPI and Protobuf contracts
- `packages` — shared UI, the Python and TypeScript SDKs, step features (`features`), and the
  serving model loader and rules (`attribution`)
- `db` — database documentation; packaged migrations live with the ingestion service
- `pipelines` — dataset pipeline: stages (`data`), TFDV gate (`validation`), DVC (`versioning`),
  and the Airflow DAG (`orchestration`); the model pipeline (`model`)
- `deploy` — local Compose and Dockerfiles; Cloud Build configs (`cloudbuild`); the model and
  web deploy drivers (`model-deploy`, `web-deploy`); drift and decay monitoring and retraining
  (`model-monitor`); Cloud Monitoring policies and dashboard (`monitoring`); the GCP bootstrap
  (`gcp`); and diagnostics, including the inference check (`diagnostics`)

Each language uses its native toolchain. The root `Makefile` only coordinates common tasks.

## Data pipeline in Airflow

The course submission guide for the data pipeline (setup, running it, folder structure, DVC,
tests, and how each requirement is met) is [`pipelines/README.md`](pipelines/README.md).

The Airflow DAG `agentwatch_dataset` in `pipelines/orchestration/dags/` runs the dataset commands
in order: acquire (add recorded runs to the evidence store) → build → validate (TFDV gate) →
split → version (integrity check, then DVC) → push → summarize → alert → finish, with the bias
slice report running beside versioning. A failed slice report fails the run and is alerted, but
the run summary is still posted. Each task runs the same command
as its `make` target, in that stage's own environment. Refused run directories, gate anomalies,
or a failed integrity check fail the task and stop the run. Runs the build rejects do not: each is
recorded with its reason in the build report, and the run continues with the rest. Only the push
to the DVC remote is retried, and it is skipped only when DVC reports no default remote. The last
task logs a run summary (release, rows, runs and rejections, build report, split, leakage status,
and whether the version was pushed).

```bash
make pipeline-setup                                       # every stage environment, once (warms TensorFlow)
make pipeline-run                                         # run the DAG once from the stored evidence
make pipeline-run PIPELINE_RUN_DIRS=".data/coding-demo"   # add recorded runs first
make pipeline-ui                                          # scheduler and UI on http://localhost:8080
```

Airflow's home (metadata database and task logs) is `.data/airflow`. Tasks read
`AGENTWATCH_ROOT` (default: this checkout), `AGENTWATCH_DATASET_API_URL` (also build from runs
saved through the ingestion API), and `AGENTWATCH_STAGE_TIMEOUT_SECONDS` (default 1800). The DAG
does not commit the updated `data/*.dvc` files; commit them yourself after a run. The API source
(`AGENTWATCH_DATASET_API_URL`, or `--source api:...`) and the run publisher behind `make
record-*` and `make import-runs` send no credential, so a worker in the default `required` auth
mode answers them `401`; builds from local run directories are unaffected
([details](docs/enterprise-accounts.md#known-limits)).

### Slack alerts

The DAG posts to a Slack incoming webhook when any task fails for good (with its error tail and
log link), and posts every successful run's summary (release, rows, runs, rejections, split,
versioned and pushed). The summary is marked ✅ when clean, or ⚠️ with its findings: drift
against the previous passing release, more than `AGENTWATCH_ALERT_MAX_REJECTED_SHARE` of runs
rejected by the build (default 0.10, declared before collection), a leakage check that did not
pass, or a version not pushed because no DVC remote is configured. The summary also lists the
bias slice report's flag count, but slice flags are not findings: they describe the release's
composition, which a run does not change, so on today's data every run would carry the same
warning. Without a webhook, a failure
only logs a warning, and the `alert` task lists any findings in its log and is marked skipped,
so nothing looks delivered when it was not. Invalid alert settings fail the `alert` task without
retries. Drift is read from the gate's result file, not its printout.

Failure messages include the failing command's stderr tail, so stages must not print secrets
when they fail. A post is retried up to three times, so a timeout after Slack accepted it can
show the same message twice. If Slack itself is unreachable, the only record is an error in the
task log; there is no second channel.

1. In Slack, create an app at <https://api.slack.com/apps> → **Incoming Webhooks** → turn on →
   **Add New Webhook to Workspace** → pick the alerts channel, and copy the URL.
2. Put it in the repository's `.env` (git-ignored; copy `.env.example` if you have none). The
   DAG reads only the two `AGENTWATCH_ALERT_*` keys from it, and a variable exported in the
   shell or Airflow's environment overrides the file:

   ```bash
   AGENTWATCH_ALERT_SLACK_WEBHOOK_URL=https://hooks.slack.com/services/…
   AGENTWATCH_ALERT_MAX_REJECTED_SHARE=0.10
   ```

3. Run `make pipeline-run`.

Stage details
are in [the data card](docs/data-card.md) and [the data pipeline plan](docs/data-pipeline-plan.md).

## Prerequisites

- Node.js 22 or later and pnpm 10
- Python 3.13 or later and `uv`
- Go 1.27 or later
- Docker with Compose

## Run the development scaffold

```sh
cp .env.example .env
make bootstrap
make infra-up
```

Then start the components you are working on in separate terminals:

```sh
make dev-web
make dev-api
make dev-worker
```

`make dev-web` runs the web app with sign-in off for local development. Started any other way
(`pnpm dev`, `next start`) it requires a signed-in account unless `AGENTWATCH_WEB_AUTH=off` is
set; see [enterprise accounts](docs/enterprise-accounts.md#local-development-with-web-sign-in-off).

The web app runs at `http://localhost:3000`, the control plane at `http://localhost:8080`,
and the worker administration API at `http://localhost:8090`.

Run all available checks with `make check`.

## Contributing

See [the contributor guide](CONTRIBUTING.md) for setup, branch naming, verification,
and PR review requirements. Coding agents must also follow [AGENTS.md](AGENTS.md).

## Project documents

- [Project completion and testing checklist](docs/project-checklist.md)
- [Problem statement and project plan](docs/problem-statement-and-plan.md)
- [Feature plan](docs/feature-plan.md)
- [Implementation plan and migration backlog](docs/implementation-plan.md)
- [Deployment submission guide](docs/deployment-submission.md): the Cloud Run model deployment,
  replication steps, inference check, monitoring and retraining
- [GCP project bootstrap](docs/gcp-bootstrap.md): one script that creates the deployment in a new
  Google Cloud project
- [Data pipeline](pipelines/README.md), [model pipeline](docs/model-pipeline.md) and
  [model CI](docs/model-ci.md)

Stack: an OpenTelemetry-instrumented Python agent, resource sampling, LightGBM, MLflow, FastAPI,
PostgreSQL, Airflow, DVC, TFDV, Next.js, Google Cloud Run, Artifact Registry, Cloud Build and
Cloud Monitoring. Evaluation compares learned attribution against threshold rules using
reproducible contention experiments.

<sub>AgentWatch is the eight-week DADS 7305 MLOps final project of a six-person team. 🥈 2nd place, Expo Day, December 2026.</sub>
