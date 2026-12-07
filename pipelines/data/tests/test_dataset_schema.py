import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import pytest
from agentwatch_data.extract import TELEMETRY_EMPTY, TELEMETRY_MISSING, TELEMETRY_PRESENT
from agentwatch_data.files import json_text
from agentwatch_data.flatten import NO_OVERLAP
from agentwatch_data.schema import (
    COLUMNS,
    COLUMNS_BY_NAME,
    COLUMNS_V1_7,
    CURRENT_SCHEMA,
    DATASET_SCHEMAS,
    KINDS,
    LABEL_BASES,
    LABEL_RESOURCE_VALUES,
    LEAKY_COLUMNS,
    RELEASE_COLUMNS,
    REPLAY_CONDITIONS,
    REPLAY_LABEL_BASES,
    REPLAY_ROLES,
    SCHEMA_VERSION,
    STEPS_V1_5,
    STEPS_V1_7,
    TELEMETRY_STATUSES,
    TIMING_COLUMNS,
    Column,
    Role,
    SchemaError,
    check_value,
    columns_from,
    contract,
    feature_columns,
    finite_number,
    validate_rows,
)
from agentwatch_features.live import TelemetryStatus
from agentwatch_features.live_v5 import TIMING_FEATURES
from test_dataset_end_to_end import build_rows

DATA_CARD = Path(__file__).resolve().parents[3] / "docs" / "data-card.md"
CONTRACTS_DIR = Path(__file__).resolve().parents[1] / "src" / "agentwatch_data" / "contracts"
# SHA-256 of contracts/steps-v1.3.json (LF line endings) as committed with dataset v1.
STEPS_V1_3_SHA256 = "6acfdedbac3822d32d9438a5ea2cf8e8a44afe67a021e0a0fbb546afa2560f8e"
# SHA-256 of contracts/steps-v1.4.json (LF line endings), the schema_sha256 dataset v4 records.
STEPS_V1_4_SHA256 = "282ec863fdda94fcba3656e050e9dc4223fe844973d4bd4de09665da4cbcf680"
# SHA-256 of contracts/steps-v1.5.json (LF line endings), the schema_sha256 steps-v1.5 releases
# record (the first, steps-v1.5+6e19097f890b, among them).
STEPS_V1_5_SHA256 = "02ebbcea4d8249a64a341abc692122d1ae27601c8d01d41c406f8fabf1d19f9a"


def test_column_names_are_unique():
    names = [column.name for column in COLUMNS]
    assert len(names) == len(set(names))


def test_every_column_is_documented():
    assert all(column.description.strip() for column in COLUMNS)
    card = DATA_CARD.read_text(encoding="utf-8")
    missing = [column.name for column in COLUMNS if f"`{column.name}`" not in card]
    assert not missing, f"Columns missing from docs/data-card.md: {missing}"


def test_leaky_columns_are_never_features():
    names = {column.name for column in COLUMNS}
    assert LEAKY_COLUMNS <= names
    assert not LEAKY_COLUMNS & set(feature_columns())


def test_labels_and_rule_output_are_not_features():
    features = set(feature_columns())
    assert not features & {c.name for c in COLUMNS if c.role in (Role.LABEL, Role.RULE)}


def test_optional_readings_have_availability_flags():
    names = {column.name for column in COLUMNS}
    assert {"cpu_pressure_available", "cgroup_available"} <= names
    nullable = {column.name for column in COLUMNS if column.nullable}
    assert {"cpu_pressure_max_avg10", "cgroup_throttled_usec_delta"} <= nullable


# Row validation


@pytest.fixture(scope="module")
def valid_row():
    return build_rows()[-1]


def test_stage_status_values_match_the_schema():
    produced = {TELEMETRY_PRESENT, TELEMETRY_EMPTY, TELEMETRY_MISSING, NO_OVERLAP}
    # Replay rows carry the step-features-v1 status, which adds unaligned.
    assert produced | set(get_args(TelemetryStatus)) == set(TELEMETRY_STATUSES)


def test_release_columns_are_required_when_requested(valid_row):
    every = frozenset(column.name for column in COLUMNS)
    with pytest.raises(SchemaError, match=r"missing \['dataset_version'\]"):
        validate_rows([valid_row], every)
    validate_rows([valid_row | {"dataset_version": "v1"}], every)
    assert RELEASE_COLUMNS == {"dataset_version"}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"queue_fraction": 1.5}, "queue_fraction must be at most 1"),
        ({"queue_seconds": -0.1}, "queue_seconds must be at least 0"),
        ({"cpu_seconds": float("nan")}, "cpu_seconds must be finite"),
        ({"workload_iterations": True}, "workload_iterations must be a number"),
        ({"workload_iterations": 2**70}, "outside the int64 range"),
        ({"workload_iterations": 1.5}, "workload_iterations must be an integer"),
        ({"tests_per_step": -3}, "tests_per_step must be at least 0"),
        ({"worker_capacity": 0}, "worker_capacity must be at least 1"),
        ({"cgroup_throttled_usec_delta": 2**64}, "outside the int64 range"),
        ({"cpu_seconds": 10**400}, r"too large for float64 \(401-digit integer\)"),
        ({"cpu_seconds": 2**53 + 1}, "float64 cannot hold exactly"),  # Arrow would refuse it
        ({"cpu_pressure_max_avg10": 150.0}, "at most 100"),
        ({"telemetry_coverage": 1.2}, "telemetry_coverage must be at most 1"),
        ({"label_resource": "gpu"}, "label_resource must be one of"),
        ({"rule_prediction": "maybe"}, "rule_prediction must be one of"),
        ({"condition": "mixed"}, "condition must be one of"),
        ({"telemetry_status": "partial"}, "telemetry_status must be one of"),
        ({"label_basis": "guess"}, "label_basis must be one of"),
        ({"kind": "gpu"}, "kind must be one of"),
        ({"source": "scraped"}, "source must be one of"),
        ({"run_id": None}, "run_id is null"),
        ({"workload": "  "}, "workload must be a nonempty string"),
        ({"cpu_pressure_available": 1}, "cpu_pressure_available must be a boolean"),
        # A naive datetime is the invalid value under test.
        ({"recorded_at": datetime(2026, 10, 5)}, "timezone-aware"),  # noqa: DTZ001
        ({"recorded_at": "2026-10-05T00:00:00Z"}, "timezone-aware"),
    ],
)
def test_invalid_values_are_rejected_with_column_and_step(valid_row, change, message):
    with pytest.raises(SchemaError, match=message) as raised:
        validate_rows([valid_row | change])
    assert "(contended)" in str(raised.value)


def test_nullable_columns_accept_null(valid_row):
    nullable = {column.name: None for column in COLUMNS if column.nullable}
    validate_rows([valid_row | nullable])


@pytest.mark.parametrize("change", [{"extra": 1}, "drop"])
def test_rows_must_have_exactly_the_schema_columns(valid_row, change):
    row = dict(valid_row)
    if change == "drop":
        row.pop("telemetry_coverage")
    else:
        row |= change
    with pytest.raises(SchemaError, match="missing|unexpected"):
        validate_rows([row])


def test_timezone_aware_saved_time_is_valid(valid_row):
    validate_rows([valid_row | {"recorded_at": datetime(2026, 10, 9, tzinfo=UTC)}])


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.25, 0.25), (3, 3.0), (True, None), ("1", None), (float("nan"), None), (10**400, None)],
)
def test_finite_number_never_raises(value, expected):
    assert finite_number(value) == expected


# The TFDV quality gate (pipelines/validation) runs in its own environment, so these checks
# keep its committed inputs in step with this contract without importing TensorFlow.

VALIDATION = Path(__file__).resolve().parents[2] / "validation"


def test_frozen_tfdv_schema_lists_exactly_the_contract_columns():
    import re

    frozen = (VALIDATION / "schema" / f"{SCHEMA_VERSION}.pbtxt").read_text(encoding="utf-8")
    assert frozen.startswith(f"# Frozen TFDV schema for {SCHEMA_VERSION}.")
    names = re.findall(r'^feature \{\n  name: "([^"]+)"', frozen, flags=re.MULTILINE)
    assert sorted(names) == sorted(column.name for column in COLUMNS), (
        f"Refresh pipelines/validation/schema/{SCHEMA_VERSION}.pbtxt with freeze-schema after a "
        "schema change"
    )


def test_validation_fixture_carries_the_current_contract():
    [fixture] = sorted((VALIDATION / "tests" / "fixtures").iterdir())
    shipped = json.loads((fixture / "schema.json").read_text(encoding="utf-8"))
    assert shipped == contract(), (
        "Rebuild pipelines/validation/tests/fixtures from the golden run after a schema change"
    )


def test_the_current_contract_is_frozen_for_integrity_checks():
    """Integrity holds every release to the contract of its schema version, read from
    agentwatch_data/contracts. Changing the contract means bumping SCHEMA_VERSION and
    freezing the new contract beside the old ones, which must never change."""
    from agentwatch_data.build import contract_text
    from agentwatch_data.integrity import CONTRACTS
    from agentwatch_data.schema import columns_from

    assert CONTRACTS.get(SCHEMA_VERSION) == contract_text(), (
        f"Freeze the new contract as agentwatch_data/contracts/{SCHEMA_VERSION}.json and keep "
        "the old ones; changing a column without a new schema version is not allowed"
    )
    assert columns_from(contract()) == tuple(
        Column(
            c.name, c.dtype, c.role, "", c.nullable, c.allowed, c.minimum, c.maximum, c.allow_empty
        )
        for c in COLUMNS
    )


# steps-v1.3: CPU/coding rows and agent replay rows in one release

V1_2_FEATURES = [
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
]
NEW_IN_V1_3 = [
    "feature_version",
    "task_group",
    "experiment",
    "plan_sha256",
    "replay_index",
    "step_type",
    "replay_role",
    "replay_condition",
    "label_resources",
    "control_exceeded_noise",
    "configuration_sha256",
]
# steps-v1.4: the step-features-v2 counter features (ADR 0020)
NEW_IN_V1_4 = [
    "cpu_psi_stall_fraction",
    "cgroup_psi_stall_fraction",
    "cgroup_cpu_usage_rate",
    "cpu_window_seconds",
]
# steps-v1.5: the step-features-v3 model server features (ADR 0022)
NEW_IN_V1_5 = [
    "model_server_psi_stall_fraction",
    "model_server_psi_full_stall_fraction",
]


def v1_2_columns() -> tuple[Column, ...]:
    return columns_from(json.loads((CONTRACTS_DIR / "steps-v1.2.json").read_text("utf-8")))


def test_schema_version_is_v1_5():
    assert SCHEMA_VERSION == "steps-v1.5"
    assert contract()["schema_version"] == "steps-v1.5"


def test_empty_string_is_allowed_only_where_declared():
    assert check_value(COLUMNS_BY_NAME["label_resources"], "") is None
    assert check_value(COLUMNS_BY_NAME["label_resources"], "cpu_sandbox,inference") is None
    assert check_value(COLUMNS_BY_NAME["label_resources"], None) is not None  # empty is not null
    assert check_value(COLUMNS_BY_NAME["workload"], "") is not None
    assert [column.name for column in COLUMNS if column.allow_empty] == ["label_resources"]


def test_v1_3_keeps_every_v1_2_column_name_type_and_role():
    old = {column.name: column for column in v1_2_columns()}
    for name, column in old.items():
        new = COLUMNS_BY_NAME[name]
        assert (new.dtype, new.role) == (column.dtype, column.role), name


def test_frozen_v1_2_contract_still_parses_without_allow_empty():
    assert not any(column.allow_empty for column in v1_2_columns())
    assert len(v1_2_columns()) == 40


def test_v1_3_to_v1_5_append_their_columns_after_the_v1_2_ones():
    names = [column.name for column in COLUMNS]
    assert names == (
        [column.name for column in v1_2_columns()] + NEW_IN_V1_3 + NEW_IN_V1_4 + NEW_IN_V1_5
    )


def test_v1_3_column_changes():
    by_name = COLUMNS_BY_NAME
    for name in ("cpu_seconds", "workload_iterations", "worker_capacity"):
        assert by_name[name].nullable, name
    for name in ("rule_prediction", "rule_version"):
        assert by_name[name].nullable, name
    assert KINDS == ("cpu", "coding", "agent_replay")
    assert by_name["kind"].allowed == KINDS
    assert by_name["condition"].allowed == ("baseline", "clean", "contended")
    assert "unaligned" in by_name["telemetry_status"].allowed
    assert by_name["label_resource"].allowed == LABEL_RESOURCE_VALUES
    assert by_name["label_basis"].allowed == tuple(dict.fromkeys(LABEL_BASES + REPLAY_LABEL_BASES))
    # Rule output stays limited to resource classes; mixed is a label value only.
    assert "mixed" not in by_name["rule_prediction"].allowed


@pytest.mark.parametrize(
    ("name", "dtype", "role", "nullable", "allowed"),
    [
        ("feature_version", "string", Role.LINEAGE, False, ("steps-v1.2", "step-features-v3")),
        ("task_group", "string", Role.ID, False, None),
        ("experiment", "string", Role.ID, True, None),
        ("plan_sha256", "string", Role.ID, True, None),
        ("replay_index", "int64", Role.ID, True, None),
        ("step_type", "string", Role.ID, True, None),
        ("replay_role", "string", Role.LINEAGE, True, REPLAY_ROLES),
        ("replay_condition", "string", Role.LINEAGE, True, REPLAY_CONDITIONS),
        ("label_resources", "string", Role.LABEL, False, None),
        ("control_exceeded_noise", "bool", Role.LINEAGE, True, None),
        ("configuration_sha256", "string", Role.LINEAGE, True, None),
    ],
)
def test_new_v1_3_columns(name, dtype, role, nullable, allowed):
    column = COLUMNS_BY_NAME[name]
    assert (column.dtype, column.role, column.nullable, column.allowed) == (
        dtype,
        role,
        nullable,
        allowed,
    )


def test_replay_index_is_never_negative():
    assert check_value(COLUMNS_BY_NAME["replay_index"], 0) is None
    assert check_value(COLUMNS_BY_NAME["replay_index"], -1) is not None


def test_experiment_design_columns_are_leaky():
    design = {"replay_role", "replay_condition", "replay_index", "control_exceeded_noise"}
    assert design | {"experiment"} <= LEAKY_COLUMNS


def test_feature_columns_are_the_v1_2_features_then_the_v2_counters_then_the_v3_server_stall():
    assert feature_columns() == V1_2_FEATURES + NEW_IN_V1_4 + NEW_IN_V1_5
    assert feature_columns()[:14] == [c.name for c in v1_2_columns() if c.role == Role.FEATURE]


def test_frozen_contract_matches_contract():
    frozen = (CONTRACTS_DIR / f"{SCHEMA_VERSION}.json").read_text(encoding="utf-8")
    assert frozen == json_text(contract())
    assert all("allow_empty" in column for column in json.loads(frozen)["columns"])


# steps-v1.4: step-features-v2 counter features appended (ADR 0020)


def v1_3_columns() -> tuple[Column, ...]:
    return columns_from(json.loads((CONTRACTS_DIR / "steps-v1.3.json").read_text("utf-8")))


def v1_4_columns() -> tuple[Column, ...]:
    return columns_from(json.loads((CONTRACTS_DIR / "steps-v1.4.json").read_text("utf-8")))


def test_v1_4_keeps_every_v1_3_column_except_the_feature_versions_it_holds():
    old, new = v1_3_columns(), v1_4_columns()
    assert new[: len(old)] != old  # only feature_version's allowed values differ
    for before, after in zip(old, new, strict=False):
        if before.name == "feature_version":
            assert before.allowed == ("steps-v1.2", "step-features-v1")
            assert after.allowed == ("steps-v1.2", "step-features-v2")
            before, after = replace(before, allowed=None), replace(after, allowed=None)
        assert after == before, before.name


@pytest.mark.parametrize("name", NEW_IN_V1_4)
def test_v2_counter_columns_are_nullable_non_negative_unbounded_features(name):
    column = COLUMNS_BY_NAME[name]
    assert (column.dtype, column.role, column.nullable) == ("float64", Role.FEATURE, True)
    assert (column.minimum, column.maximum, column.allowed) == (0, None, None)
    assert check_value(column, None) is None  # missing stays null, never zero
    assert check_value(column, 0.0) is None
    assert check_value(column, 1.5) is None  # stall fractions and core counts may exceed 1
    assert check_value(column, -0.1) is not None
    assert check_value(column, float("inf")) is not None
    assert name not in LEAKY_COLUMNS


def test_frozen_v1_3_contract_is_unchanged():
    """steps-v1.3 releases are read with this file; v1.4 must never rewrite it."""
    text = (CONTRACTS_DIR / "steps-v1.3.json").read_text(encoding="utf-8")
    document = json.loads(text)
    assert document["schema_version"] == "steps-v1.3"
    assert len(document["columns"]) == 51
    # read_text gives universal newlines, so the hash is of the LF text.
    assert hashlib.sha256(text.encode()).hexdigest() == STEPS_V1_3_SHA256


# steps-v1.5: step-features-v3 model server features appended (ADR 0022)


def test_v1_5_keeps_every_v1_4_column_except_the_feature_versions_it_holds():
    old, new = v1_4_columns(), columns_from(contract())
    assert [column.name for column in new] == [column.name for column in old] + NEW_IN_V1_5
    for before, after in zip(old, new, strict=False):
        if before.name == "feature_version":
            assert before.allowed == ("steps-v1.2", "step-features-v2")
            assert after.allowed == ("steps-v1.2", "step-features-v3")
            before, after = replace(before, allowed=None), replace(after, allowed=None)
        assert after == before, before.name


@pytest.mark.parametrize("name", NEW_IN_V1_5)
def test_v3_server_stall_columns_are_nullable_features_bounded_like_the_feature_rows(name):
    column = COLUMNS_BY_NAME[name]
    assert (column.dtype, column.role, column.nullable) == ("float64", Role.FEATURE, True)
    # A stall fraction above 1 + STALL_FRACTION_TOLERANCE (0.05) is refused when the row is
    # computed, so the release never holds one.
    assert (column.minimum, column.maximum, column.allowed) == (0, 1.05, None)
    assert check_value(column, None) is None  # missing stays null, never zero
    assert check_value(column, 0.0) is None
    assert check_value(column, 1.05) is None
    assert check_value(column, 1.06) is not None
    assert check_value(column, -0.1) is not None
    assert check_value(column, float("nan")) is not None
    assert name not in LEAKY_COLUMNS


def test_frozen_v1_4_contract_is_unchanged():
    """steps-v1.4 releases (dataset v4) are read with this file; v1.5 must never rewrite it."""
    text = (CONTRACTS_DIR / "steps-v1.4.json").read_text(encoding="utf-8")
    document = json.loads(text)
    assert document["schema_version"] == "steps-v1.4"
    assert len(document["columns"]) == 55
    assert hashlib.sha256(text.encode()).hexdigest() == STEPS_V1_4_SHA256


# steps-v1.7 (opt-in): step-features-v5 timing and context features appended (ADR 0025)

V1_7_BY_NAME = {column.name: column for column in COLUMNS_V1_7}
# Differences of two measured durations or ticks; they may be negative and are kept.
SIGNED_V1_7 = {
    "model_first_output_to_last_chunk_seconds",
    "model_runner_overhead_seconds",
    "previous_step_gap_seconds",
    "test_startup_seconds",
    "test_outside_subprocess_seconds",
    "retrieval_outside_service_seconds",
}
PERCENT_V1_7 = {
    "gpu_utilization_mean_percent",
    "gpu_utilization_max_percent",
    "gpu_memory_utilization_mean_percent",
    "host_psi_avg10_before_start",
    "host_psi_avg10_max",
}
COUNT_V1_7 = {"model_output_tokens", "model_prompt_tokens"}


def test_the_current_schema_is_the_one_eval_contract_v7_pins_and_v1_7_is_opt_in():
    """The build, split and model defaults belong together: eval-contract-v7 pins steps-v1.5,
    whose replay rows follow step-features-v3, until a contract pinning steps-v1.7 is accepted."""
    assert CURRENT_SCHEMA is STEPS_V1_5 and SCHEMA_VERSION == "steps-v1.5"
    assert COLUMNS is STEPS_V1_5.columns and STEPS_V1_5.replay_feature_version == "step-features-v3"
    assert set(DATASET_SCHEMAS) == {"steps-v1.5", "steps-v1.7"}
    assert STEPS_V1_7.columns is COLUMNS_V1_7
    assert STEPS_V1_7.replay_feature_version == "step-features-v5"


def test_every_v1_7_column_is_documented():
    card = DATA_CARD.read_text(encoding="utf-8")
    assert all(column.description.strip() for column in TIMING_COLUMNS)
    missing = [column.name for column in COLUMNS_V1_7 if f"`{column.name}`" not in card]
    assert not missing, f"Columns missing from docs/data-card.md: {missing}"


def test_v1_7_keeps_every_v1_5_column_except_the_feature_versions_it_holds():
    old, new = COLUMNS, columns_from(contract(STEPS_V1_7))
    assert [column.name for column in new] == [column.name for column in old] + list(
        TIMING_FEATURES
    )
    for before, after in zip(columns_from(contract()), new, strict=False):
        if before.name == "feature_version":
            assert before.allowed == ("steps-v1.2", "step-features-v3")
            assert after.allowed == ("steps-v1.2", "step-features-v5")
            before, after = replace(before, allowed=None), replace(after, allowed=None)
        assert after == before, before.name
    assert feature_columns(COLUMNS_V1_7) == feature_columns() + list(TIMING_FEATURES)
    assert len(TIMING_FEATURES) == 37


@pytest.mark.parametrize("name", TIMING_FEATURES)
def test_v5_timing_columns_are_nullable_features_that_refuse_non_finite_values(name):
    column = V1_7_BY_NAME[name]
    dtype = "int64" if name in COUNT_V1_7 else "float64"
    assert (column.dtype, column.role, column.nullable, column.allowed) == (
        dtype,
        Role.FEATURE,
        True,
        None,
    )
    assert check_value(column, None) is None  # missing stays null, never zero
    assert check_value(column, 0 if name in COUNT_V1_7 else 0.0) is None
    assert check_value(column, float("nan")) is not None
    assert check_value(column, float("inf")) is not None
    assert name not in LEAKY_COLUMNS and name not in COLUMNS_BY_NAME


@pytest.mark.parametrize("name", TIMING_FEATURES)
def test_v5_timing_column_bounds(name):
    column = V1_7_BY_NAME[name]
    if name in SIGNED_V1_7:
        assert (column.minimum, column.maximum) == (None, None)
        assert check_value(column, -0.5) is None
    elif name == "host_psi_avg10_change_since_run_start":
        assert (column.minimum, column.maximum) == (-100, 100)
    elif name in PERCENT_V1_7:
        assert (column.minimum, column.maximum) == (0, 100)
    else:
        assert (column.minimum, column.maximum) == (0, None)
        assert check_value(column, -1 if name in COUNT_V1_7 else -0.1) is not None


def test_the_v1_7_contract_and_tfdv_schema_are_frozen_beside_the_current_ones():
    import re

    from agentwatch_data.build import contract_text
    from agentwatch_data.integrity import CONTRACTS

    assert CONTRACTS["steps-v1.7"] == contract_text(STEPS_V1_7)
    frozen = (VALIDATION / "schema" / "steps-v1.7.pbtxt").read_text(encoding="utf-8")
    assert frozen.startswith("# Frozen TFDV schema for steps-v1.7.")
    names = re.findall(r'^feature \{\n  name: "([^"]+)"', frozen, flags=re.MULTILINE)
    assert sorted(names) == sorted(column.name for column in COLUMNS_V1_7)
    [fixture] = sorted((VALIDATION / "tests" / "fixtures-v1.7").iterdir())
    assert json.loads((fixture / "schema.json").read_text(encoding="utf-8")) == contract(STEPS_V1_7)


def test_frozen_v1_5_contract_is_unchanged():
    """steps-v1.5 releases are read with this file; v1.7 must never rewrite it."""
    text = (CONTRACTS_DIR / "steps-v1.5.json").read_text(encoding="utf-8")
    document = json.loads(text)
    assert document["schema_version"] == "steps-v1.5"
    assert len(document["columns"]) == 57
    assert hashlib.sha256(text.encode()).hexdigest() == STEPS_V1_5_SHA256
