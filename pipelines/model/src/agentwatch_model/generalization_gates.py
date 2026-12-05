"""The contract's two dataset generalization gates: unseen tasks and a held-out injection method.

Both are judged from the rows of the frozen split the model was trained and scored on, read
generically: task groups and injection methods come from the rows, never from a hard-coded task,
method or split method, so the same code serves every split method that groups by task.

- `unseen_tasks`: the test split must share no task group with training or validation
  (`require_unseen_tasks`), and generalization to unseen tasks needs more than one task group in
  test and in training (the contract's `[splits]` note). Sharing is a fail; too few groups is
  inconclusive. A pass is a disjointness check, not a quality check, and the gate says so.
- `held_out_injection_method`: at least `held_out_injection_methods` injection methods must
  appear only in the test split, each with contended labeled test rows whose every class
  training also learned from another method. Too few methods only in test is a fail; methods
  only in test that cannot be judged (no contended label, or a class training never learned)
  are inconclusive. This is the contract's count, not the split's own `held_out` check, which
  requires every method its assignment lists.

The contract sets no per-task-group or per-method threshold, so the metrics reported for each
test group and held-out method describe the result and decide nothing; a threshold on them
would need a new contract version. Predictions are scored like the four-class metrics: on
single-class steps, joint-only mixed steps never scored.
"""

from collections.abc import Iterable

from agentwatch_data.split_assignment import MIXED, group_of, row_methods

from agentwatch_model.contract import Contract
from agentwatch_model.metrics import class_scores, confusion_matrix, macro_f1, macro_f1_all_classes
from agentwatch_model.mixed import scored_rows, single_class

# The contract's [splits] note: evaluating unseen tasks needs more than one task group per split.
MIN_TASK_GROUPS_PER_SPLIT = 2
NO_RESOURCE = "none"
GROUP_SOURCE = "task_group, or task_id for a row without one"
METRICS_NOTE = (
    "Reported, not gated: the contract sets no per-group or per-method threshold. Single-class "
    "steps only; joint-only mixed steps are never scored."
)
UNSEEN_TASKS_CHECK = (
    "Disjointness only: the test split shares no task group with training or validation, and "
    "test and training each hold at least two task groups. A pass says nothing about accuracy "
    "on the unseen groups; per_test_task_group reports that, ungated."
)


def subset_metrics(
    contract: Contract, rows: list[dict], model_labels: list[str], rule_labels: list[str]
) -> dict:
    """Model and rule macro F1 and per-class recall on a subset of the scored rows."""
    kept, kept_model = scored_rows(rows, model_labels)
    _, kept_rules = scored_rows(rows, rule_labels)
    view, view_model = single_class(kept, kept_model)
    _, view_rules = single_class(kept, kept_rules)
    truth = [row["label_resource"] for row in view]
    scores = {
        source: class_scores(confusion_matrix(truth, predictions))
        for source, predictions in (("model", view_model), ("rules", view_rules))
    }
    # Support counts the true labels, so it is the same for the model and the rules.
    present = [name for name in contract.classes if scores["model"][name]["support"] > 0]
    result: dict = {
        "steps": len(kept),
        "single_class_steps": len(view),
        "support": {name: scores["model"][name]["support"] for name in present},
    }
    for source, source_scores in scores.items():
        result[source] = {
            "macro_f1_all_classes": macro_f1_all_classes(source_scores, contract.classes),
            "macro_f1_defined_classes": macro_f1(source_scores),
            "recall": {name: source_scores[name]["recall"] for name in present},
        }
    return result


def select(
    rows: list[dict], model_labels: list[str], rule_labels: list[str], keep: list[bool]
) -> tuple[list[dict], list[str], list[str]]:
    chosen = [i for i, flag in enumerate(keep) if flag]
    return (
        [rows[i] for i in chosen],
        [model_labels[i] for i in chosen],
        [rule_labels[i] for i in chosen],
    )


def groups(rows: Iterable[dict]) -> set[str]:
    return {group_of(row) for row in rows}


def unseen_tasks_gate(
    contract: Contract,
    splits: dict[str, list[dict]],
    model_labels: list[str],
    rule_labels: list[str],
) -> dict:
    """Whether the test split holds only unseen tasks, with enough groups to mean anything.

    `splits` holds the train, validation and test rows; the labels are the test predictions in
    test-row order.
    """
    test = splits["test"]
    trained, validated, tested = groups(splits["train"]), groups(splits["validation"]), groups(test)
    shared = sorted(tested & (trained | validated))
    per_group = {}
    for name in sorted(tested):
        subset = select(test, model_labels, rule_labels, [group_of(row) == name for row in test])
        per_group[name] = subset_metrics(contract, *subset)
    gate = {
        "check": UNSEEN_TASKS_CHECK,
        "group_source": GROUP_SOURCE,
        "train_task_groups": sorted(trained),
        "validation_task_groups": sorted(validated),
        "test_task_groups": sorted(tested),
        "shared_with_training": shared,
        "min_task_groups_per_split": MIN_TASK_GROUPS_PER_SPLIT,
        "per_test_task_group": per_group,
        "metrics_note": METRICS_NOTE,
    }
    if not test:
        return gate | {"outcome": "inconclusive", "reason": "The test split has no rows."}
    if shared:
        reason = f"The test split shares task groups with training or validation: {shared}"
        return gate | {"outcome": "fail", "reason": reason}
    if len(tested) < MIN_TASK_GROUPS_PER_SPLIT or len(trained) < MIN_TASK_GROUPS_PER_SPLIT:
        reason = (
            f"{len(tested)} task group(s) in test ({', '.join(sorted(tested))}) and "
            f"{len(trained)} in training ({', '.join(sorted(trained))}); evaluating unseen tasks "
            f"needs at least {MIN_TASK_GROUPS_PER_SPLIT} in each"
        )
        return gate | {"outcome": "inconclusive", "reason": reason}
    return gate | {"outcome": "pass"}


def methods_of(rows: Iterable[dict]) -> set[str]:
    """Every injection method the rows used; a mixed method counts as each of its parts."""
    return set().union(*(row_methods(row) for row in rows))


def contended_classes(rows: Iterable[dict], contract: Contract) -> set[str]:
    """The resource classes the rows are labeled with, other than none and mixed."""
    return {row["label_resource"] for row in rows} & (set(contract.classes) - {NO_RESOURCE, MIXED})


def held_out_method_entry(
    contract: Contract,
    method: str,
    test: list[dict],
    model_labels: list[str],
    rule_labels: list[str],
    learned: set[str],
) -> dict:
    """One method found only in test: whether it can judge generalization, and its metrics."""
    keep = [method in row_methods(row) for row in test]
    rows, model, rules = select(test, model_labels, rule_labels, keep)
    classes = contended_classes(rows, contract)
    unlearned = sorted(classes - learned)
    if not classes:
        reason = "its test rows carry no contended label to contrast with training"
    elif unlearned:
        reason = f"training learned no other method for its classes {unlearned}"
    else:
        reason = None
    return {
        "counts": reason is None,
        "reason": reason,
        "contended_classes": sorted(classes),
        "metrics": subset_metrics(contract, rows, model, rules),
    }


def missing_methods(splits: dict[str, list[dict]]) -> list[str]:
    return [
        name
        for name, rows in splits.items()
        if any(r.get("injection_method") is None for r in rows)
    ]


def held_out_injection_method_gate(
    contract: Contract,
    splits: dict[str, list[dict]],
    model_labels: list[str],
    rule_labels: list[str],
) -> dict:
    """The contract's held-out injection method count, judged on the split's rows.

    `splits` holds the train, validation and test rows; the labels are the test predictions in
    test-row order.
    """
    required = contract.held_out_injection_methods
    gate: dict = {"required": required, "metrics_note": METRICS_NOTE}
    unrecorded = missing_methods(splits)
    if unrecorded:
        reason = f"Rows of the {', '.join(unrecorded)} split(s) do not record injection_method"
        return gate | {"outcome": "inconclusive", "reason": reason}
    test = splits["test"]
    outside_test = methods_of(splits["train"]) | methods_of(splits["validation"])
    only_in_test = sorted(methods_of(test) - outside_test)
    # Classes training learned from injected rows; none of them uses a test-only method.
    learned = contended_classes((row for row in splits["train"] if row_methods(row)), contract)
    entries = {
        method: held_out_method_entry(contract, method, test, model_labels, rule_labels, learned)
        for method in only_in_test
    }
    counted = [method for method, entry in entries.items() if entry["counts"]]
    gate |= {
        "test_methods": sorted(methods_of(test)),
        "train_and_validation_methods": sorted(outside_test),
        "trained_contended_classes": sorted(learned),
        "only_in_test": only_in_test,
        "counted": counted,
        "methods": entries,
    }
    if len(counted) >= required:
        return gate | {"outcome": "pass"}
    if len(only_in_test) < required:
        reason = (
            f"{len(only_in_test)} of {required} required injection method(s) appear only in the "
            "test split"
        )
        return gate | {"outcome": "fail", "reason": reason}
    unjudged = "; ".join(
        f"{method}: {entry['reason']}" for method, entry in entries.items() if not entry["counts"]
    )
    reason = (
        f"{len(counted)} of {required} required injection method(s) only in test can be judged "
        f"({unjudged})"
    )
    return gate | {"outcome": "inconclusive", "reason": reason}
