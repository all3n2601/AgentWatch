#!/usr/bin/env bash
# The model pipeline end to end, in the image or in any Linux checkout with uv, make and libgomp.
# Every step is a repository make target; the first failure stops the run.
set -euo pipefail

RELEASE=data/datasets/steps-v1.4+0281b301593d
SPLIT=data/datasets/splits/steps-v1.4+0281b301593d/split-v5+c98bdd1fd1b1.json
# The evaluated split-v5 of dataset v4 (docs/data-card.md); the rebuilt file must be
# byte-identical. The model's 18 inputs include step-features-v2's counter features, which only
# steps-v1.4 releases hold, so the pipeline trains on dataset v4 under eval-contract-v5.
EXPECTED_SPLIT_SHA256=5d8287dce28c66b183e37edfa4b27f43a2eff14c6de9ca195e2a8c82fc04a5e2
# The pipeline now trains step-features-v3's 20 inputs by default (ADR 0022); that model was
# trained on step-features-v2's 18, so every step names them. Until a steps-v1.5 release and its
# split-v7 exist, this script keeps reproducing the evaluated model.
export AGENTWATCH_MODEL_FEATURE_VERSION=step-features-v2
# split-v5 and the evaluated model were made under eval-contract-v5, kept beside the live
# eval-contract-v7 (ADR 0021, ADR 0022); every step passes it, so the pipeline keeps reproducing
# that model until a split-v7 dataset exists. Its overhead declaration is the kept v5 one.
CONTRACT=pipelines/model/evaluation-contract-v5.toml
OVERHEAD_EVIDENCE=pipelines/model/overhead-evidence-v5.toml
SCHEMA=pipelines/validation/schema/steps-v1.4.pbtxt

step() { printf '\n== %s\n' "$1"; }

step "Pull dataset v4 from the public DVC remote (no login)"
make pull-dataset TARGET=data/datasets

step "Rebuild split-v5 and check it is the evaluated split"
uv run --frozen --package agentwatch-data python -m agentwatch_data.splits --release "$RELEASE" --contract "$CONTRACT" --frozen-schema "$SCHEMA"
echo "$EXPECTED_SPLIT_SHA256  $SPLIT" | sha256sum --check --strict

step "Train and evaluate on test"
make train-candidates SPLIT="$SPLIT" EVALUATION_CONTRACT="$CONTRACT" VALIDATION_SCHEMA="$SCHEMA"

step "Calibrate on validation, score on test"
make calibrate SPLIT="$SPLIT" EVALUATION_CONTRACT="$CONTRACT" VALIDATION_SCHEMA="$SCHEMA" OVERHEAD_EVIDENCE="$OVERHEAD_EVIDENCE"

step "Bias check"
make bias-check SPLIT="$SPLIT" EVALUATION_CONTRACT="$CONTRACT" VALIDATION_SCHEMA="$SCHEMA"

step "Training reference for drift monitoring"
make reference-stats SPLIT="$SPLIT" EVALUATION_CONTRACT="$CONTRACT" VALIDATION_SCHEMA="$SCHEMA"

step "Figures"
make model-analysis SPLIT="$SPLIT" EVALUATION_CONTRACT="$CONTRACT" VALIDATION_SCHEMA="$SCHEMA"

step "Push to the model registry"
make register-model
