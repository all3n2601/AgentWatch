"""Model inputs: the features of each served feature version, encoded identically for training
and serving.

A missing reading is passed to LightGBM as NaN and never imputed, so it stays distinct from a
measured zero. This module imports no training or dataset code, so a server reproduces exactly
what training fed the models.
"""

import math
from collections.abc import Mapping, Sequence

import numpy as np

from agentwatch_attribution.classes import is_number

# Order of the "Inputs" table in docs/model-serving-contract.md. The 18 inputs of pairs trained
# on steps-v1.4 (step-features-v2): since steps-v1.4 the last four are the step-features-v2
# counter features (ADR 0020). A pair trained on the earlier 14 is refused at load.
MODEL_INPUTS_V2 = (
    "queue_seconds",
    "execution_seconds",
    "duration_seconds",
    "cpu_seconds",
    "queue_fraction",
    "workload_iterations",
    "tests_per_step",
    "worker_capacity",
    "cpu_pressure_max_avg10",
    "cpu_pressure_available",
    "cgroup_throttled_usec_delta",
    "cgroup_available",
    "telemetry_sample_count",
    "telemetry_coverage",
    "cpu_psi_stall_fraction",
    "cgroup_psi_stall_fraction",
    "cgroup_cpu_usage_rate",
    "cpu_window_seconds",
)
# The 20 inputs of pairs trained on steps-v1.5 (step-features-v3, ADR 0022): the 18 above, then
# the model server's cgroup CPU stall over each model call's edge readings.
MODEL_INPUTS_V3 = (
    *MODEL_INPUTS_V2,
    "model_server_psi_stall_fraction",
    "model_server_psi_full_stall_fraction",
)
# What the model pipeline trains on now. A drift test in the model package asserts it equals the
# current dataset schema's feature columns.
MODEL_INPUTS = MODEL_INPUTS_V3
# The feature version whose live rows feed each served input list; a pair's preprocessing.json
# `features` must equal one of these lists exactly, which fixes the rows the worker computes.
INPUTS_BY_FEATURE_VERSION = {
    "step-features-v2": MODEL_INPUTS_V2,
    "step-features-v3": MODEL_INPUTS_V3,
}


class FeatureError(ValueError):
    """A row whose features cannot be encoded as recorded."""


def encode(value: object, name: str, index: int) -> float:
    if value is None:
        return math.nan
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if is_number(value):
        return float(value)
    raise FeatureError(f"Row {index} feature {name} is not a finite number: {value!r}")


def feature_version_of(inputs: Sequence[str]) -> str | None:
    """The feature version whose input list `inputs` is exactly, or None."""
    for version, names in INPUTS_BY_FEATURE_VERSION.items():
        if list(inputs) == list(names):
            return version
    return None


def feature_matrix(
    rows: Sequence[Mapping[str, object]], inputs: Sequence[str] = MODEL_INPUTS
) -> np.ndarray:
    """One float64 row per step, columns in `inputs` order (MODEL_INPUTS unless given).

    Training uses the pipeline's selected inputs. Serving passes the loaded pair's own inputs
    (an 18-input step-features-v2 pair or a 20-input step-features-v3 pair), and the model
    pipeline's scoring of a pair frozen under an earlier feature definition passes that
    definition's inputs.
    """
    matrix = np.empty((len(rows), len(inputs)), dtype=np.float64)
    for index, row in enumerate(rows):
        missing = [name for name in inputs if name not in row]
        if missing:
            raise FeatureError(f"Row {index} is missing feature {', '.join(missing)}")
        matrix[index] = [encode(row[name], name, index) for name in inputs]
    return matrix
