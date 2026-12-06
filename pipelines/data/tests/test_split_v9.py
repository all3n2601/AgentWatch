"""split-v9: split-v7 splitting step-features-v5 rows instead of step-features-v3 rows (ADR 0025).

Every row here is synthetic. The tests check that the packaged assignment changes only the
feature definition it splits, that a step-features-v5 row lands where its step-features-v3 row
lands under split-v7, that step-features-v3 rows are left out of a split-v9 split, and that the
proposed eval-contract-v9 changes only the version, status, schema and split of the live
eval-contract-v7, which stays live.
"""

import tomllib
from pathlib import Path

import pytest
from agentwatch_data.slices import load_assignment as load_slice_assignment
from agentwatch_data.split_assignment import AssignmentError, load_assignment, partition_v3
from agentwatch_data.splits import METHODS, PARTITIONS, checks_key, load_contract
from test_split_v3 import FRACTIONS
from test_split_v4 import TRAINING_TASKS
from test_split_v6 import NEW_TEST_TASKS, NEW_TRAINING_TASKS, RECORDED_TEST_TASKS, rows_of
from test_split_v7 import ALL_TASKS, LIVE_CONTRACT, PACKAGED_V7, V3, as_v3, split_file, v7_text

ROOT = Path(__file__).resolve().parents[3]
PACKAGED_V9 = ROOT / "pipelines/data/src/agentwatch_data/split-assignment-v9.toml"
V9_CONTRACT = ROOT / "pipelines/model/evaluation-contract-v9.toml"
V5 = "step-features-v5"


def v9_text(**overrides) -> str:
    return v7_text(**{"version": '"split-v9"', "feature_versions": f'["{V5}"]'} | overrides)


def loaded(tmp_path: Path, text: str | None = None, name: str = "assignment.toml"):
    path = tmp_path / name
    path.write_text(text if text is not None else v9_text(), encoding="utf-8")
    return load_assignment(path)


def as_v5(rows: list[dict]) -> list[dict]:
    return [r | {"feature_version": V5} for r in rows]


def test_the_packaged_v9_assignment_is_v7_for_step_features_v5():
    v7, v9 = load_assignment(PACKAGED_V7), load_assignment(PACKAGED_V9)
    assert (v7.version, v9.version) == ("split-v7", "split-v9")
    assert (v7.feature_versions, v9.feature_versions) == ((V3,), (V5,))
    assert v9.test_task_groups == v7.test_task_groups
    assert v9.held_out_injection_methods == v7.held_out_injection_methods
    assert v9.held_out_protocol_version == v7.held_out_protocol_version
    assert v9.held_out_protocol_sha256 == v7.held_out_protocol_sha256
    parsed_v7 = tomllib.loads(PACKAGED_V7.read_text(encoding="utf-8"))
    parsed_v9 = tomllib.loads(PACKAGED_V9.read_text(encoding="utf-8"))
    for key in ("version", "feature_versions"):
        del parsed_v7[key], parsed_v9[key]
    assert parsed_v9 == parsed_v7


def test_the_proposed_v9_contract_selects_split_v9_and_v7_stays_live():
    live, v9 = load_contract(LIVE_CONTRACT), load_contract(V9_CONTRACT)
    assert (live.version, live.status, live.method) == ("eval-contract-v7", "accepted", "split-v7")
    assert (v9.version, v9.status, v9.method) == ("eval-contract-v9", "proposed", "split-v9")
    assert (live.schema_version, v9.schema_version) == ("steps-v1.5", "steps-v1.7")
    assert v9.assignment == PACKAGED_V9.resolve()


def test_v9_changes_only_the_version_status_schema_and_split():
    v7 = tomllib.loads(LIVE_CONTRACT.read_text(encoding="utf-8"))
    v9 = tomllib.loads(V9_CONTRACT.read_text(encoding="utf-8"))
    changed = {
        ("version",): ("eval-contract-v7", "eval-contract-v9"),
        ("status",): ("accepted", "proposed"),
        ("dataset", "schema_version"): ("steps-v1.5", "steps-v1.7"),
        ("splits", "method"): ("split-v7", "split-v9"),
        ("splits", "assignment"): (
            "../data/src/agentwatch_data/split-assignment-v7.toml",
            "../data/src/agentwatch_data/split-assignment-v9.toml",
        ),
    }
    for (*tables, key), (old, new) in changed.items():
        table_v7, table_v9 = v7, v9
        for table in tables:
            table_v7, table_v9 = table_v7[table], table_v9[table]
        assert (table_v7.pop(key), table_v9.pop(key)) == (old, new)
    assert v9 == v7


def test_split_v9_is_partitioned_with_split_v3_rules():
    assert "split-v9" in METHODS
    assert PARTITIONS["split-v9"] is partition_v3
    assert checks_key("split-v9") == "split_v9_checks"


@pytest.mark.parametrize(
    "text",
    [
        v9_text(feature_versions=None),
        v9_text(feature_versions="[]"),
        v9_text(test_task_groups='["fix-page-offset", "fix-page-offset"]'),
        v9_text(extra="1"),
        v9_text().split("[held_out_protocol]")[0],
        # split-v8 is the name of an unmerged change; this code does not know it.
        v9_text(version='"split-v8"'),
    ],
)
def test_an_invalid_v9_assignment_is_rejected(tmp_path, text):
    with pytest.raises(AssignmentError):
        loaded(tmp_path, text)


def test_step_features_v5_rows_are_placed_as_split_v7_places_their_v3_rows(tmp_path):
    v3_rows = as_v3(rows_of(ALL_TASKS))
    v7_groups, v7_members, v7_checks = partition_v3(
        v3_rows, loaded(tmp_path, v7_text(), name="v7.toml"), FRACTIONS
    )
    v9_groups, v9_members, v9_checks = partition_v3(as_v5(v3_rows), loaded(tmp_path), FRACTIONS)
    assert v9_groups == v7_groups
    assert v9_groups == {task: "train" for task in (*TRAINING_TASKS, *NEW_TRAINING_TASKS)} | {
        task: "test" for task in (*RECORDED_TEST_TASKS, *NEW_TEST_TASKS)
    }
    for split in ("train", "validation", "test"):
        assert [r["run_id"] for r in v9_members[split]] == [r["run_id"] for r in v7_members[split]]
    assert v9_checks == v7_checks
    assert v9_checks["independence"]["status"] == "passed"


def test_step_features_v3_rows_are_left_out_of_a_split_v9_split(tmp_path):
    v5_rows = as_v5(rows_of(TRAINING_TASKS))
    v3_rows = as_v3(rows_of(RECORDED_TEST_TASKS))
    _, members, checks = partition_v3([*v5_rows, *v3_rows], loaded(tmp_path), FRACTIONS)
    kept = [r for split in members.values() for r in split]
    assert {r["feature_version"] for r in kept} == {V5}
    assert not set(RECORDED_TEST_TASKS) & {r["task_group"] for r in kept}
    assert checks["excluded_feature_versions"] == {
        V3: {"rows": len(v3_rows), "runs": len({r["run_id"] for r in v3_rows})}
    }


def test_slices_read_split_v9_placement(tmp_path):
    checks = {
        "validation_experiments": ["exp-0"],
        "excluded_feature_versions": {V3: {"rows": 1, "runs": 1}},
        "held_out_evaluation": {"protocol_sha256": ["abc"]},
    }
    release = tmp_path / "steps-v1.5+000000000000"
    assignment = load_slice_assignment(split_file(tmp_path, split_v9_checks=checks), release)
    assert assignment.validation_experiments == frozenset({"exp-0"})
    assert assignment.left_out_feature_versions == frozenset({V3})
    assert assignment.held_out_protocol_sha256 == frozenset({"abc"})
