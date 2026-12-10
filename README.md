<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="apps/web/public/brand/agentwatch-wordmark-dark.svg">
    <img src="apps/web/public/brand/agentwatch-wordmark-light.svg" alt="AgentWatch" width="320">
  </picture>
</p>

# AgentWatch

AgentWatch is a resource-class bottleneck profiler for agentic systems. It estimates how much
of each agent step was working versus waiting, attributes contention to GPU inference, CPU
sandboxes, or retrieval, and displays confidence and model-quality measurements.

An eight-week DADS 7305 MLOps final project.

> **Award:** AgentWatch won **2nd place at Expo Day**.

<p align="center">
  <img src="docs/images/readme/landing.png" alt="The AgentWatch landing page: See where your agent's time actually goes" width="860">
</p>

<p align="center"><sub>The deployed web app on Google Cloud Run (captured 2026-12-10).</sub></p>

## Project status

The project is complete for the course: the attribution model is trained, served live on Google
Cloud Run, deployed by CI/CD, and monitored for drift and decay. The
[project checklist](docs/project-checklist.md) keeps the item-by-item record, with dates and run
ids.

| Area | What is built |
|---|---|
| Measurement | OpenTelemetry spans for every agent step; Linux CPU pressure and cgroup counters every 250 ms; vLLM request timing and NVML/DCGM GPU readings where available ([GPU measurement record](docs/gpu-measurement-access.md)); retrieval timing for the in-process BM25 index |
| Agent and workloads | A Qwen3 tool-calling coding agent, and bounded CPU, inference, retrieval and mixed-contention injectors ([injectors](services/injectors/README.md)) |
| Ingestion and history | A FastAPI worker with PostgreSQL: live runs, step events and resource samples ([live ingestion](docs/live-ingestion.md)), saved run history, enterprise accounts and sign-in ([enterprise accounts](docs/enterprise-accounts.md)) |
| Data pipeline | Airflow DAG with TFDV validation, DVC versioning, leakage-safe splits, bias slices and Slack alerts ([pipelines](pipelines/README.md)) |
| Learned attribution | LightGBM classifier and excess-latency regressor tracked in MLflow, temperature-scaled confidence with abstention, compared with the rule baseline. The production champion `m-a44672268ac2` (step-features-v5) scored test macro F1 0.919 on task groups it never trained on ([model pipeline](docs/model-pipeline.md)) |
| Live scoring | Every completed live step gets the rules verdict and the model's prediction or abstention, served by `GET /v1/live/runs/{run_id}/attributions` ([attribution serving](docs/attribution-serving.md)) |
| Dashboard | Next.js workspace pages (overview, runs, live, analysis, compare, experiments, quality, settings) and platform-admin pages ([dashboard guide](docs/dashboard.md)) |
| Cloud deployment | Two Cloud Run model lanes (production champion, candidate) deployed from the Artifact Registry model registry by GitHub Actions and Cloud Build, with a check before traffic moves and a rollback; the web app also deploys automatically ([Cloud Run runbook](docs/cloud-run-deployment.md)) |
| Monitoring and retraining | Drift check every 6 hours (PSI against the training data), a weekly decay re-score on newer labelled evidence, a retrain triggered by a breach, a champion rule that keeps the current model unless the new one is at least as good, Cloud Monitoring metrics, alert policies and a dashboard, and Slack notifications |

## At a glance

When an AI agent step is slow, AgentWatch tells you whether it was doing real work or
waiting, and which resource it waited on: the GPU, a CPU sandbox, or retrieval.

```mermaid
mindmap
  root((AgentWatch))
    The problem
      A slow agent step: real work or waiting?
      A wrong guess means the wrong fix
        Buying GPUs when the CPU is the bottleneck
    Answers for every step
      How much of the time was waiting?
      Which resource: GPU, CPU sandbox or retrieval?
      How sure is the answer?
    Who it helps
      Platform engineers
      AI engineers
      Head of platform, who pays
    Built
      Measure
        OpenTelemetry spans per step
        CPU samples every 250 ms
        vLLM and GPU readings
        Qwen3 tool-calling agent
      Store and show
        FastAPI + PostgreSQL live runs
        Next.js dashboard and admin pages
      Learn
        Rule baseline
        Airflow + DVC + TFDV dataset pipeline
        LightGBM + MLflow, calibrated
      Serve and operate
        Live scoring of every step
        Cloud Run, two model lanes
        Drift and decay monitoring
        Retraining on a breach
```

## Architecture

<a href="docs/architecture.png"><img src="docs/architecture.png" alt="AgentWatch architecture: measure, store and attribute, show, learn, deploy and monitor" width="100%"></a>

Solid boxes are built; grey dashed boxes are stubs or placeholders. Click the image for full size.

## Evidence from the project

| Dataset pipeline (Airflow) | Attribution model, November submission |
|---|---|
| <img src="docs/images/airflow-gantt-2026-10-24.png" alt="Airflow run of the agentwatch_dataset DAG: acquire, build, validate, split, version, push, summarize" width="420"> | <img src="docs/images/model-submission/confusion-selected.png" alt="Confusion matrix of the selected model on the test split" width="420"> |
| One manual run of the `agentwatch_dataset` DAG; `push` is skipped by design ([pipelines](pipelines/README.md)). | The model selected for the 2026-11-15 submission (`training-v3+71c4dd58`), not the current champion; see the [model submission](docs/model-submission.md) and [model pipeline](docs/model-pipeline.md). |

## Live deployment on Google Cloud

- **Serving:** the worker runs on Cloud Run as `agentwatch-worker` (the production champion) and
  `agentwatch-worker-candidate` (the candidate lane). The model files come from the
  `agentwatch-models` Artifact Registry repository and are hash-checked before each build.
- **CI/CD:** a merge to `main` that changes the model pipeline runs the Model pipeline workflow;
  when it succeeds, the Deploy model workflow deploys each lane's newest version
  ([model CI](docs/model-ci.md)).
- **Verify it yourself:** section 4 of the [submission guide](docs/deployment-submission.md) calls
  the deployed endpoint and reads back the model's predictions with
  [`deploy/diagnostics/verify_inference.py`](deploy/diagnostics/verify_inference.py).
- **New project:** [GCP project bootstrap](docs/gcp-bootstrap.md) creates the environment in a new
  Google Cloud project with `deploy/gcp/bootstrap.sh`.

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

## Local development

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
