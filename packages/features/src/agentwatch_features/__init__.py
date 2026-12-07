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
from agentwatch_features.live_v3 import (
    FEATURE_NAMES_V3,
    FEATURE_VERSION_V3,
    FeatureRowsV3,
    FeatureRowV3,
    compute_feature_row_v3,
    compute_feature_rows_v3,
)
from agentwatch_features.live_v5 import (
    FEATURE_NAMES_V5,
    FEATURE_VERSION_V5,
    FeatureRowsV5,
    FeatureRowV5,
    compute_feature_row_v5,
    compute_feature_rows_v5,
)

__all__ = [
    "FEATURE_NAMES",
    "FEATURE_NAMES_V2",
    "FEATURE_NAMES_V3",
    "FEATURE_NAMES_V5",
    "FEATURE_VERSION",
    "FEATURE_VERSION_V2",
    "FEATURE_VERSION_V3",
    "FEATURE_VERSION_V5",
    "LEGACY_FEATURE_VERSION",
    "FeatureRow",
    "FeatureRowV2",
    "FeatureRowV3",
    "FeatureRowV5",
    "FeatureRows",
    "FeatureRowsV2",
    "FeatureRowsV3",
    "FeatureRowsV5",
    "IncompleteStepError",
    "compute_feature_row",
    "compute_feature_row_v2",
    "compute_feature_row_v3",
    "compute_feature_row_v5",
    "compute_feature_rows",
    "compute_feature_rows_v2",
    "compute_feature_rows_v3",
    "compute_feature_rows_v5",
    "window_readings",
]
