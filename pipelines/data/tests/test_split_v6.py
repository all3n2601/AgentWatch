"""split-v6: split-v5 with two of the four second-set tasks as test task groups (ADR 0021).

Every row here is synthetic. No release holds the four new tasks yet, so the tests check that the
assignment names them and that a release without them is placed exactly as split-v5 places it.
Experiment names are chosen by their split-v3 hash position, which split-v6 keeps (exp-0 is
0.023, below the validation share; exp-1 is 0.812, above it).
"""

import hashlib
import json
import tomllib
from pathlib import Path

import pytest
from agentwatch_data.slices import SliceError
from agentwatch_data.slices import load_assignment as load_slice_assignment
from agentwatch_data.split_assignment import (
    AssignmentError,
    experiment_position,
    load_assignment,
    partition_v3,
    validation_share,
)
from agentwatch_data.split_positions import assign
from agentwatch_data.splits import METHODS, PARTITIONS, checks_key, load_contract
from test_split_v3 import FRACTIONS, row
from test_split_v4 import TRAINING_TASKS
from test_split_v5 import V2, as_v2, v5_text

ROOT = Path(__file__).resolve().parents[3]
PACKAGED_V5 = ROOT / "pipelines/data/src/agentwatch_data/split-assignment-v5.toml"
PACKAGED_V6 = ROOT / "pipelines/data/src/agentwatch_data/split-assignment-v6.toml"
# eval-contract-v6 is kept beside the live eval-contract-v7 (ADR 0022).
V6_CONTRACT = ROOT / "pipelines/model/evaluation-contract-v6.toml"
V5_CONTRACT = ROOT / "pipelines/model/evaluation-contract-v5.toml"
# overhead-evidence-v7, declared for eval-contract-v6, is kept beside the live v8.
V7_OVERHEAD_EVIDENCE = ROOT / "pipelines/model/overhead-evidence-v7.toml"
# The identifier of eval-contract-v6 (canonical hash of the parsed file); the kept file must
# keep it, so split-v6 results stay attributable to it.
V6_SHA256 = "1b9d38c1"
# The four second-set tasks (feature/agent-tasks-second-set), none recorded when split-v6 was
# decided, and the two the fixed rule sends to test.
NEW_TASKS = ("fix-page-offset", "fix-price-rounding", "fix-duration-hours", "fix-limit-default")
NEW_TEST_TASKS = ("fix-duration-hours", "fix-page-offset")
NEW_TRAINING_TASKS = ("fix-price-rounding", "fix-limit-default")
V5_TEST_TASKS = ("fix-window-count", "fix-median-even", "fix-config-precedence")
RECORDED_TEST_TASKS = ("fix-window-count", "fix-config-precedence")
V6_TEST_GROUPS = (
    '["fix-window-count", "fix-median-even", "fix-config-precedence", '
    '"fix-duration-hours", "fix-page-offset"]'
)


def v6_text(**overrides) -> str:
    return v5_text(**{"version": '"split-v6"', "test_task_groups": V6_TEST_GROUPS} | overrides)


def loaded(tmp_path: Path, text: str | None = None, name: str = "assignment.toml"):
    path = tmp_path / name
    path.write_text(text if text is not None else v6_text(), encoding="utf-8")
    return load_assignment(path)


def rows_of(tasks: tuple[str, ...]) -> list[dict]:
    """Four runs per task, two in experiment exp-0 (validation) and two in exp-1 (train)."""
    return as_v2(
        [
            row(task, f"{task}-{n}", f"exp-{n % 2}", plan=f"{task}-p{n}")
            for task in tasks
            for n in range(4)
        ]
    )


def test_the_experiment_names_sit_either_side_of_the_validation_share():
    share = validation_share(FRACTIONS)
    assert experiment_position("exp-0") < share < experiment_position("exp-1")


def test_the_hash_rule_picks_fix_duration_hours_and_fix_page_offset():
    """Sorted by sha256("split-v6:" + name), the first two of the four go to test."""

    def digest(name: str) -> str:
        return hashlib.sha256(f"split-v6:{name}".encode()).hexdigest()

    ordered = sorted(NEW_TASKS, key=digest)
    assert ordered == ["fix-duration-hours", "fix-page-offset", *NEW_TRAINING_TASKS[::-1]]
    assert [digest(name)[:12] for name in ordered[:2]] == ["016ad55cc879", "a9cc6d535717"]
    assert set(ordered[:2]) == set(NEW_TEST_TASKS)


def test_the_packaged_v6_assignment_adds_the_two_new_test_tasks_and_nothing_else():
    v5, v6 = load_assignment(PACKAGED_V5), load_assignment(PACKAGED_V6)
    assert (v5.version, v6.version) == ("split-v5", "split-v6")
    assert v5.test_task_groups == V5_TEST_TASKS
    assert v6.test_task_groups == (*V5_TEST_TASKS, *NEW_TEST_TASKS)
    assert not set(NEW_TRAINING_TASKS) & set(v6.test_task_groups)
    assert v6.feature_versions == v5.feature_versions == (V2,)
    assert v6.held_out_injection_methods == v5.held_out_injection_methods
    assert v6.held_out_protocol_version == v5.held_out_protocol_version
    assert v6.held_out_protocol_sha256 == v5.held_out_protocol_sha256
    parsed_v5 = tomllib.loads(PACKAGED_V5.read_text(encoding="utf-8"))
    parsed_v6 = tomllib.loads(PACKAGED_V6.read_text(encoding="utf-8"))
    for key in ("version", "test_task_groups"):
        del parsed_v5[key], parsed_v6[key]
    assert parsed_v6 == parsed_v5


def test_the_new_training_tasks_train_by_their_split_v1_hash_position():
    """Absent from the test groups, both land in train; neither is pushed to validation whole."""
    assert {task: assign(task, FRACTIONS) for task in NEW_TRAINING_TASKS} == {
        task: "train" for task in NEW_TRAINING_TASKS
    }


def test_the_v6_contract_selects_split_v6_and_keeps_v5_beside_it():
    v6, v5 = load_contract(V6_CONTRACT), load_contract(V5_CONTRACT)
    assert (v6.version, v6.status, v6.method) == ("eval-contract-v6", "accepted", "split-v6")
    assert (v5.version, v5.method) == ("eval-contract-v5", "split-v5")
    # 53d7fd29 identifies eval-contract-v5, which split-v5+c98bdd1fd1b1 (dataset v4) records.
    assert (v5.sha256, v6.sha256) == ("53d7fd29", V6_SHA256)
    assert v6.schema_version == v5.schema_version == "steps-v1.4"
    assert v6.assignment == PACKAGED_V6.resolve()
    assert v5.assignment == PACKAGED_V5.resolve()


def test_v6_changes_only_the_version_and_the_split_selection():
    v5 = tomllib.loads(V5_CONTRACT.read_text(encoding="utf-8"))
    v6 = tomllib.loads(V6_CONTRACT.read_text(encoding="utf-8"))
    changed = {
        ("version",): ("eval-contract-v5", "eval-contract-v6"),
        ("splits", "method"): ("split-v5", "split-v6"),
        ("splits", "assignment"): (
            "../data/src/agentwatch_data/split-assignment-v5.toml",
            "../data/src/agentwatch_data/split-assignment-v6.toml",
        ),
    }
    for (*tables, key), (old, new) in changed.items():
        table_v5, table_v6 = v5, v6
        for table in tables:
            table_v5, table_v6 = table_v5[table], table_v6[table]
        assert (table_v5.pop(key), table_v6.pop(key)) == (old, new)
    assert v6 == v5


def test_the_kept_overhead_evidence_v7_is_declared_for_eval_contract_v6():
    declaration = tomllib.loads(V7_OVERHEAD_EVIDENCE.read_text(encoding="utf-8"))
    assert declaration == {
        "version": "overhead-evidence-v7",
        "evaluation_contract": "eval-contract-v6",
        "acceptance_protocol": "instrumentation-overhead-acceptance-v4",
        "required": [
            {"protocol": protocol, "host_label": "rtx5070-laptop-wsl2"}
            for protocol in (
                "agent-overhead-v1",
                "resource-sampling-overhead-v1",
                "resource-sampling-overhead-v2",
            )
        ],
        "accepted": declaration["accepted"],
    }
    assert [entry["protocol"] for entry in declaration["accepted"]] == [
        "agent-overhead-v1",
        "resource-sampling-overhead-v1",
        "resource-sampling-overhead-v2",
    ]


def test_split_v6_is_partitioned_with_split_v3_rules():
    assert "split-v6" in METHODS
    assert PARTITIONS["split-v6"] is partition_v3
    assert checks_key("split-v6") == "split_v6_checks"


@pytest.mark.parametrize(
    "text",
    [
        v6_text(feature_versions=None),
        v6_text(feature_versions="[]"),
        v6_text(test_task_groups='["fix-page-offset", "fix-page-offset"]'),
        v6_text(extra="1"),
        v6_text().split("[held_out_protocol]")[0],
        v6_text(version='"split-v8"'),
    ],
)
def test_an_invalid_v6_assignment_is_rejected(tmp_path, text):
    with pytest.raises(AssignmentError):
        loaded(tmp_path, text)


def test_a_release_without_the_new_tasks_is_placed_as_split_v5_places_it(tmp_path):
    """The declared test groups with no rows place nothing; the split is not refused."""
    rows = rows_of((*TRAINING_TASKS, *RECORDED_TEST_TASKS))
    v5 = loaded(tmp_path, v5_text(), name="v5.toml")
    v5_groups, v5_members, v5_checks = partition_v3(rows, v5, FRACTIONS)
    v6_groups, v6_members, v6_checks = partition_v3(rows, loaded(tmp_path), FRACTIONS)
    assert v6_groups == v5_groups
    assert not set(NEW_TASKS) & set(v6_groups)
    assert v6_members == v5_members
    assert {r["task_group"] for r in v6_members["test"]} == set(RECORDED_TEST_TASKS)
    # Training tasks' exp-0 runs are in validation and their exp-1 runs in train.
    assert {(r["task_group"], r["experiment"]) for r in v6_members["validation"]} == {
        (task, "exp-0") for task in TRAINING_TASKS
    }
    assert {r["experiment"] for r in v6_members["train"]} == {"exp-1"}
    assert v6_checks == v5_checks


def test_the_new_test_tasks_go_to_test_whole_and_the_new_training_tasks_train(tmp_path):
    rows = rows_of((*TRAINING_TASKS, *RECORDED_TEST_TASKS, *NEW_TASKS))
    groups, members, checks = partition_v3(rows, loaded(tmp_path), FRACTIONS)
    training = (*TRAINING_TASKS, *NEW_TRAINING_TASKS)
    assert groups == {task: "train" for task in training} | {
        task: "test" for task in (*RECORDED_TEST_TASKS, *NEW_TEST_TASKS)
    }
    assert {r["task_group"] for r in members["test"]} == {*RECORDED_TEST_TASKS, *NEW_TEST_TASKS}
    assert {(r["task_group"], r["experiment"]) for r in members["validation"]} == {
        (task, "exp-0") for task in training
    }
    assert {r["task_group"] for r in members["train"]} == set(training)
    assert checks["independence"]["status"] == "passed"


def test_a_held_out_method_is_allowed_on_a_new_test_task_and_refused_on_a_new_training_task(
    tmp_path,
):
    assignment = loaded(tmp_path)
    flood = "prefill-flood-openai-chat-v1"
    test_row = row("fix-page-offset", "a", "exp-1", plan="p0", method=flood)
    _, members, _ = partition_v3(as_v2([test_row]), assignment, FRACTIONS)
    assert [r["run_id"] for r in members["test"]] == ["a"]
    training_row = row("fix-price-rounding", "b", "exp-1", plan="p1", method=flood)
    with pytest.raises(AssignmentError, match="does not declare as a test task"):
        partition_v3(as_v2([training_row]), assignment, FRACTIONS)


V6_CHECKS = {
    "validation_experiments": ["exp-0"],
    "excluded_feature_versions": {"step-features-v1": {"rows": 1, "runs": 1}},
    "held_out_evaluation": {"protocol_sha256": ["abc"]},
}


def split_file(tmp_path: Path, **checks) -> Path:
    document = {
        "release": "steps-v1.4+000000000000",
        "groups": {"fix-mean-empty": "train", "fix-config-precedence": "test"},
        "contract": {"group_key": "task_group"},
        "excluded_runs": [],
    } | checks
    path = tmp_path / "split.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_slices_read_split_v6_placement(tmp_path):
    release = tmp_path / "steps-v1.4+000000000000"
    assignment = load_slice_assignment(split_file(tmp_path, split_v6_checks=V6_CHECKS), release)
    assert assignment.validation_experiments == frozenset({"exp-0"})
    assert assignment.left_out_feature_versions == frozenset({"step-features-v1"})
    assert assignment.held_out_protocol_sha256 == frozenset({"abc"})


def test_slices_refuse_a_split_file_with_v5_and_v6_checks(tmp_path):
    release = tmp_path / "steps-v1.4+000000000000"
    path = split_file(tmp_path, split_v5_checks=V6_CHECKS, split_v6_checks=V6_CHECKS)
    with pytest.raises(SliceError, match="more than one"):
        load_slice_assignment(path, release)
