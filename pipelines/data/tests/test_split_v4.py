"""split-v4: split-v3's rules with fix-config-precedence as a second recorded test task.

Every row here is synthetic. Experiment names are chosen by their split-v3 hash position, which
split-v4 keeps (exp-0 is 0.023, below the validation share; exp-1 is 0.812, above it).
"""

import json
import tomllib
from pathlib import Path

import pytest
from agentwatch_data.slices import SliceError
from agentwatch_data.slices import load_assignment as load_slice_assignment
from agentwatch_data.split_assignment import (
    AssignmentError,
    load_assignment,
    partition_v3,
)
from agentwatch_data.splits import METHODS, PARTITIONS, checks_key, load_contract
from test_split_v3 import FEATURES, FRACTIONS, PROTOCOL, row, v3_text

ROOT = Path(__file__).resolve().parents[3]
PACKAGED_V3 = ROOT / "pipelines/data/src/agentwatch_data/split-assignment-v3.toml"
PACKAGED_V4 = ROOT / "pipelines/data/src/agentwatch_data/split-assignment-v4.toml"
# eval-contract-v4 is kept beside the live eval-contract-v5 (ADR 0020).
V4_CONTRACT = ROOT / "pipelines/model/evaluation-contract-v4.toml"
V3_CONTRACT = ROOT / "pipelines/model/evaluation-contract-v3.toml"
TRAINING_TASKS = ("fix-mean-empty", "fix-fahrenheit-offset", "fix-slug-case")


def v4_text(**overrides) -> str:
    return v3_text(
        **{
            "version": '"split-v4"',
            "test_task_groups": '["fix-window-count", "fix-median-even", "fix-config-precedence"]',
        }
        | overrides
    )


def loaded(tmp_path: Path, text: str | None = None):
    path = tmp_path / "assignment.toml"
    path.write_text(text if text is not None else v4_text(), encoding="utf-8")
    return load_assignment(path)


def test_the_packaged_v4_assignment_adds_one_test_task_and_nothing_else():
    v3, v4 = load_assignment(PACKAGED_V3), load_assignment(PACKAGED_V4)
    assert v4.version == "split-v4"
    assert v4.test_task_groups == (*v3.test_task_groups, "fix-config-precedence")
    assert v4.feature_versions == v3.feature_versions == (FEATURES,)
    assert v4.held_out_injection_methods == v3.held_out_injection_methods
    assert v4.held_out_protocol_version == v3.held_out_protocol_version == PROTOCOL
    assert v4.held_out_protocol_sha256 == v3.held_out_protocol_sha256


def test_the_v4_contract_selects_split_v4_and_keeps_v3_beside_it():
    live, v3 = load_contract(V4_CONTRACT), load_contract(V3_CONTRACT)
    assert (live.version, live.method) == ("eval-contract-v4", "split-v4")
    assert (v3.version, v3.method) == ("eval-contract-v3", "split-v3")
    # The frozen v3 copy must keep the identifier every recorded v3 result names.
    assert v3.sha256 == "1cab0cbe"
    # cea1ed2a identifies eval-contract-v4, which split-v4+5d63eb1143b5 (dataset v2) and
    # split-v4+4191d0481638 (dataset v3) record; any change to the parsed file needs a new version.
    assert live.sha256 == "cea1ed2a"
    assert live.assignment == PACKAGED_V4.resolve()
    assert v3.assignment == PACKAGED_V3.resolve()


def test_split_v4_is_partitioned_with_split_v3_rules():
    assert "split-v4" in METHODS
    assert PARTITIONS["split-v4"] is partition_v3
    assert checks_key("split-v4") == "split_v4_checks"


@pytest.mark.parametrize(
    "text",
    [
        v4_text(feature_versions=None),
        v4_text(feature_versions="[]"),
        v4_text(extra="1"),
        v4_text().split("[held_out_protocol]")[0],
        v4_text(version='"split-v6"'),
    ],
)
def test_an_invalid_v4_assignment_is_rejected(tmp_path, text):
    with pytest.raises(AssignmentError):
        loaded(tmp_path, text)


def test_training_tasks_train_and_test_tasks_go_to_test_whole(tmp_path):
    rows = [
        row(task, f"{task}-{n}", f"{task}-exp-{n}", plan=f"{task}-p{n}")
        for task in (*TRAINING_TASKS, "fix-window-count", "fix-config-precedence")
        for n in range(4)
    ]
    groups, members, checks = partition_v3(rows, loaded(tmp_path), FRACTIONS)
    assert groups == {task: "train" for task in TRAINING_TASKS} | {
        "fix-window-count": "test",
        "fix-config-precedence": "test",
    }
    test_groups = {r["task_group"] for r in members["test"]}
    assert test_groups == {"fix-window-count", "fix-config-precedence"}
    assert {r["task_group"] for r in members["train"] + members["validation"]} <= set(
        TRAINING_TASKS
    )
    assert checks["independence"]["status"] == "passed"


def test_v4_places_a_training_experiment_where_v3_did(tmp_path):
    v3_path = tmp_path / "v3.toml"
    v3_path.write_text(v3_text(), encoding="utf-8")
    rows = [row("fix-mean-empty", f"r{n}", f"exp-{n}", plan=f"p{n}") for n in range(12)]
    _, v3_members, _ = partition_v3(rows, load_assignment(v3_path), FRACTIONS)
    _, v4_members, _ = partition_v3(rows, loaded(tmp_path), FRACTIONS)
    assert v4_members == v3_members


def test_a_held_out_method_on_the_new_test_task_is_allowed(tmp_path):
    rows = [
        row(
            "fix-mean-empty",
            "a",
            "exp-1",
            plan="p0",
            label_resource="inference",
            injection_method="competing-ollama-generate-v1",
        ),
        row(
            "fix-config-precedence",
            "b",
            "exp-2",
            plan="p1",
            label_resource="inference",
            injection_method="prefill-flood-openai-chat-v1",
        ),
    ]
    _, members, checks = partition_v3(rows, loaded(tmp_path), FRACTIONS)
    assert [r["run_id"] for r in members["test"]] == ["b"]
    assert checks["held_out"]["only_in_test"] == ["prefill-flood-openai-chat-v1"]
    # The split check asks for every listed method; worker_queue_blocker has no test row here.
    assert checks["held_out"]["status"] == "not_met"
    assert "worker_queue_blocker" in checks["held_out"]["reason"]


def test_a_held_out_method_on_a_training_task_is_still_refused(tmp_path):
    rows = [row("fix-slug-case", "a", "exp-1", method="prefill-flood-openai-chat-v1")]
    with pytest.raises(AssignmentError, match="does not declare as a test task"):
        partition_v3(rows, loaded(tmp_path), FRACTIONS)


def slice_split_file(tmp_path: Path, document: dict) -> Path:
    path = tmp_path / "split.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def split_document(**checks) -> dict:
    return {
        "release": "steps-v1.3+000000000000",
        "groups": {"fix-mean-empty": "train", "fix-config-precedence": "test"},
        "contract": {"group_key": "task_group"},
        "excluded_runs": [],
    } | checks


V4_CHECKS = {
    "validation_experiments": ["exp-0"],
    "excluded_feature_versions": {"steps-v1.2": {"rows": 1, "runs": 1}},
    "held_out_evaluation": {"protocol_sha256": ["abc"]},
}


def test_slices_read_split_v4_placement(tmp_path):
    release = tmp_path / "steps-v1.3+000000000000"
    path = slice_split_file(tmp_path, split_document(split_v4_checks=V4_CHECKS))
    assignment = load_slice_assignment(path, release)
    assert assignment.validation_experiments == frozenset({"exp-0"})
    assert assignment.left_out_feature_versions == frozenset({"steps-v1.2"})
    assert assignment.held_out_protocol_sha256 == frozenset({"abc"})


def test_slices_refuse_a_split_file_with_both_checks(tmp_path):
    release = tmp_path / "steps-v1.3+000000000000"
    document = split_document(split_v3_checks=V4_CHECKS, split_v4_checks=V4_CHECKS)
    with pytest.raises(SliceError, match="more than one"):
        load_slice_assignment(slice_split_file(tmp_path, document), release)


def test_v4_changes_only_the_split_selection():
    v3 = tomllib.loads(V3_CONTRACT.read_text(encoding="utf-8"))
    v4 = tomllib.loads(V4_CONTRACT.read_text(encoding="utf-8"))
    changed = {
        ("version",): ("eval-contract-v3", "eval-contract-v4"),
        ("splits", "method"): ("split-v3", "split-v4"),
        ("splits", "assignment"): (
            "../data/src/agentwatch_data/split-assignment-v3.toml",
            "../data/src/agentwatch_data/split-assignment-v4.toml",
        ),
    }
    for (*tables, key), (old, new) in changed.items():
        table_v3, table_v4 = v3, v4
        for table in tables:
            table_v3, table_v4 = table_v3[table], table_v4[table]
        assert (table_v3.pop(key), table_v4.pop(key)) == (old, new)
    assert v4 == v3
