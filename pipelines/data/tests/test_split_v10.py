"""split-v10: split-v9 with five fresh test tasks and split-v9's test groups retired (ADR 0026).

Every row here is synthetic; no release holds the five new tasks yet. The tests check that the
packaged assignment changes only the test task groups and adds the retired ones, that a retired
group's rows go to no split and are counted, that split-v10's train and validation rows are
split-v9's less the new tasks' rows (exactly split-v9's on a release without them), that a
held-out method on a retired group is not refused, and that split-v9 and earlier retire nothing.
"""

import tomllib
from pathlib import Path

import pytest
from agentwatch_data.slices import EXCLUDED, UNASSIGNED
from agentwatch_data.slices import load_assignment as load_slice_assignment
from agentwatch_data.split_assignment import (
    AssignmentError,
    load_assignment,
    partition_v3,
)
from agentwatch_data.splits import METHODS, PARTITIONS, checks_key, load_contract
from test_split_v3 import FRACTIONS, row
from test_split_v4 import TRAINING_TASKS
from test_split_v6 import NEW_TRAINING_TASKS, rows_of
from test_split_v7 import LIVE_CONTRACT, split_file
from test_split_v9 import PACKAGED_V9, V5, V9_CONTRACT, as_v5, v9_text

ROOT = Path(__file__).resolve().parents[3]
PACKAGED_V10 = ROOT / "pipelines/data/src/agentwatch_data/split-assignment-v10.toml"
V10_CONTRACT = ROOT / "pipelines/model/evaluation-contract-v10.toml"
TASK_FIXTURES = ROOT / "services/agent/src/agentwatch_agent/task_fixtures"
# split-v9's five test task groups, which split-v10 retires.
RETIRED_TASKS = (
    "fix-window-count",
    "fix-median-even",
    "fix-config-precedence",
    "fix-duration-hours",
    "fix-page-offset",
)
# The five tasks added on 2026-12-06 (commit 89cdf04) and declared test before any was recorded.
FRESH_TEST_TASKS = (
    "fix-festival-days",
    "fix-title-sort",
    "fix-basket-default",
    "fix-phone-digits",
    "fix-timeout-units",
)
TRAIN_TASKS = (*TRAINING_TASKS, *NEW_TRAINING_TASKS)
HELD_OUT_METHOD = "prefill-flood-openai-chat-v1"


def toml_list(names: tuple[str, ...]) -> str:
    return "[" + ", ".join(f'"{name}"' for name in names) + "]"


def v10_text(**overrides) -> str:
    return v9_text(
        **{
            "version": '"split-v10"',
            "test_task_groups": toml_list(FRESH_TEST_TASKS),
            "retired_task_groups": toml_list(RETIRED_TASKS),
        }
        | overrides
    )


def loaded(tmp_path: Path, text: str | None = None, name: str = "assignment.toml"):
    path = tmp_path / name
    path.write_text(text if text is not None else v10_text(), encoding="utf-8")
    return load_assignment(path)


def v5_rows(tasks: tuple[str, ...]) -> list[dict]:
    return as_v5(rows_of(tasks))


def run_ids(members: dict[str, list[dict]], split: str) -> list[str]:
    return [r["run_id"] for r in members[split]]


def counts(rows: list[dict], group: str) -> dict[str, int]:
    rows = [r for r in rows if r["task_group"] == group]
    return {"rows": len(rows), "runs": len({r["run_id"] for r in rows})}


def test_the_packaged_v10_assignment_is_v9_with_fresh_test_tasks_and_v9s_retired():
    v9, v10 = load_assignment(PACKAGED_V9), load_assignment(PACKAGED_V10)
    assert (v9.version, v10.version) == ("split-v9", "split-v10")
    assert v10.test_task_groups == FRESH_TEST_TASKS
    assert v10.retired_task_groups == v9.test_task_groups == RETIRED_TASKS
    assert v9.retired_task_groups == ()
    assert v10.feature_versions == v9.feature_versions == (V5,)
    assert v10.held_out_injection_methods == v9.held_out_injection_methods
    assert v10.held_out_protocol_version == v9.held_out_protocol_version
    assert v10.held_out_protocol_sha256 == v9.held_out_protocol_sha256
    parsed_v9 = tomllib.loads(PACKAGED_V9.read_text(encoding="utf-8"))
    parsed_v10 = tomllib.loads(PACKAGED_V10.read_text(encoding="utf-8"))
    for key in ("version", "test_task_groups"):
        del parsed_v9[key], parsed_v10[key]
    assert parsed_v10.pop("retired_task_groups") == list(RETIRED_TASKS)
    assert parsed_v10 == parsed_v9


def test_the_fresh_test_tasks_are_agent_tasks_and_none_was_a_training_task():
    for task in FRESH_TEST_TASKS:
        assert (TASK_FIXTURES / task / "task.toml").is_file(), task
    assert not set(FRESH_TEST_TASKS) & {*TRAIN_TASKS, *RETIRED_TASKS}


def test_the_proposed_v10_contract_changes_only_v9s_version_and_split():
    live, v9, v10 = (load_contract(path) for path in (LIVE_CONTRACT, V9_CONTRACT, V10_CONTRACT))
    assert (live.version, live.method) == ("eval-contract-v7", "split-v7")
    assert (v9.version, v9.status, v9.method) == ("eval-contract-v9", "proposed", "split-v9")
    assert (v10.version, v10.status, v10.method) == ("eval-contract-v10", "proposed", "split-v10")
    assert v10.assignment == PACKAGED_V10.resolve()
    assert v9.assignment == PACKAGED_V9.resolve()
    parsed_v9 = tomllib.loads(V9_CONTRACT.read_text(encoding="utf-8"))
    parsed_v10 = tomllib.loads(V10_CONTRACT.read_text(encoding="utf-8"))
    changed = {
        ("version",): ("eval-contract-v9", "eval-contract-v10"),
        ("splits", "method"): ("split-v9", "split-v10"),
        ("splits", "assignment"): (
            "../data/src/agentwatch_data/split-assignment-v9.toml",
            "../data/src/agentwatch_data/split-assignment-v10.toml",
        ),
    }
    for (*tables, key), (old, new) in changed.items():
        table_v9, table_v10 = parsed_v9, parsed_v10
        for table in tables:
            table_v9, table_v10 = table_v9[table], table_v10[table]
        assert (table_v9.pop(key), table_v10.pop(key)) == (old, new)
    # Every threshold, the schema and the reported metric are unchanged.
    assert parsed_v10 == parsed_v9


def test_split_v10_is_partitioned_with_split_v3_rules():
    assert "split-v10" in METHODS
    assert PARTITIONS["split-v10"] is partition_v3
    assert checks_key("split-v10") == "split_v10_checks"


@pytest.mark.parametrize(
    "text",
    [
        v10_text(retired_task_groups=None),
        v10_text(retired_task_groups='"fix-window-count"'),
        v10_text(retired_task_groups='["fix-window-count", "fix-window-count"]'),
        v10_text(retired_task_groups='["fix-window-count", ""]'),
        v10_text(retired_task_groups='["fix-window-count+fix-page-offset"]'),
        v10_text(retired_task_groups="[1]"),
        # A retired group may not also be a test group.
        v10_text(retired_task_groups='["fix-window-count", "fix-title-sort"]'),
        v10_text(feature_versions="[]"),
        v10_text(extra="1"),
    ],
)
def test_an_invalid_v10_assignment_is_rejected(tmp_path, text):
    with pytest.raises(AssignmentError):
        loaded(tmp_path, text)


def test_a_retired_test_group_is_named_in_the_refusal(tmp_path):
    text = v10_text(retired_task_groups='["fix-window-count", "fix-title-sort"]')
    with pytest.raises(AssignmentError, match=r"\['fix-title-sort'\] are also test_task_groups"):
        loaded(tmp_path, text)


@pytest.mark.parametrize("version", ["split-v3", "split-v7", "split-v9"])
def test_earlier_versions_do_not_accept_retired_groups(tmp_path, version):
    text = v9_text(version=f'"{version}"', retired_task_groups=toml_list(RETIRED_TASKS))
    with pytest.raises(AssignmentError, match="keys must be"):
        loaded(tmp_path, text)


def test_an_empty_retired_list_retires_nothing(tmp_path):
    assignment = loaded(tmp_path, v10_text(retired_task_groups="[]"))
    assert assignment.retired_task_groups == ()
    rows = v5_rows((*TRAINING_TASKS, "fix-window-count"))
    groups, _, checks = partition_v3(rows, assignment, FRACTIONS)
    assert "fix-window-count" in groups
    assert checks["retired_task_groups"] == {}


def test_retired_rows_go_to_no_split_and_are_counted(tmp_path):
    rows = v5_rows((*TRAIN_TASKS, *RETIRED_TASKS[:3], *FRESH_TEST_TASKS))
    groups, members, checks = partition_v3(rows, loaded(tmp_path), FRACTIONS)
    kept = [r for split in members.values() for r in split]
    assert not set(RETIRED_TASKS) & set(groups)
    assert not set(RETIRED_TASKS) & {r["task_group"] for r in kept}
    # Every declared retired group is listed, with zeros for the two the release does not hold.
    assert checks["retired_task_groups"] == {
        group: counts(rows, group) for group in sorted(RETIRED_TASKS)
    }
    assert checks["retired_task_groups"]["fix-page-offset"] == {"rows": 0, "runs": 0}
    retired = sum(n["rows"] for n in checks["retired_task_groups"].values())
    assert len(kept) + retired == len(rows)
    assert checks["independence"]["status"] == "passed"


def test_rows_of_another_feature_definition_on_a_retired_group_are_counted_once(tmp_path):
    other = rows_of(("fix-window-count",))  # step-features-v2 rows
    rows = [*v5_rows(TRAIN_TASKS), *other]
    _, _, checks = partition_v3(rows, loaded(tmp_path), FRACTIONS)
    assert checks["excluded_feature_versions"] == {
        "step-features-v2": counts(other, "fix-window-count")
    }
    assert checks["retired_task_groups"]["fix-window-count"] == {"rows": 0, "runs": 0}


def test_without_the_fresh_tasks_train_and_validation_are_exactly_split_v9s(tmp_path):
    """Every release recorded before split-v10 holds no row of the five new tasks."""
    rows = v5_rows((*TRAIN_TASKS, *RETIRED_TASKS))
    v9_groups, v9_members, _ = partition_v3(
        rows, loaded(tmp_path, v9_text(), name="v9.toml"), FRACTIONS
    )
    v10_groups, v10_members, _ = partition_v3(rows, loaded(tmp_path), FRACTIONS)
    for split in ("train", "validation"):
        assert run_ids(v10_members, split) == run_ids(v9_members, split), split
        assert v10_members[split] == v9_members[split]
    assert run_ids(v10_members, "validation")  # validation is not empty
    assert {r["task_group"] for r in v9_members["test"]} == set(RETIRED_TASKS)
    assert v10_members["test"] == []
    assert v10_groups == {g: s for g, s in v9_groups.items() if g not in RETIRED_TASKS}


def test_with_the_fresh_tasks_train_and_validation_are_split_v9s_less_their_rows(tmp_path):
    rows = v5_rows((*TRAIN_TASKS, *RETIRED_TASKS, *FRESH_TEST_TASKS))
    _, v9_members, _ = partition_v3(rows, loaded(tmp_path, v9_text(), name="v9.toml"), FRACTIONS)
    v10_groups, v10_members, _ = partition_v3(rows, loaded(tmp_path), FRACTIONS)
    for split in ("train", "validation"):
        v9_kept = [r for r in v9_members[split] if r["task_group"] not in FRESH_TEST_TASKS]
        assert v10_members[split] == v9_kept, split
    # split-v9 does not declare the new tasks, so it trains or validates on them by hash.
    v9_placed = {r["task_group"] for split in ("train", "validation") for r in v9_members[split]}
    assert set(FRESH_TEST_TASKS) <= v9_placed
    # split-v10 tests on the new tasks' rows and nothing else.
    fresh = sorted(r["run_id"] for r in rows if r["task_group"] in FRESH_TEST_TASKS)
    assert sorted(run_ids(v10_members, "test")) == fresh
    assert {v10_groups[task] for task in FRESH_TEST_TASKS} == {"test"}


def test_a_held_out_method_on_a_retired_group_is_left_out_not_refused(tmp_path):
    flood = [
        row(group, f"{group}-flood", "exp-9", method=HELD_OUT_METHOD, plan=f"{group}-pf")
        for group in ("fix-median-even", "fix-page-offset")
    ]
    rows = [*v5_rows(TRAIN_TASKS), *as_v5(flood)]
    groups, members, checks = partition_v3(rows, loaded(tmp_path), FRACTIONS)
    kept = [r for split in members.values() for r in split]
    assert not {r["run_id"] for r in kept} & {r["run_id"] for r in flood}
    assert checks["retired_task_groups"]["fix-median-even"] == {"rows": 1, "runs": 1}
    # With no held-out row in test, the hold-out check is not met rather than refused.
    assert checks["held_out"]["status"] == "not_met"
    assert set(groups) == set(TRAIN_TASKS)


def test_a_held_out_method_on_a_fresh_test_task_goes_to_test(tmp_path):
    flood = row("fix-title-sort", "title-flood", "exp-9", method=HELD_OUT_METHOD, plan="tf")
    rows = [*v5_rows(TRAIN_TASKS), *as_v5([flood])]
    _, members, _ = partition_v3(rows, loaded(tmp_path), FRACTIONS)
    assert run_ids(members, "test") == ["title-flood"]


def test_a_held_out_method_on_a_training_task_is_still_refused(tmp_path):
    flood = row("fix-mean-empty", "mean-flood", "exp-9", method=HELD_OUT_METHOD, plan="mf")
    rows = [*v5_rows(TRAIN_TASKS), *as_v5([flood])]
    with pytest.raises(AssignmentError, match="does not declare as a test task"):
        partition_v3(rows, loaded(tmp_path), FRACTIONS)


def test_split_v9_retires_nothing_and_records_no_retired_groups(tmp_path):
    rows = v5_rows((*TRAIN_TASKS, *RETIRED_TASKS))
    groups, members, checks = partition_v3(rows, load_assignment(PACKAGED_V9), FRACTIONS)
    assert "retired_task_groups" not in checks
    assert {r["task_group"] for r in members["test"]} == set(RETIRED_TASKS)
    assert sum(len(split) for split in members.values()) == len(rows)
    assert {groups[task] for task in RETIRED_TASKS} == {"test"}


def test_slices_leave_retired_groups_out(tmp_path):
    checks = {
        "validation_experiments": ["exp-0"],
        "excluded_feature_versions": {},
        "held_out_evaluation": {"protocol_sha256": []},
        "retired_task_groups": {"fix-config-precedence": {"rows": 4, "runs": 4}},
    }
    release = tmp_path / "steps-v1.5+000000000000"
    path = split_file(tmp_path, split_v10_checks=checks)
    assignment = load_slice_assignment(path, release)
    assert assignment.retired_groups == frozenset({"fix-config-precedence"})
    base = {"run_id": "r", "experiment": "exp-1", "feature_version": V5}
    assert assignment.split_of(base | {"task_group": "fix-config-precedence"}) == EXCLUDED
    assert assignment.split_of(base | {"task_group": "fix-mean-empty"}) == "train"
    assert assignment.split_of(base | {"task_group": "fix-other"}) == UNASSIGNED


def test_slices_of_an_earlier_split_file_retire_nothing(tmp_path):
    checks = {
        "validation_experiments": [],
        "excluded_feature_versions": {},
        "held_out_evaluation": {"protocol_sha256": []},
    }
    release = tmp_path / "steps-v1.5+000000000000"
    assignment = load_slice_assignment(split_file(tmp_path, split_v9_checks=checks), release)
    assert assignment.retired_groups == frozenset()
    row_of_test_task = {"run_id": "r", "task_group": "fix-config-precedence"}
    assert assignment.split_of(row_of_test_task) == "test"
