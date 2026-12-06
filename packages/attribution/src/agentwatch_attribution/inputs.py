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
# The 57 inputs of pairs trained on steps-v1.7 (step-features-v5, ADR 0025): the 20 above, then
# each step's own model-call, test-run and retrieval timings (ADR 0024) and its run's GPU, host
# PSI and earlier-step context, in the order of the 2026-12-06 study's `ALL_noC` family.
MODEL_INPUTS_V5 = (
    *MODEL_INPUTS_V3,
    "model_output_seconds_per_token",
    "model_prompt_seconds_per_token",
    "model_server_load_seconds",
    "model_server_unattributed_seconds",
    "model_client_outside_server_seconds",
    "model_time_to_first_output_seconds",
    "model_first_output_to_last_chunk_seconds",
    "model_request_offset_seconds",
    "model_output_tokens",
    "model_prompt_tokens",
    "model_runner_overhead_seconds",
    "gpu_utilization_mean_percent",
    "gpu_utilization_max_percent",
    "gpu_sm_clock_mean_mhz",
    "gpu_power_mean_watts",
    "gpu_memory_utilization_mean_percent",
    "previous_step_gap_seconds",
    "test_subprocess_wall_seconds",
    "test_startup_seconds",
    "test_cpu_seconds_per_wall_second",
    "test_outside_subprocess_seconds",
    "retrieval_service_wall_seconds",
    "retrieval_service_cpu_seconds",
    "retrieval_cpu_seconds_per_wall_second",
    "retrieval_outside_service_seconds",
    "host_psi_stall_fraction_before_start",
    "host_psi_peak_stall_fraction",
    "host_psi_avg10_before_start",
    "host_psi_avg10_max",
    "host_psi_avg10_change_since_run_start",
    "model_output_seconds_per_token_to_run_median",
    "model_prompt_seconds_per_token_to_run_median",
    "model_client_outside_server_seconds_to_run_median",
    "model_server_unattributed_seconds_to_run_median",
    "model_server_load_seconds_to_run_median",
    "test_subprocess_wall_seconds_to_run_median",
    "execution_seconds_to_run_median",
)
# What the model pipeline trains on now. A drift test in the model package asserts it equals the
# current dataset schema's feature columns. step-features-v5's 57 are opt-in
# (AGENTWATCH_MODEL_FEATURE_VERSION) until an evaluation contract pinning steps-v1.7 is accepted.
MODEL_INPUTS = MODEL_INPUTS_V3
# The feature version whose live rows feed each served input list; a pair's preprocessing.json
# `features` must equal one of these lists exactly, which fixes the rows the worker computes.
INPUTS_BY_FEATURE_VERSION = {
    "step-features-v2": MODEL_INPUTS_V2,
    "step-features-v3": MODEL_INPUTS_V3,
    "step-features-v5": MODEL_INPUTS_V5,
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
    (an 18-input step-features-v2, 20-input step-features-v3 or 57-input step-features-v5 pair),
    and the model pipeline's scoring of a pair frozen under an earlier feature definition passes
    that definition's inputs.
    """
    matrix = np.empty((len(rows), len(inputs)), dtype=np.float64)
    for index, row in enumerate(rows):
        missing = [name for name in inputs if name not in row]
        if missing:
            raise FeatureError(f"Row {index} is missing feature {', '.join(missing)}")
        matrix[index] = [encode(row[name], name, index) for name in inputs]
    return matrix
