"""Versioned step feature definitions shared by AgentWatch training and serving."""

from agentwatch_features.legacy import LEGACY_FEATURE_VERSION, window_readings
from agentwatch_features.live import (
    FEATURE_NAMES,
    FEATURE_VERSION,
    FeatureRow,
    FeatureRows,
    IncompleteStepError,
    compute_feature_row,
    compute_feature_rows,
)
from agentwatch_features.live_v2 import (
    FEATURE_NAMES_V2,
    FEATURE_VERSION_V2,
    FeatureRowsV2,
    FeatureRowV2,
    compute_feature_row_v2,
    compute_feature_rows_v2,
)

__all__ = [
    "FEATURE_NAMES",
    "FEATURE_NAMES_V2",
    "FEATURE_VERSION",
    "FEATURE_VERSION_V2",
    "LEGACY_FEATURE_VERSION",
    "FeatureRow",
    "FeatureRowV2",
    "FeatureRows",
    "FeatureRowsV2",
    "IncompleteStepError",
    "compute_feature_row",
    "compute_feature_row_v2",
    "compute_feature_rows",
    "compute_feature_rows_v2",
    "window_readings",
]
