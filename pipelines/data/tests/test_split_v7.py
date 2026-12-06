"""split-v7: split-v6 splitting step-features-v3 rows instead of step-features-v2 rows (ADR 0022).

Every row here is synthetic. The tests check that the packaged assignment changes only the
feature definition it splits, that a step-features-v3 row lands where its step-features-v2 row
lands under split-v6, and that step-features-v2 rows are left out of a split-v7 split.
"""

import json
import tomllib
from pathlib import Path

import pytest
from agentwatch_data.slices import SliceError
from agentwatch_data.slices import load_assignment as load_slice_assignment
from agentwatch_data.split_assignment import AssignmentError, load_assignment, partition_v3
from agentwatch_data.splits import METHODS, PARTITIONS, checks_key, load_contract
from test_split_v3 import FRACTIONS
from test_split_v4 import TRAINING_TASKS
from test_split_v5 import V2
from test_split_v6 import (
    NEW_TASKS,
    NEW_TEST_TASKS,
    NEW_TRAINING_TASKS,
    PACKAGED_V6,
    RECORDED_TEST_TASKS,
    rows_of,
    v6_text,
)

ROOT = Path(__file__).resolve().parents[3]
PACKAGED_V7 = ROOT / "pipelines/data/src/agentwatch_data/split-assignment-v7.toml"
LIVE_CONTRACT = ROOT / "pipelines/model/evaluation-contract.toml"
V6_CONTRACT = ROOT / "pipelines/model/evaluation-contract-v6.toml"
OVERHEAD_EVIDENCE = ROOT / "pipelines/model/overhead-evidence.toml"
V3 = "step-features-v3"
ALL_TASKS = (*TRAINING_TASKS, *RECORDED_TEST_TASKS, *NEW_TASKS)


def v7_text(**overrides) -> str:
    return v6_text(**{"version": '"split-v7"', "feature_versions": f'["{V3}"]'} | overrides)


def loaded(tmp_path: Path, text: str | None = None, name: str = "assignment.toml"):
    path = tmp_path / name
    path.write_text(text if text is not None else v7_text(), encoding="utf-8")
    return load_assignment(path)


def as_v3(rows: list[dict]) -> list[dict]:
    return [r | {"feature_version": V3} for r in rows]


def test_the_packaged_v7_assignment_is_v6_for_step_features_v3():
    v6, v7 = load_assignment(PACKAGED_V6), load_assignment(PACKAGED_V7)
    assert (v6.version, v7.version) == ("split-v6", "split-v7")
    assert (v6.feature_versions, v7.feature_versions) == ((V2,), (V3,))
    assert v7.test_task_groups == v6.test_task_groups
    assert v7.held_out_injection_methods == v6.held_out_injection_methods
    assert v7.held_out_protocol_version == v6.held_out_protocol_version
    assert v7.held_out_protocol_sha256 == v6.held_out_protocol_sha256
    parsed_v6 = tomllib.loads(PACKAGED_V6.read_text(encoding="utf-8"))
    parsed_v7 = tomllib.loads(PACKAGED_V7.read_text(encoding="utf-8"))
    for key in ("version", "feature_versions"):
        del parsed_v6[key], parsed_v7[key]
    assert parsed_v7 == parsed_v6


def test_the_live_contract_selects_split_v7_and_keeps_v6_beside_it():
    live, v6 = load_contract(LIVE_CONTRACT), load_contract(V6_CONTRACT)
    assert (live.version, live.status, live.method) == ("eval-contract-v7", "accepted", "split-v7")
    assert (v6.version, v6.method) == ("eval-contract-v6", "split-v6")
    assert (live.schema_version, v6.schema_version) == ("steps-v1.5", "steps-v1.4")
    assert live.assignment == PACKAGED_V7.resolve()
    assert v6.assignment == PACKAGED_V6.resolve()


def test_v7_changes_only_the_version_schema_split_and_reported_metric():
    v6 = tomllib.loads(V6_CONTRACT.read_text(encoding="utf-8"))
    v7 = tomllib.loads(LIVE_CONTRACT.read_text(encoding="utf-8"))
    changed = {
        ("version",): ("eval-contract-v6", "eval-contract-v7"),
        ("dataset", "schema_version"): ("steps-v1.4", "steps-v1.5"),
        ("splits", "method"): ("split-v6", "split-v7"),
        ("splits", "assignment"): (
            "../data/src/agentwatch_data/split-assignment-v6.toml",
            "../data/src/agentwatch_data/split-assignment-v7.toml",
        ),
    }
    for (*tables, key), (old, new) in changed.items():
        table_v6, table_v7 = v6, v7
        for table in tables:
            table_v6, table_v7 = table_v6[table], table_v7[table]
        assert (table_v6.pop(key), table_v7.pop(key)) == (old, new)
    # The one addition is a reported metric, never a gate.
    assert "reported" not in v6
    assert v7.pop("reported") == {"cpu_sandbox_recall_by_model_server_reading": True}
    assert v7 == v6


def test_the_overhead_evidence_is_declared_for_eval_contract_v7():
    declaration = tomllib.loads(OVERHEAD_EVIDENCE.read_text(encoding="utf-8"))
    assert declaration == {
        "version": "overhead-evidence-v10",
        "evaluation_contract": "eval-contract-v7",
        "acceptance_protocol": "instrumentation-overhead-acceptance-v6",
        # Sampling is measured again with the model server edge readings (protocols v3, v4).
        "required": [
            {"protocol": protocol, "host_label": "rtx5070-laptop-wsl2"}
            for protocol in (
                "agent-overhead-v1",
                "resource-sampling-overhead-v3",
                "resource-sampling-overhead-v4",
            )
        ],
        "accepted": declaration["accepted"],
    }
    assert [entry["protocol"] for entry in declaration["accepted"]] == [
        "agent-overhead-v1",
        "resource-sampling-overhead-v3",
        "resource-sampling-overhead-v4",
    ]


def test_split_v7_is_partitioned_with_split_v3_rules():
    assert "split-v7" in METHODS
    assert PARTITIONS["split-v7"] is partition_v3
    assert checks_key("split-v7") == "split_v7_checks"


@pytest.mark.parametrize(
    "text",
    [
        v7_text(feature_versions=None),
        v7_text(feature_versions="[]"),
        v7_text(test_task_groups='["fix-page-offset", "fix-page-offset"]'),
        v7_text(extra="1"),
        v7_text().split("[held_out_protocol]")[0],
        v7_text(version='"split-v8"'),
    ],
)
def test_an_invalid_v7_assignment_is_rejected(tmp_path, text):
    with pytest.raises(AssignmentError):
        loaded(tmp_path, text)


def test_step_features_v3_rows_are_placed_as_split_v6_places_their_v2_rows(tmp_path):
    v2_rows = rows_of(ALL_TASKS)
    v6_groups, v6_members, v6_checks = partition_v3(
        v2_rows, loaded(tmp_path, v6_text(), name="v6.toml"), FRACTIONS
    )
    v7_groups, v7_members, v7_checks = partition_v3(as_v3(v2_rows), loaded(tmp_path), FRACTIONS)
    assert v7_groups == v6_groups
    assert v7_groups == {task: "train" for task in (*TRAINING_TASKS, *NEW_TRAINING_TASKS)} | {
        task: "test" for task in (*RECORDED_TEST_TASKS, *NEW_TEST_TASKS)
    }
    for split in ("train", "validation", "test"):
        assert [r["run_id"] for r in v7_members[split]] == [r["run_id"] for r in v6_members[split]]
    assert v7_checks == v6_checks
    assert v7_checks["independence"]["status"] == "passed"


def test_step_features_v2_rows_are_left_out_of_a_split_v7_split(tmp_path):
    v3_rows = as_v3(rows_of(TRAINING_TASKS))
    v2_rows = rows_of(RECORDED_TEST_TASKS)
    _, members, checks = partition_v3([*v3_rows, *v2_rows], loaded(tmp_path), FRACTIONS)
    kept = [r for split in members.values() for r in split]
    assert {r["feature_version"] for r in kept} == {V3}
    assert not set(RECORDED_TEST_TASKS) & {r["task_group"] for r in kept}
    assert checks["excluded_feature_versions"] == {
        V2: {"rows": len(v2_rows), "runs": len({r["run_id"] for r in v2_rows})}
    }


V7_CHECKS = {
    "validation_experiments": ["exp-0"],
    "excluded_feature_versions": {"step-features-v2": {"rows": 1, "runs": 1}},
    "held_out_evaluation": {"protocol_sha256": ["abc"]},
}


def split_file(tmp_path: Path, **checks) -> Path:
    document = {
        "release": "steps-v1.5+000000000000",
        "groups": {"fix-mean-empty": "train", "fix-config-precedence": "test"},
        "contract": {"group_key": "task_group"},
        "excluded_runs": [],
    } | checks
    path = tmp_path / "split.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_slices_read_split_v7_placement(tmp_path):
    release = tmp_path / "steps-v1.5+000000000000"
    assignment = load_slice_assignment(split_file(tmp_path, split_v7_checks=V7_CHECKS), release)
    assert assignment.validation_experiments == frozenset({"exp-0"})
    assert assignment.left_out_feature_versions == frozenset({"step-features-v2"})
    assert assignment.held_out_protocol_sha256 == frozenset({"abc"})


def test_slices_refuse_a_split_file_with_v6_and_v7_checks(tmp_path):
    release = tmp_path / "steps-v1.5+000000000000"
    path = split_file(tmp_path, split_v6_checks=V7_CHECKS, split_v7_checks=V7_CHECKS)
    with pytest.raises(SliceError, match="more than one"):
        load_slice_assignment(path, release)
