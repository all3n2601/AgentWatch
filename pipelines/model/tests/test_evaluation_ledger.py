"""The declared ledger of test-split evaluations and the report block built from it.

The committed ledger's entries are records of evaluations, read here as data; the rows are
synthetic, made only to name task groups.
"""

from pathlib import Path

import pytest
from agentwatch_model.contract import load_contract
from agentwatch_model.evaluation_ledger import (
    DEFAULT_LEDGER,
    DEVELOPMENT,
    HELD_OUT,
    LedgerError,
    load_ledger,
    recorded_uses,
)

MODEL_DIR = Path(__file__).resolve().parents[1]
SPLIT_V5_TASKS = ("fix-config-precedence", "fix-median-even", "fix-window-count")
LEDGER_TEXT = """
version = "test-split-uses-test"

[[evaluation]]
date = "2026-01-01"
split = "split-v9+aaaaaaaaaaaa"
contract = "eval-contract-v9"
test_task_groups = ["task-a"]
scored = "a synthetic model"
record = "nowhere"
"""


def rows(*task_groups: str) -> list[dict]:
    return [{"task_group": group, "task_id": f"{group}-r1"} for group in task_groups]


def ledger_file(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "test-split-uses.toml"
    path.write_text(text)
    return path


def test_every_kept_contract_caps_promotion_evaluations_per_test_split_at_five():
    for name in ("evaluation-contract-v3.toml", "evaluation-contract-v4.toml"):
        assert load_contract(MODEL_DIR / name).max_promotion_evaluations_per_test_split == 5
    assert load_contract().max_promotion_evaluations_per_test_split == 5


def test_the_committed_ledger_counts_split_v5_as_development_evidence():
    """split-v5's test tasks were scored by six recorded evaluations on split-v3 and split-v4, three
    on split-v6, split-v7 and split-v9 (which keep them), and twice on split-v5 itself; the ledger
    declares split-v5 not independent of the design."""
    ledger = load_ledger()
    uses = recorded_uses(ledger, Path("split-v5+c98bdd1fd1b1.json"), rows(*SPLIT_V5_TASKS), 5)

    assert uses["split"] == "split-v5+c98bdd1fd1b1"
    assert uses["test_task_groups"] == list(SPLIT_V5_TASKS)
    assert uses["recorded_on_this_split"] == 2
    assert uses["recorded_on_other_splits_sharing_test_tasks"] == 9
    assert uses["max_promotion_evaluations_per_test_split"] == 5
    assert uses["cap_enforced"] is False
    assert uses["evidence"] == DEVELOPMENT
    assert "first seen on split-v4's test rows" in uses["reasons"][0]
    assert uses["reasons"][1].startswith("9 recorded evaluations on other splits")
    assert [entry["split"] for entry in uses["recorded"]].count("split-v3+932b2df410a7") == 5
    assert uses["ledger"]["version"] == ledger.version


def test_split_v7_is_development_evidence_because_its_tasks_were_already_scored():
    tasks = (*SPLIT_V5_TASKS, "fix-duration-hours", "fix-page-offset")
    uses = recorded_uses(load_ledger(), Path("split-v7+8f30a508bba3.json"), rows(*tasks), 5)

    assert uses["recorded_on_this_split"] == 1
    assert uses["recorded_on_other_splits_sharing_test_tasks"] == 10
    assert uses["evidence"] == DEVELOPMENT
    assert any(
        reason.startswith("10 recorded evaluations on other splits") for reason in uses["reasons"]
    )


def test_split_v9_keeps_split_v7s_tasks_and_counts_its_own_evaluation():
    """split-v9 tests on split-v7's task groups; its 2026-12-06 evaluation is recorded on it, and
    the ten evaluations before it on other splits make it development evidence."""
    tasks = (*SPLIT_V5_TASKS, "fix-duration-hours", "fix-page-offset")
    uses = recorded_uses(load_ledger(), Path("split-v9+08abb3e976ce.json"), rows(*tasks), 5)

    assert uses["recorded_on_this_split"] == 1
    assert uses["recorded_on_other_splits_sharing_test_tasks"] == 10
    assert uses["evidence"] == DEVELOPMENT


def test_a_split_of_new_tasks_with_no_recorded_evaluation_is_held_out():
    uses = recorded_uses(load_ledger(), Path("split-v9+0123456789ab.json"), rows("new-task"), 5)
    assert uses["recorded_on_this_split"] == 0
    assert uses["recorded_on_other_splits_sharing_test_tasks"] == 0
    assert uses["evidence"] == HELD_OUT and uses["reasons"] == []


def test_a_new_split_that_keeps_an_evaluated_test_task_is_development(tmp_path):
    ledger = load_ledger(ledger_file(tmp_path, LEDGER_TEXT))
    uses = recorded_uses(ledger, Path("split-v10+bbbbbbbbbbbb.json"), rows("task-a", "task-b"), 5)
    assert uses["recorded_on_other_splits_sharing_test_tasks"] == 1
    assert uses["evidence"] == DEVELOPMENT
    assert "['task-a']" in uses["reasons"][0]


def test_a_split_at_the_cap_is_development_and_below_it_held_out(tmp_path):
    ledger = load_ledger(ledger_file(tmp_path, LEDGER_TEXT))
    split = Path("split-v9+aaaaaaaaaaaa.json")
    below = recorded_uses(ledger, split, rows("task-a"), 2)
    assert below["recorded_on_this_split"] == 1 and below["evidence"] == HELD_OUT
    at_cap = recorded_uses(ledger, split, rows("task-a"), 1)
    assert at_cap["evidence"] == DEVELOPMENT
    assert "reach the contract's cap of 1" in at_cap["reasons"][0]


def test_task_ids_stand_in_for_rows_without_a_task_group(tmp_path):
    ledger = load_ledger(ledger_file(tmp_path, LEDGER_TEXT))
    uses = recorded_uses(ledger, Path("split-v10+c.json"), [{"task_id": "task-a"}], 5)
    assert uses["test_task_groups"] == ["task-a"]
    assert uses["evidence"] == DEVELOPMENT


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (('version = "test-split-uses-test"', ""), "version"),
        (('test_task_groups = ["task-a"]', "test_task_groups = []"), "test_task_groups"),
        (('record = "nowhere"', ""), "record"),
        (("[[evaluation]]", "[evaluation]"), r"\[\[evaluation\]\]"),
        (('split = "split-v9+aaaaaaaaaaaa"', "split = 9"), "split"),
    ],
)
def test_a_malformed_ledger_is_refused_not_read_as_empty(tmp_path, change, message):
    with pytest.raises(LedgerError, match=message):
        load_ledger(ledger_file(tmp_path, LEDGER_TEXT.replace(*change)))


def test_a_ledger_without_evaluations_or_with_a_reasonless_declaration_is_refused(tmp_path):
    with pytest.raises(LedgerError, match="at least one"):
        load_ledger(ledger_file(tmp_path, 'version = "v"\n'))
    declared = LEDGER_TEXT + '\n[[not_independent]]\nsplit = "split-v9"\n'
    with pytest.raises(LedgerError, match="reason"):
        load_ledger(ledger_file(tmp_path, declared))
    with pytest.raises(LedgerError, match="Cannot read"):
        load_ledger(tmp_path / "missing.toml")


def test_the_default_ledger_is_the_committed_file():
    assert DEFAULT_LEDGER == MODEL_DIR / "test-split-uses.toml"
