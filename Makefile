.DEFAULT_GOAL := help

.PHONY: help bootstrap dev dev-web dev-api dev-worker create-admin demo-cpu demo-coding record-coding record-cpu import-runs add-evidence dataset validate-dataset split-dataset slice-dataset sweep-truth optimization-schedule optimization-plan optimization-run optimization-gates compare-optimization overhead-verdict rule-baseline train-candidates calibrate reference-stats compare-models score-held-out measure-attribution-latency freeze-dataset-schema version-dataset retire-release push-dataset pull-dataset fetch-dataset dataset-status dataset-merge-driver requirements sdk-wheel pipeline-setup pipeline-run pipeline-ui llm-up llm-down vllm-up vllm-down dcgm-up dcgm-down cgroup-reader-up cgroup-reader-down gpm-exporter agent-tasks agent-run agent-batch agent-resend agent-overhead agent-admission-overhead agent-experiment agent-capacity-sweep agent-capacity-sweep-steps sandbox-image sandbox-verify sandbox-sweep infra-up infra-down format lint typecheck test check

help: ## Show available commands
	@awk 'BEGIN {FS = ":.*## "; printf "AgentWatch commands:\n"} /^[a-zA-Z_-]+:.*## / {printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

bootstrap: ## Install JavaScript and Python dependencies
	pnpm install
	uv sync --all-packages

dev: ## Start infrastructure and print app development commands
	$(MAKE) infra-up
	@echo "Run in separate terminals: make dev-web, make dev-api, make dev-worker"

dev-web: ## Start the Next.js app (web sign-in off: local development only)
	AGENTWATCH_WEB_AUTH=off pnpm --filter @agentwatch/web dev

dev-api: ## Start the Go control plane
	go run ./apps/control-plane/cmd/server

dev-worker: ## Start the ingestion API (auth mode open: local development only) and initialize PostgreSQL schema
	AGENTWATCH_AUTH_MODE=open uv run --package agentwatch-worker uvicorn agentwatch_worker.app:app --reload --port 8090

# EMAIL (a command-line or environment variable) reaches the recipe as an exported environment
# value and is read as "$$EMAIL", so it is never interpolated into the command text. A
# target-specific `export` is avoided because GNU Make 3.81 (macOS) does not support it.
create-admin: ## Create the first platform admin (EMAIL=you@example.com; password from AGENTWATCH_ADMIN_PASSWORD or a prompt)
	$(if $(EMAIL),,$(error Set EMAIL=you@example.com))
	uv run --package agentwatch-worker python -m agentwatch_worker.identity_cli create-admin --email "$$EMAIL"

demo-cpu: ## Run the local CPU queue experiment and generate a report
	uv run --package agentwatch-worker python -m agentwatch_worker.demo

demo-coding: ## Profile a real Python test tool with clean and busy-worker runs
	uv run --package agentwatch-worker python -m agentwatch_worker.demo --workload coding --output .data/coding-demo

record-coding: ## Run the coding experiment and save it through the API (publisher sends no credential: needs open auth)
	uv run --package agentwatch-worker python -m agentwatch_worker.demo --workload coding --output .data/coding-demo --publish

record-cpu: ## Run the CPU experiment and save it through the API (publisher sends no credential: needs open auth)
	uv run --package agentwatch-worker python -m agentwatch_worker.demo --publish

import-runs: ## Import existing local experiment results, spans, and samples (publisher sends no credential: needs open auth)
	uv run --package agentwatch-worker python -m agentwatch_worker.publish --output .data/coding-demo --kind coding
	uv run --package agentwatch-worker python -m agentwatch_worker.publish --output .data/cpu-demo --kind cpu

# Curated evidence and dataset releases are DVC-tracked under data/; .data/ stays scratch output.
DATASET_EVIDENCE ?= data/evidence
DATASET_SOURCES ?= local:$(DATASET_EVIDENCE)
DATASET_OUTPUT ?= data/datasets
# Tools resolve from this checkout, so the dataset targets also work with make -f from another
# directory (the versioning tests run them in throwaway repositories).
AGENTWATCH_ROOT := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
DATA = uv run --project "$(AGENTWATCH_ROOT)" --package agentwatch-data python -m agentwatch_data
DVC = uv run --project "$(AGENTWATCH_ROOT)/pipelines/versioning" --frozen dvc

add-evidence: ## Validate recorded run directories or replay experiment directories and copy them into the versioned evidence store (RUN=".data/coding-demo ...")
	$(if $(RUN),,$(error Set RUN to one or more recorded run directories or replay experiment directories, for example RUN=.data/coding-demo))
	$(DATA).evidence --store $(DATASET_EVIDENCE) $(RUN)

dataset: ## Build a versioned step dataset release from the evidence store (DATASET_SOURCES="local:data/evidence api:http://127.0.0.1:8090"; an api: source sends no credential; DATASET_SCHEMA=steps-v1.7 opts in to the step-features-v5 schema)
	$(DATA).build $(foreach source,$(DATASET_SOURCES),--source $(source)) --output $(DATASET_OUTPUT)$(if $(DATASET_SCHEMA), --schema-version $(DATASET_SCHEMA))

VALIDATION_SCHEMA ?= pipelines/validation/schema/steps-v1.5.pbtxt
LATEST_RELEASE = $(DATA).releases --output $(DATASET_OUTPUT)

validate-dataset: ## Check the newest published release with the TFDV quality gate (Python 3.13; exits 1 on anomalies)
	release=$$($(LATEST_RELEASE)) && uv run --project pipelines/validation python -m agentwatch_validation validate --release "$$release" --schema $(VALIDATION_SCHEMA)

EVALUATION_CONTRACT ?= pipelines/model/evaluation-contract.toml

split-dataset: ## Freeze train/validation/test splits of the newest release (refused unless its latest gate verdict passed), with the leakage check
	release=$$($(LATEST_RELEASE)) && $(DATA).splits --release "$$release" --contract $(EVALUATION_CONTRACT) --frozen-schema $(VALIDATION_SCHEMA)

sweep-truth: ## Label recorded capacity-sweep steps with the sweep-truth-v2 rule (STEPS=<steps folder> [OUTPUT=<folder>])
	@test -n "$(STEPS)" || { echo "usage: make sweep-truth STEPS=<steps folder> [OUTPUT=<folder>]" >&2; exit 2; }
	$(DATA).sweep_truth "$(STEPS)" $(if $(OUTPUT),--output "$(OUTPUT)")

slice-dataset: ## Slice the newest release for bias (with its newest split, if any): flags, mitigations, and balancing weights under .data/reports/<release>
	release=$$($(LATEST_RELEASE)) && $(DATA).slices --release "$$release" --newest-split

OPTIMIZATION_CONTRACT ?= pipelines/model/optimization-contract.toml

optimization-schedule: ## Print the seeded batch order an optimization experiment's manifest preregisters (MANIFEST=<experiment>/manifest.json)
	$(if $(MANIFEST),,$(error Set MANIFEST to an optimization experiment's manifest.json))
	$(DATA).optimization_comparison schedule --manifest "$(MANIFEST)" --contract $(OPTIMIZATION_CONTRACT)

optimization-plan: ## Print the manifest blocks this host preregisters: task digests, queue bounds, identity (TASKS="a b", HOST_ID=label, OPTIMIZATION_ARGS="--model-backend vllm ..." optional)
	$(if $(TASKS),,$(error Set TASKS to the frozen task names))
	$(if $(HOST_ID),,$(error Set HOST_ID to a neutral label for this machine))
	uv run --package agentwatch-agent python -m agentwatch_agent optimization-plan $(foreach task,$(TASKS),--task $(task)) --host-id $(HOST_ID) $(OPTIMIZATION_ARGS)

optimization-run: ## Derive the schedule, then run an optimization experiment's batches in order (EXPERIMENT=dir with manifest.json, HOST_ID=label, OPTIMIZATION_ARGS optional; resumes at the first unrecorded slot)
	$(if $(EXPERIMENT),,$(error Set EXPERIMENT to an optimization experiment directory))
	$(if $(HOST_ID),,$(error Set HOST_ID to the label the manifest's hardware block names))
	$(DATA).optimization_comparison schedule --manifest "$(EXPERIMENT)/manifest.json" --contract $(OPTIMIZATION_CONTRACT) > "$(EXPERIMENT)/schedule.json.tmp" && mv "$(EXPERIMENT)/schedule.json.tmp" "$(EXPERIMENT)/schedule.json"
	uv run --package agentwatch-agent python -m agentwatch_agent optimization-run "$(EXPERIMENT)" --host-id $(HOST_ID) $(OPTIMIZATION_ARGS)

compare-optimization: ## Validate an optimization experiment's batches and write its paired comparison record (EXPERIMENT=dir; an invalid manifest exits 1)
	$(if $(EXPERIMENT),,$(error Set EXPERIMENT to an optimization experiment directory))
	$(DATA).optimization_comparison compare "$(EXPERIMENT)" --contract $(OPTIMIZATION_CONTRACT)

optimization-gates: ## Judge an optimization experiment against the contract's gates and write gates.json (EXPERIMENT=dir; OVERHEAD_VERDICT and ADMISSION_VERDICT, overhead-verdict.json files, optional)
	$(if $(EXPERIMENT),,$(error Set EXPERIMENT to an optimization experiment directory))
	$(DATA).optimization_gates "$(EXPERIMENT)" --contract $(OPTIMIZATION_CONTRACT) $(if $(OVERHEAD_VERDICT),--overhead-verdict "$(OVERHEAD_VERDICT)") $(if $(ADMISSION_VERDICT),--admission-verdict "$(ADMISSION_VERDICT)")

overhead-verdict: ## Judge one host's saved overhead, sampling-overhead or admission-overhead attempts against the contract's instrumentation or admission overhead budget (ATTEMPTS="a.json b.json" HOST_LABEL=name ACCEPTANCE_PROTOCOL=the protocol they were measured under; deviated attempts or paths with spaces: run the module directly)
	$(if $(ATTEMPTS),,$(error Set ATTEMPTS to overhead.json or sampling-overhead.json files))
	$(if $(HOST_LABEL),,$(error Set HOST_LABEL to a short name for the host the attempts were measured on))
	$(if $(ACCEPTANCE_PROTOCOL),,$(error Set ACCEPTANCE_PROTOCOL to the acceptance protocol the attempts were measured under: instrumentation-overhead-acceptance-v1 or -v2))
	$(DATA).overhead_verdict $(ATTEMPTS) --contract $(OPTIMIZATION_CONTRACT) --host-label "$(HOST_LABEL)" --acceptance-protocol "$(ACCEPTANCE_PROTOCOL)"

RULE_BASELINE_OUTPUT ?= .data/rule-baseline

rule-baseline: ## Evaluate rules-v1 on a frozen split against the evaluation contract (SPLIT=split file; a blocked split exits 1)
	@test -n "$(SPLIT)" || { echo "Set SPLIT to a frozen split file: make rule-baseline SPLIT=<split.json>" >&2; exit 2; }
	uv run --package agentwatch-model python -m agentwatch_model.rule_baseline --split "$(SPLIT)" --contract $(EVALUATION_CONTRACT) --frozen-schema $(VALIDATION_SCHEMA) --output $(RULE_BASELINE_OUTPUT)

CANDIDATES_OUTPUT ?= .data/candidates

train-candidates: ## Train LightGBM candidates on a frozen split, compare with rules-v1, and track the run in MLflow (SPLIT=split file; blocked or failed runs exit 1)
	@test -n "$(SPLIT)" || { echo "Set SPLIT to a frozen split file: make train-candidates SPLIT=<split.json>" >&2; exit 2; }
	uv run --package agentwatch-model python -m agentwatch_model.train_candidates --split "$(SPLIT)" --contract $(EVALUATION_CONTRACT) --frozen-schema $(VALIDATION_SCHEMA) --output $(CANDIDATES_OUTPUT)

TUNING_OUTPUT ?= .data/tuning

tune-candidates: ## Tune the LightGBM candidates on the validation split only (never test) and propose training-v2 (SPLIT=split file)
	@test -n "$(SPLIT)" || { echo "Set SPLIT to a frozen split file: make tune-candidates SPLIT=<split.json>" >&2; exit 2; }
	uv run --package agentwatch-model python -m agentwatch_model.tune_candidates --split "$(SPLIT)" --contract $(EVALUATION_CONTRACT) --frozen-schema $(VALIDATION_SCHEMA) --output $(TUNING_OUTPUT)

ANALYSIS_OUTPUT ?= .data/analysis
ANALYSIS_CANDIDATES ?= selected=$(CANDIDATES_OUTPUT)
ANALYSIS_EXPLAIN ?= selected

model-analysis: ## Draw confusion matrices, a model comparison, SHAP importance and tuning sensitivity for evaluated candidates; reads results, trains nothing (SPLIT=split file)
	@test -n "$(SPLIT)" || { echo "Set SPLIT to the split the candidates used: make model-analysis SPLIT=<split.json>" >&2; exit 2; }
	uv run --package agentwatch-model python -m agentwatch_model.model_analysis --split "$(SPLIT)" --candidates $(ANALYSIS_CANDIDATES) --explain $(ANALYSIS_EXPLAIN) $(if $(wildcard $(TUNING_OUTPUT)/report.json),--tuning-report $(TUNING_OUTPUT)/report.json) --contract $(EVALUATION_CONTRACT) --frozen-schema $(VALIDATION_SCHEMA) --output $(ANALYSIS_OUTPUT)

BIAS_OUTPUT ?= .data/bias

bias-check: ## Check the packaged training settings for slice disparities on validation and test, with a condition-weighted mitigation decided on validation (SPLIT=split file)
	@test -n "$(SPLIT)" || { echo "Set SPLIT to a frozen split file: make bias-check SPLIT=<split.json>" >&2; exit 2; }
	uv run --package agentwatch-model python -m agentwatch_model.bias_check --split "$(SPLIT)" --contract $(EVALUATION_CONTRACT) --frozen-schema $(VALIDATION_SCHEMA) --output $(BIAS_OUTPUT)

REFERENCE_OUTPUT ?= .data/reference

reference-stats: ## Build the training reference bins that drift monitoring compares live data against (SPLIT=the split train-candidates used)
	@test -n "$(SPLIT)" || { echo "Set SPLIT to the split train-candidates used: make reference-stats SPLIT=<split.json>" >&2; exit 2; }
	uv run --package agentwatch-model python -m agentwatch_model.reference_stats --split "$(SPLIT)" --candidates $(CANDIDATES_OUTPUT) --contract $(EVALUATION_CONTRACT) --frozen-schema $(VALIDATION_SCHEMA) --output $(REFERENCE_OUTPUT)

REGISTRY_OUTPUT ?= .data/registry
MODEL_PIPELINE_IMAGE ?= agentwatch-model-pipeline

register-model: ## Push the evaluated model to the registry (MLflow's local registry stands in for GCP); champion moves only under registry.toml's rule
	uv run --package agentwatch-model python -m agentwatch_model.register_model --candidates $(CANDIDATES_OUTPUT) --calibrated $(CALIBRATION_OUTPUT) $(if $(NO_BIAS_REPORT),--no-bias-report,--bias-report $(BIAS_OUTPUT)/report.json) --output $(REGISTRY_OUTPUT)

COMPARISON_OUTPUT ?= .data/model-comparison

compare-models: ## Score saved pairs on one frozen split's test rows and check the candidate against each reference's [promotion] regression limits (SPLIT=split file, CANDIDATE=pair folder, REFERENCES="<pair folders>"; a regression exits 1; a folder name with spaces: run the module directly)
	@test -n "$(SPLIT)" -a -n "$(CANDIDATE)" || { echo "Set SPLIT and CANDIDATE: make compare-models SPLIT=<split.json> CANDIDATE=<pair folder> REFERENCES=\"<pair folders>\"" >&2; exit 2; }
	uv run --package agentwatch-model python -m agentwatch_model.compare_models --split "$(SPLIT)" --candidate "$(CANDIDATE)" $(foreach reference,$(REFERENCES),--reference "$(reference)") --contract "$(EVALUATION_CONTRACT)" --frozen-schema "$(VALIDATION_SCHEMA)" --output "$(COMPARISON_OUTPUT)"

rollback-model: ## Point the registry's champion back at the version it replaced
	uv run --package agentwatch-model python -m agentwatch_model.register_model --rollback

model-pipeline-image: ## Build the model pipeline image (pull, split, train, calibrate, bias check, figures, registry push)
	docker build -f pipelines/model/Dockerfile -t $(MODEL_PIPELINE_IMAGE) .

model-pipeline-run: ## Run the model pipeline image; outputs and MLflow land in .data/model-pipeline/
	mkdir -p "$(CURDIR)/.data/model-pipeline"
	docker run --rm -v "$(CURDIR)/.data/model-pipeline:/agentwatch/.data" $(MODEL_PIPELINE_IMAGE)

CALIBRATION_OUTPUT ?= .data/calibration

# Evidence for the overhead and latency gates (docs/evaluation-contract.md): OVERHEAD_VERDICTS is a
# space-separated list of overhead-verdict.json files the overhead-evidence.toml declaration accepts;
# it is split on spaces, so give relative paths without spaces (for other paths, run the module with
# --overhead-verdict). OVERHEAD_EVIDENCE is the declaration, which must be for EVALUATION_CONTRACT
# (overhead-evidence-v5.toml for evaluation-contract-v5.toml). LATENCY_REPORT and LATENCY_SHA256
# name an attribution-latency report of the calibrated pair; each is passed only when set, so
# giving one without the other exits 2.
OVERHEAD_EVIDENCE ?= pipelines/model/overhead-evidence.toml
OVERHEAD_VERDICTS ?=
LATENCY_REPORT ?=
LATENCY_SHA256 ?=

calibrate: ## Calibrate the trained candidates on validation and score abstention on test (SPLIT=the split train-candidates used; blocked runs exit 1)
	@test -n "$(SPLIT)" || { echo "Set SPLIT to the split train-candidates used: make calibrate SPLIT=<split.json>" >&2; exit 2; }
	uv run --package agentwatch-model python -m agentwatch_model.calibrate --split "$(SPLIT)" --candidates $(CANDIDATES_OUTPUT) --contract $(EVALUATION_CONTRACT) --frozen-schema $(VALIDATION_SCHEMA) --output $(CALIBRATION_OUTPUT) --overhead-evidence $(OVERHEAD_EVIDENCE) $(foreach verdict,$(OVERHEAD_VERDICTS),--overhead-verdict "$(verdict)") $(if $(LATENCY_REPORT),--attribution-latency-report "$(LATENCY_REPORT)") $(if $(LATENCY_SHA256),--attribution-latency-sha256 "$(LATENCY_SHA256)")

HELD_OUT_SCORES_OUTPUT ?= .data/a06-scoring/scores
SWEEP_ROOT ?= data/held-out/a06-20261111/capacity-sweeps

score-held-out: ## Score rules-v1 and the frozen M03/M04 classifier on held-out sweep truths (TRUTH="<truth dirs>", SPLIT=...)
	@test -n "$(TRUTH)" || { echo 'Set TRUTH to one or more sweep-truth-v2 folders: make score-held-out TRUTH="<truth dir> ..." SPLIT=<split file>' >&2; exit 2; }
	@test -n "$(SPLIT)" || { echo 'Set SPLIT to the frozen split file: make score-held-out TRUTH="<truth dir> ..." SPLIT=<split file>' >&2; exit 2; }
	uv run --package agentwatch-model python -m agentwatch_model.score_held_out --truth $(TRUTH) --sweep-root "$(SWEEP_ROOT)" --split "$(SPLIT)" --contract $(EVALUATION_CONTRACT) --frozen-schema $(VALIDATION_SCHEMA) --candidates $(CANDIDATES_OUTPUT) --calibrated $(CALIBRATION_OUTPUT) --output $(HELD_OUT_SCORES_OUTPUT)

HELD_OUT_FEATURES_OUTPUT ?= .data/a06-scoring/feature-availability

held-out-feature-availability: ## Compare the frozen classifier's feature availability on train and held-out sweep rows, descriptive only (TRUTH="<truth dirs>", SPLIT=...)
	@test -n "$(TRUTH)" || { echo 'Set TRUTH to one or more sweep-truth-v2 folders: make held-out-feature-availability TRUTH="<truth dir> ..." SPLIT=<split file>' >&2; exit 2; }
	@test -n "$(SPLIT)" || { echo 'Set SPLIT to the frozen split file: make held-out-feature-availability TRUTH="<truth dir> ..." SPLIT=<split file>' >&2; exit 2; }
	uv run --package agentwatch-model python -m agentwatch_model.feature_availability --truth $(TRUTH) --sweep-root "$(SWEEP_ROOT)" --split "$(SPLIT)" --contract $(EVALUATION_CONTRACT) --frozen-schema $(VALIDATION_SCHEMA) --candidates $(CANDIDATES_OUTPUT) --calibrated $(CALIBRATION_OUTPUT) --output $(HELD_OUT_FEATURES_OUTPUT)

measure-attribution-latency: ## Time step completion to visible attribution on a synthetic workload through a running worker: auth mode open (make dev-worker) or, in required mode, AGENTWATCH_API_KEY set to the worker's service token (BASE_URL, STEPS, POLL_INTERVAL_SECONDS, STEP_DURATION_SECONDS, VISIBLE_TIMEOUT_SECONDS, OUTPUT optional)
	uv run --package agentwatch-worker python -m agentwatch_worker.attribution_latency --base-url "$(or $(BASE_URL),http://127.0.0.1:8090)" --steps "$(or $(STEPS),50)" --poll-interval-seconds "$(or $(POLL_INTERVAL_SECONDS),2.0)" --step-duration-seconds "$(or $(STEP_DURATION_SECONDS),0.2)" --visible-timeout-seconds "$(or $(VISIBLE_TIMEOUT_SECONDS),30)" --output "$(or $(OUTPUT),.data/attribution-latency/report.json)"

freeze-dataset-schema: ## Regenerate the frozen TFDV schema from the newest release; review the diff in a PR
	release=$$($(LATEST_RELEASE)) && uv run --project pipelines/validation python -m agentwatch_validation freeze-schema --release "$$release" --schema $(VALIDATION_SCHEMA)

DVC_STATUS = .dvc/tmp/version-dataset-status.json

version-dataset: ## Verify the stores (intact, reproducible, append-only), then snapshot both with DVC; commit the updated data/*.dvc files
	mkdir -p .dvc/tmp && $(DVC) data status --granular --unchanged --json > $(DVC_STATUS)
	$(DATA).integrity --evidence $(DATASET_EVIDENCE) --datasets $(DATASET_OUTPUT) --dvc-status $(DVC_STATUS)
	$(DVC) add $(DATASET_EVIDENCE) $(DATASET_OUTPUT)

retire-release: ## Remove a release that was never versioned, with its reports, gate attempts, and splits (RELEASE=<name>; refused if DVC holds any of it)
	$(if $(RELEASE),,$(error Set RELEASE to the release to remove, for example RELEASE=steps-v1.2+0123456789ab))
	mkdir -p .dvc/tmp && $(DVC) data status --granular --unchanged --json > $(DVC_STATUS)
	$(DATA).retire --datasets $(DATASET_OUTPUT) --dvc-status $(DVC_STATUS) $(RELEASE)

# Pulls use the bucket's public HTTPS address, so they need no Google login; pushes go to the
# default gs:// remote and need write access (gcloud auth application-default login).
DVC_PULL_REMOTE ?= public

push-dataset: ## Upload versioned evidence and datasets to the team bucket (needs write access; see docs/data-card.md)
	$(DVC) push

# Held-out test evidence (data/held-out/) is never pulled by default, so it cannot end up next to
# the training stores by accident; name it in TARGET to download it.
pull-dataset: ## Download the evidence and datasets versioned at this commit, no login needed (TARGET="<paths>" for others, e.g. data/held-out/a06-20261111)
	$(DVC) pull --remote $(DVC_PULL_REMOTE) $(or $(TARGET),$(DATASET_EVIDENCE) $(DATASET_OUTPUT))

fetch-dataset: ## Fetch every committed version's data into the DVC cache (before merging branches that both versioned data)
	$(DVC) fetch --all-commits

dataset-merge-driver: ## Once per clone: let git merge concurrent data/*.dvc versions as the union of their files
	git config merge.dvc.name "DVC merge driver for the append-only data stores"
	git config merge.dvc.driver "$(DVC) git-hook merge-driver --ancestor %O --our %A --their %B"

dataset-status: ## Show changes not yet versioned, and (with a remote configured) versioned data not yet uploaded
	$(DVC) status
	$(DVC) status --cloud --remote $(DVC_PULL_REMOTE)

# The Airflow DAG runs the dataset targets above in order. Airflow has its own environment, and
# its home (metadata database, task logs) is local scratch output under .data/. Run from the
# repository root; $(CURDIR) keeps paths that contain spaces intact.
AIRFLOW_HOME ?= $(CURDIR)/.data/airflow
AIRFLOW = AIRFLOW_HOME="$(AIRFLOW_HOME)" AIRFLOW__CORE__DAGS_FOLDER="$(CURDIR)/pipelines/orchestration/dags" AIRFLOW__CORE__LOAD_EXAMPLES=False uv run --project pipelines/orchestration --frozen airflow
PIPELINE_RUN_DIRS ?=
comma := ,
space := $(subst ,, )
PIPELINE_RUN_DIRS_JSON = [$(subst $(space),$(comma),$(foreach dir,$(PIPELINE_RUN_DIRS),"$(dir)"))]

# Run from the repository root (as make does by default): the cd paths are relative to it.
requirements: ## Export pinned requirements.txt files from the uv lockfiles, for pip users (CI checks they match)
	uv export --frozen --package agentwatch-data --no-dev --no-hashes --quiet -o requirements.txt
	cd pipelines/validation && uv export --frozen --no-dev --no-hashes --quiet -o requirements.txt
	cd pipelines/versioning && uv export --frozen --no-dev --no-hashes --quiet -o requirements.txt
	cd pipelines/orchestration && uv export --frozen --no-dev --no-hashes --quiet -o requirements.txt

sdk-wheel: ## Build the Python SDK wheel and manifest.json into dist/sdk (SDK_WHEEL_DIR=<dir> optional; see docs/enterprise-accounts.md)
	@command -v uv >/dev/null || { echo "uv is required to build the SDK wheel: https://docs.astral.sh/uv/" >&2; exit 1; }
	uv run --no-project python scripts/build_sdk_wheel.py $(if $(SDK_WHEEL_DIR),--output "$(SDK_WHEEL_DIR)")

pipeline-setup: ## Prepare every stage environment once and warm TensorFlow, so the first DAG run does not pay for it
	uv sync --frozen --all-packages --compile-bytecode
	uv sync --project pipelines/validation --frozen --compile-bytecode
	uv sync --project pipelines/versioning --frozen --compile-bytecode
	uv sync --project pipelines/orchestration --frozen --compile-bytecode
	uv run --project pipelines/validation --frozen python -c "import tensorflow_data_validation"

pipeline-run: ## Run the whole Airflow dataset DAG once, without a scheduler (PIPELINE_RUN_DIRS=".data/coding-demo ..." to add runs first)
	$(if $(findstring ",$(PIPELINE_RUN_DIRS))$(findstring ',$(PIPELINE_RUN_DIRS)),$(error PIPELINE_RUN_DIRS paths cannot contain quotes; trigger the DAG with its run_dirs parameter instead))
	$(AIRFLOW) db migrate
	$(AIRFLOW) dags test agentwatch_dataset -c '{"run_dirs": $(PIPELINE_RUN_DIRS_JSON)}'

pipeline-ui: ## Start Airflow locally (UI on http://localhost:8080; the login is printed and saved under AIRFLOW_HOME)
	$(AIRFLOW) standalone

# Make variables rather than shell defaults: Windows make may run recipes through cmd.exe.
AGENTWATCH_LLM_MODEL ?= qwen3:1.7b
OLLAMA_HOST_PORT ?= 11434
OLLAMA_URL ?= http://127.0.0.1:$(OLLAMA_HOST_PORT)
export AGENTWATCH_LLM_MODEL OLLAMA_HOST_PORT OLLAMA_URL
LLM_COMPOSE = docker compose -f deploy/compose/compose.yaml $(if $(filter 1,$(AGENTWATCH_LLM_GPU)),-f deploy/compose/compose.gpu.yaml)

llm-up: ## Start Docker Ollama (AGENTWATCH_LLM_GPU=1 for NVIDIA, OLLAMA_HOST_PORT to move it) and pull the model
	$(if $(filter-out 0 1,$(AGENTWATCH_LLM_GPU)),$(error AGENTWATCH_LLM_GPU must be 0 or 1 (got '$(AGENTWATCH_LLM_GPU)')))
	$(LLM_COMPOSE) --profile llm up -d --wait ollama
	$(LLM_COMPOSE) exec -T ollama ollama pull $(AGENTWATCH_LLM_MODEL)

llm-down: ## Stop the local LLM while retaining downloaded models
	docker compose -f deploy/compose/compose.yaml stop ollama

vllm-up: ## Start GPU vLLM and its trace collector (stop Ollama first: 8 GB fits one); the first start downloads ~4 GB
	docker compose -f deploy/compose/compose.yaml --profile vllm up -d --wait otel-collector vllm

vllm-down: ## Stop vLLM and its trace collector, keeping downloaded weights and compile caches
	docker compose -f deploy/compose/compose.yaml stop vllm otel-collector

dcgm-up: ## Start dcgm-exporter on 127.0.0.1:9400 (NVIDIA GPU); runs sample it with --dcgm-url
	docker compose -f deploy/compose/compose.yaml --profile dcgm up -d dcgm-exporter

dcgm-down: ## Stop dcgm-exporter
	docker compose -f deploy/compose/compose.yaml stop dcgm-exporter

cgroup-reader-up: ## Start the model server cgroup reader on 127.0.0.1:18090; runs read it with --model-server-cgroup-reader
	docker compose -f deploy/compose/compose.yaml --profile cgroup-reader up -d model-server-cgroup-reader

cgroup-reader-down: ## Stop the model server cgroup reader
	docker compose -f deploy/compose/compose.yaml stop model-server-cgroup-reader

gpm-exporter: ## On Windows: write NVML GPM windows to .data/gpm/gpm.prom for WSL runs (--gpm-file); Ctrl-C stops
	uv run --package agentwatch-worker python -m agentwatch_worker.gpm_exporter --output .data/gpm/gpm.prom

AGENT_TASK ?= fix-mean-empty

agent-tasks: ## List the instrumented agent's fixed tasks
	uv run --package agentwatch-agent python -m agentwatch_agent tasks

agent-run: ## Run one fixed task with the real model, reporting live steps (AGENT_TASK=name)
	uv run --package agentwatch-agent python -m agentwatch_agent run --task $(AGENT_TASK)

agent-batch: ## Run tasks concurrently under the active concurrency policy (AGENT_TASK=name, REPEAT=copies)
	uv run --package agentwatch-agent python -m agentwatch_agent batch --task $(AGENT_TASK) --repeat $(or $(REPEAT),2)

agent-resend: ## Resend a run journal after a live API outage (JOURNAL=path)
	uv run --package agentwatch-agent python -m agentwatch_agent resend $(JOURNAL)

agent-overhead: ## Measure agent instrumentation overhead (live API must be running)
	uv run --package agentwatch-agent python -m agentwatch_agent overhead

agent-admission-overhead: ## Measure what policy admission adds to a real model request, limits unchanged (live API must be running; ADMISSION_ARGS="--model-backend vllm" optional)
	uv run --package agentwatch-agent python -m agentwatch_agent admission-overhead $(ADMISSION_ARGS)

agent-experiment: ## Replay a task cleanly and under bounded CPU/inference/retrieval/mixed contention (AGENT_TASK=name, SOURCE=run dir to replay)
	uv run --package agentwatch-agent python -m agentwatch_agent experiment --task $(AGENT_TASK) $(if $(SOURCE),--source "$(SOURCE)")

agent-capacity-sweep: ## Ramp concurrent replays on the running vLLM configuration (CONFIG=cfg-default|cfg-hardware, SOURCES="dir1 dir2", START_ATTEMPTS="0.8:failed: reason;0.75:started" optional)
	@test -n "$(CONFIG)" && test -n "$(SOURCES)" || { echo 'usage: make agent-capacity-sweep CONFIG=cfg-default|cfg-hardware SOURCES="<mean run dir> <median run dir>"' >&2; exit 2; }
	@set -f; attempts='$(START_ATTEMPTS)'; set --; IFS=';'; \
	for attempt in $$attempts; do set -- "$$@" --start-attempt "$$attempt"; done; unset IFS; \
	uv run --package agentwatch-agent python -m agentwatch_agent capacity-sweep --configuration $(CONFIG) $(foreach source,$(SOURCES),--source "$(source)") "$$@"

agent-capacity-sweep-steps: ## Record each scored step of a held-out capacity sweep with its measurements, unjudged (SWEEP=sweep folder, OUTPUT=dir optional)
	@test -n "$(SWEEP)" || { echo 'usage: make agent-capacity-sweep-steps SWEEP=<capacity-sweep folder> [OUTPUT=<dir>]' >&2; exit 2; }
	uv run --package agentwatch-agent python -m agentwatch_agent capacity-sweep-steps "$(SWEEP)" $(if $(OUTPUT),--output "$(OUTPUT)")

SANDBOX_IMAGE = $$(uv run --package agentwatch-sandbox python -c "from agentwatch_sandbox.container import SANDBOX_IMAGE; print(SANDBOX_IMAGE)")

sandbox-image: ## Pull the digest-pinned image the isolated test runner uses (3 attempts)
	@image="$(SANDBOX_IMAGE)"; for attempt in 1 2 3; do \
		docker pull "$$image" && exit 0; \
		echo "docker pull failed (attempt $$attempt of 3)" >&2; \
		[ "$$attempt" -lt 3 ] && sleep 10; \
	done; exit 1

sandbox-verify: ## Verify container isolation boundaries and cleanup (needs Docker)
	AGENTWATCH_TEST_DOCKER=1 uv run pytest services/sandbox/tests/test_container.py

sandbox-sweep: ## Remove sandbox containers left by a killed runner (past their deadline label)
	uv run --package agentwatch-sandbox python -c "from agentwatch_sandbox.container import remove_orphaned_sandboxes as r; print('\n'.join(r()) or 'none')"

infra-up: ## Start the AgentWatch PostgreSQL service
	docker compose -f deploy/compose/compose.yaml up -d

infra-down: ## Stop local infrastructure
	docker compose -f deploy/compose/compose.yaml down

format: ## Format all supported languages
	pnpm -r exec prettier --write .
	uv run ruff format .
	@if command -v go >/dev/null; then gofmt -w apps/control-plane apps/cli; else echo "go not installed; skipped gofmt"; fi

lint: ## Run linters
	pnpm -r lint
	uv run ruff check .
	@if command -v go >/dev/null; then go vet ./apps/control-plane/... ./apps/cli/...; else echo "go not installed; skipped go vet"; fi

typecheck: ## Run static type checks
	pnpm -r typecheck

test: ## Run unit tests
	pnpm -r test
	uv run pytest
	@if command -v go >/dev/null; then go test ./apps/control-plane/... ./apps/cli/...; else echo "go not installed; skipped Go tests"; fi

check: lint typecheck test ## Run all repository checks
