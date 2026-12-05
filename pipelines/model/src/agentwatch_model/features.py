"""Model inputs: the schema's feature columns, encoded identically for training and serving.

The encoding lives in agentwatch_attribution.inputs so serving reproduces it exactly.

Only columns the schema marks as features are inputs, so labels, rule output and lineage can
never leak into a model. A missing reading is passed to LightGBM as NaN and never imputed, so
it stays distinct from a measured zero.
"""

import os
from collections.abc import Mapping, Sequence

import numpy as np
from agentwatch_attribution.inputs import (
    INPUTS_BY_FEATURE_VERSION,
    MODEL_INPUTS,
    FeatureError,
    encode,
    feature_version_of,
)
from agentwatch_attribution.inputs import feature_matrix as inputs_matrix

# Which served feature version the pipeline trains and scores: the current inputs
# (step-features-v3, 20, ADR 0022) unless the operator names an earlier version to reproduce a
# model trained on it, as run_pipeline.sh does for the evaluated split-v5 model
# (step-features-v2, 18 inputs). A release must hold every input of the version named.
FEATURE_VERSION_VARIABLE = "AGENTWATCH_MODEL_FEATURE_VERSION"


def selected_inputs(environ: Mapping[str, str] = os.environ) -> tuple[str, ...]:
    """The input list the environment selects; ValueError for an unknown feature version."""
    version = environ.get(FEATURE_VERSION_VARIABLE) or feature_version_of(MODEL_INPUTS)
    if version not in INPUTS_BY_FEATURE_VERSION:
        raise ValueError(
            f"{FEATURE_VERSION_VARIABLE}={version!r} is not one of {list(INPUTS_BY_FEATURE_VERSION)}"
        )
    return INPUTS_BY_FEATURE_VERSION[version]


FEATURES = selected_inputs()
FEATURE_VERSION = feature_version_of(FEATURES)
MISSING_VALUES = "NaN passed to LightGBM, which routes it natively; never imputed"
BOOLEANS = "true is 1.0, false is 0.0"

__all__ = [
    "BOOLEANS",
    "FEATURES",
    "FEATURE_VERSION",
    "MISSING_VALUES",
    "FeatureError",
    "encode",
    "feature_matrix",
    "preprocessing_contract",
]


def feature_matrix(rows: Sequence[Mapping[str, object]]) -> np.ndarray:
    """One float64 row per step, columns in FEATURES order."""
    return inputs_matrix(rows, FEATURES)


def preprocessing_contract(
    class_order: tuple[str, ...], training_version: str, lineage: dict
) -> dict:
    """What serving must reproduce to feed the trained models the same inputs."""
    return {
        "features": list(FEATURES),
        "missing_values": MISSING_VALUES,
        "booleans": BOOLEANS,
        "class_order": list(class_order),
        "training_version": training_version,
        **lineage,
    }
