"""The unseen-tasks and held-out-injection-method gates on synthetic split rows.

Task groups and injection methods here are made-up names; no row is recorded evidence.
"""

from dataclasses import replace

import pytest
from agentwatch_attribution.rules import DEFAULT_RULES, load_rules
from agentwatch_model.comparison import MODEL_NOT_EVALUATED, build_model_report
from agentwatch_model.contract import DEFAULT_CONTRACT, load_contract
from agentwatch_model.generalization_gates import (
    held_out_injection_method_gate,
    unseen_tasks_gate,
)
from rule_fixtures import row

CPU_HOG, NEW_CPU, IO_FLOOD = "synthetic-cpu-hog", "synthetic-new-cpu", "synthetic-io-flood"


@pytest.fixture(scope="module")
def contract():
    return replace(load_contract(DEFAULT_CONTRACT), min_test_steps_per_class=1, min_clean_steps=2)


def step(label: str, group: str, method: str = "none") -> dict:
    condition = "clean" if method == "none" else "contended"
    run = f"{group}-{method}"
    return row(label, condition, group, run_id=run) | {
        "task_group": group,
        "injection_method": method,
    }


def task(group: str, method: str = CPU_HOG, label: str = "cpu_sandbox") -> list[dict]:
    """A clean step and a contended step of one task group."""
    return [step("none", group), step(label, group, method)]


def judge(gate, contract, train, validation, test):
    """The gate with a model that predicts every test label and rules that always say none."""
    labels = [r["label_resource"] for r in test]
    splits = {"train": train, "validation": validation, "test": test}
    return gate(contract, splits, labels, ["none"] * len(test))


# --- unseen_tasks ----------------------------------------------------------------------------


def test_unseen_tasks_pass_with_two_unseen_test_groups_and_two_training_groups(contract):
    train = task("train-a") + task("train-b")
    gate = judge(
        unseen_tasks_gate, contract, train, task("train-a"), task("test-c") + task("test-d")
    )
    assert gate["outcome"] == "pass" and gate["shared_with_training"] == []
    # A pass is a disjointness check, and the gate says so.
    assert gate["check"].startswith("Disjointness only:")
    assert gate["test_task_groups"] == ["test-c", "test-d"]
    per_group = gate["per_test_task_group"]["test-c"]
    assert per_group["steps"] == 2 and per_group["support"] == {"none": 1, "cpu_sandbox": 1}
    assert per_group["model"]["recall"] == {"none": 1.0, "cpu_sandbox": 1.0}
    assert per_group["rules"]["recall"] == {"none": 1.0, "cpu_sandbox": 0.0}


def test_unseen_tasks_fail_when_test_shares_a_task_group_with_training(contract):
    train = task("train-a") + task("train-b")
    gate = judge(unseen_tasks_gate, contract, train, [], task("train-b") + task("test-c"))
    assert gate["outcome"] == "fail" and gate["shared_with_training"] == ["train-b"]


def test_unseen_tasks_fail_when_test_shares_a_task_group_with_validation(contract):
    train = task("train-a") + task("train-b")
    gate = judge(unseen_tasks_gate, contract, train, task("valid-v"), task("valid-v") + task("x"))
    assert gate["outcome"] == "fail" and gate["shared_with_training"] == ["valid-v"]


def test_unseen_tasks_are_inconclusive_with_one_test_group(contract):
    train = task("train-a") + task("train-b")
    gate = judge(unseen_tasks_gate, contract, train, [], task("test-c"))
    assert gate["outcome"] == "inconclusive" and "1 task group(s) in test" in gate["reason"]


def test_unseen_tasks_are_inconclusive_with_one_training_group(contract):
    gate = judge(unseen_tasks_gate, contract, task("train-a"), [], task("t-c") + task("t-d"))
    assert gate["outcome"] == "inconclusive" and "1 in training (train-a)" in gate["reason"]


def test_unseen_tasks_are_inconclusive_without_test_rows(contract):
    gate = judge(unseen_tasks_gate, contract, task("train-a") + task("train-b"), [], [])
    assert gate["outcome"] == "inconclusive" and "no rows" in gate["reason"]


def test_rows_without_a_task_group_are_grouped_by_task_id(contract):
    train = [row("none", task_id="task-1"), row("none", task_id="task-2")]
    test = [row("none", task_id="task-1"), row("none", task_id="task-3")]
    gate = judge(unseen_tasks_gate, contract, train, [], test)
    assert gate["outcome"] == "fail" and gate["shared_with_training"] == ["task-1"]


# --- held_out_injection_method ---------------------------------------------------------------


def test_a_method_only_in_test_whose_class_training_learned_passes(contract):
    test = task("test-c", NEW_CPU) + task("test-c", CPU_HOG)
    gate = judge(held_out_injection_method_gate, contract, task("train-a"), [], test)
    assert gate["outcome"] == "pass" and gate["counted"] == [NEW_CPU]
    entry = gate["methods"][NEW_CPU]
    assert entry["contended_classes"] == ["cpu_sandbox"]
    assert entry["metrics"]["support"] == {"cpu_sandbox": 1}


def test_no_method_only_in_test_fails(contract):
    gate = judge(held_out_injection_method_gate, contract, task("train-a"), [], task("test-c"))
    assert gate["outcome"] == "fail" and "0 of 1" in gate["reason"]
    assert gate["test_methods"] == [CPU_HOG] and gate["only_in_test"] == []


def test_a_method_also_in_validation_is_not_held_out(contract):
    validation = task("train-a", NEW_CPU)
    gate = judge(
        held_out_injection_method_gate, contract, task("train-a"), validation, task("t", NEW_CPU)
    )
    assert gate["outcome"] == "fail" and gate["only_in_test"] == []


def test_a_held_out_method_without_contended_labels_is_inconclusive(contract):
    test = [step("none", "test-c", NEW_CPU)]
    gate = judge(held_out_injection_method_gate, contract, task("train-a"), [], test)
    assert gate["outcome"] == "inconclusive" and "no contended label" in gate["reason"]


def test_a_held_out_method_of_a_class_training_never_learned_is_inconclusive(contract):
    test = task("test-c", IO_FLOOD, label="retrieval")
    gate = judge(held_out_injection_method_gate, contract, task("train-a"), [], test)
    assert gate["outcome"] == "inconclusive"
    assert "training learned no other method for its classes ['retrieval']" in gate["reason"]


def test_mixed_methods_count_each_part(contract):
    mixed = step("cpu_sandbox", "test-c", f"{CPU_HOG}+{NEW_CPU}")
    gate = judge(held_out_injection_method_gate, contract, task("train-a"), [], [mixed])
    assert gate["only_in_test"] == [NEW_CPU] and gate["outcome"] == "pass"


def test_the_required_count_comes_from_the_contract(contract):
    two = replace(contract, held_out_injection_methods=2)
    test = task("test-c", NEW_CPU) + [step("none", "test-c", IO_FLOOD)]
    gate = judge(held_out_injection_method_gate, two, task("train-a"), [], test)
    assert gate["outcome"] == "inconclusive" and "1 of 2" in gate["reason"]
    gate = judge(held_out_injection_method_gate, two, task("train-a"), [], task("t", NEW_CPU))
    assert gate["outcome"] == "fail" and "1 of 2" in gate["reason"]


def test_rows_without_injection_method_are_inconclusive(contract):
    test = [row("cpu_sandbox", "contended", "test-c")]
    gate = judge(held_out_injection_method_gate, contract, task("train-a"), [], test)
    assert gate["outcome"] == "inconclusive" and "test" in gate["reason"]


# --- Regression: data shaped like dataset v1 under split-v3 still blocks promotion -----------


def test_dataset_v1_shaped_data_still_blocks_promotion(contract):
    """One training task group, one test task group, and no row of a held-out method."""
    rules = load_rules(DEFAULT_RULES)
    train = task("train-task") + task("train-task", IO_FLOOD, "retrieval")
    validation = task("train-task")
    test = task("test-task") + task("test-task") + task("test-task", IO_FLOOD, "retrieval")
    labels = [r["label_resource"] for r in test]
    report = build_model_report(
        contract,
        rules,
        {"version": "training-v1+synthetic"},
        train,
        test,
        labels,
        [r["label_excess_fraction"] for r in test],
        [rules.predict(r) for r in test],
        validation=validation,
        evaluation=True,
        resamples=10,
        seed=0,
    )
    gates = report["gates"]
    assert gates["unseen_tasks"]["outcome"] == "inconclusive"
    assert gates["held_out_injection_method"]["outcome"] == "fail"
    for name in ("instrumentation_overhead", "attribution_latency"):
        assert gates[name] == {"outcome": "not_evaluated", "reason": MODEL_NOT_EVALUATED[name]}
    assert report["summary"]["blocks_promotion"] is True
