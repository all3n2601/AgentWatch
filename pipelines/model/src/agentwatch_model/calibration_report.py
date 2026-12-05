"""The M04 report: calibrated confidence and abstention scored once on the test split.

The temperature and abstention threshold come from validation only (calibration.py). Gates
calibration cannot change, such as the regression error and the split's unseen-tasks and
held-out-method gates, are carried from the M03 candidates report, and the overhead and latency
gates are judged here from declared evidence (evidence_gates), so this report holds every
contract gate for promotion checks. An abstention counts as a miss everywhere the contract
scores predictions. Mixed steps follow mixed-scoring-v1: a
prediction is correct when it names any confirmed resource, the four-class metrics cover
single-class steps only, and joint-only steps are reported apart and never scored.
"""

from dataclasses import dataclass

from agentwatch_data.splits import is_member

from agentwatch_model.calibration import (
    CalibrationConfig,
    abstaining_scores,
    abstention_rates,
    rate,
    top_label_ece,
)
from agentwatch_model.comparison import gain_gate, mixed_gain_gate
from agentwatch_model.contract import Contract
from agentwatch_model.features import FEATURES, missing_by_class
from agentwatch_model.metrics import class_scores, confusion_matrix, macro_f1, macro_f1_all_classes
from agentwatch_model.mixed import is_joint_only, is_mixed, mixed_summary
from agentwatch_model.report import clean_gates, summary

METHOD = "temperature_scaling"
# Stands in for an abstained step's prediction in the clean gates, where it counts as a miss.
ABSTAINED = "abstained"
CARRIED_SOURCE = "M03 candidates report; calibration does not change this result"
GENERALIZATION_SOURCE = (
    "M03 candidates report: the outcome is decided by the split's rows, which calibration does "
    "not change; the per-group and per-method metrics are predictions before abstention"
)
CARRIED_SOURCES = {
    "regression_error": CARRIED_SOURCE,
    "unseen_tasks": GENERALIZATION_SOURCE,
    "held_out_injection_method": GENERALIZATION_SOURCE,
}
EVIDENCE_GATES = ("instrumentation_overhead", "attribution_latency")
EARLY_STOPPING_LIMITATION = (
    "The validation split also chose the classifier's early-stopping iteration, so a "
    "calibration fitted on it is slightly optimistic; the test-split ECE gate is the check."
)
COMPUTED_GATES = (
    "calibration",
    "abstention",
    "clean_none_rate",
    "baseline_and_clean_none_rate",
    "gain_over_rules",
    "mixed_contention_gain",
    *EVIDENCE_GATES,
)


@dataclass(frozen=True)
class Fit:
    """The calibration chosen on validation, or the reason none was fitted."""

    fitted: bool
    temperature: float | None
    threshold: float | None
    reason: str | None
    validation_steps: int
    usable_steps: int
    temperature_at_bound: bool
    selection: dict | None
    early_stopping_on_fit_split: bool


@dataclass(frozen=True)
class Scored:
    """Test-split rows with their M03 records, confidences and abstentions, in row order."""

    rows: list[dict]
    records: list[dict]
    raw_confidences: list[float]
    confidences: list[float]
    abstained: list[bool]
    probabilities: list[dict[str, float]]
    # False when no calibration was fitted: confidences are then raw scores, and every
    # calibrated metric is reported as unavailable rather than computed from them.
    calibrated: bool

    def correct(self) -> list[bool]:
        """Whether each prediction hit: the recorded class, or any confirmed resource if mixed."""
        return [
            is_member(row, record["prediction"])
            if is_mixed(row)
            else record["prediction"] == row["label_resource"]
            for row, record in zip(self.rows, self.records, strict=True)
        ]

    def abstained_predictions(self) -> list[str | None]:
        return [
            None if abstained else record["prediction"]
            for record, abstained in zip(self.records, self.abstained, strict=True)
        ]

    def without_joint_only(self) -> "Scored":
        """The steps mixed-scoring-v1 scores: every step except the joint-only ones."""
        keep = [not is_joint_only(row) for row in self.rows]

        def pick(items: list) -> list:
            return [item for item, kept in zip(items, keep, strict=True) if kept]

        return Scored(
            rows=pick(self.rows),
            records=pick(self.records),
            raw_confidences=pick(self.raw_confidences),
            confidences=pick(self.confidences),
            abstained=pick(self.abstained),
            probabilities=pick(self.probabilities),
            calibrated=self.calibrated,
        )


def contract_identity(contract: Contract) -> dict:
    return {"version": contract.version, "status": contract.status, "hash": contract.hash}


def share(count: int, steps: int) -> float | None:
    return count / steps if steps else None


def group_summary(scored: Scored, indices: list[int], bins: int) -> dict:
    correct = [scored.correct()[i] for i in indices]
    raw = top_label_ece([scored.raw_confidences[i] for i in indices], correct, bins)
    calibrated = top_label_ece([scored.confidences[i] for i in indices], correct, bins)
    return {
        "steps": len(indices),
        "accuracy_before_abstention": share(sum(correct), len(indices)),
        "abstention_rate": share(sum(scored.abstained[i] for i in indices), len(indices)),
        "ece_uncalibrated": raw,
        "ece_calibrated": calibrated if scored.calibrated else None,
    }


def mixed_slice(contract: Contract, scored: Scored, scorable: Scored) -> dict:
    """The mixed-contention slice with abstentions as misses; joint-only steps reported apart.

    `scored` holds every test step, `scorable` the ones mixed-scoring-v1 scores.
    """
    predictions = [
        ABSTAINED if prediction is None else prediction
        for prediction in scored.abstained_predictions()
    ]
    block = mixed_summary(scored.rows, predictions, contract)
    mixed = [i for i, row in enumerate(scorable.rows) if is_mixed(row)]
    joint_abstained = sum(
        abstained for row, abstained in zip(scored.rows, scored.abstained) if is_joint_only(row)
    )
    calibration = group_summary(scorable, mixed, contract.ece_bins)
    return block | {
        "abstention_rate": calibration["abstention_rate"],
        "ece_uncalibrated": calibration["ece_uncalibrated"],
        "ece_calibrated": calibration["ece_calibrated"],
        "joint_only": block["joint_only"] | {"abstained": joint_abstained},
    }


def slices(contract: Contract, scored: Scored, scorable: Scored) -> dict:
    """By condition, by whether any feature was missing, and mixed contention.

    `scored` is every test step; `scorable` excludes the joint-only steps, which are never scored.
    """
    bins = contract.ece_bins
    rows = scorable.rows
    indices = range(len(rows))
    missing = {i for i in indices if any(rows[i][name] is None for name in FEATURES)}
    conditions = sorted({row["condition"] for row in rows})
    return {
        "by_condition": {
            condition: group_summary(
                scorable, [i for i in indices if rows[i]["condition"] == condition], bins
            )
            for condition in conditions
        },
        "missing_features": {
            "complete": group_summary(scorable, [i for i in indices if i not in missing], bins),
            "missing_any": group_summary(scorable, sorted(missing), bins),
            "steps_missing_each_feature": {
                name: sum(1 for row in rows if row[name] is None) for name in FEATURES
            },
            "by_class": missing_by_class(rows),
        },
        "mixed_contention": mixed_slice(contract, scored, scorable),
    }


# eval-contract-v7 [reported] (ADR 0022): the input whose presence splits the recall below.
MODEL_SERVER_READING = "model_server_psi_stall_fraction"
CPU_SANDBOX = "cpu_sandbox"


def cpu_sandbox_recall_by_reading(scorable: Scored) -> dict:
    """Report-only: cpu_sandbox recall on single-class test steps, with and without a measured
    model server reading.

    A step labeled cpu_sandbox is recalled when its kept prediction names cpu_sandbox; an
    abstention is a miss. A row without the column (a release before steps-v1.5) has no
    reading. Never a gate: it shows whether the input helps where it exists.
    """
    kept = scorable.abstained_predictions()
    groups: dict[str, list[bool]] = {"with_reading": [], "without_reading": []}
    for row, prediction in zip(scorable.rows, kept, strict=True):
        if is_mixed(row) or row["label_resource"] != CPU_SANDBOX:
            continue
        key = "with_reading" if row.get(MODEL_SERVER_READING) is not None else "without_reading"
        groups[key].append(prediction == CPU_SANDBOX)
    return {
        "status": "report_only",
        "class": CPU_SANDBOX,
        "reading": MODEL_SERVER_READING,
        "scope": "single-class test steps labeled cpu_sandbox; abstentions count as misses",
        **{
            key: {"steps": len(hits), "recalled": sum(hits), "recall": share(sum(hits), len(hits))}
            for key, hits in groups.items()
        },
    }


def below_minimum_reason(below: list[str]) -> str:
    return f"Classes below the contract's minimum test steps: {', '.join(below)}"


def calibration_gate(ece: float | None, contract: Contract, fit: Fit, below: list[str]) -> dict:
    gate = {
        "value": ece,
        "threshold": contract.max_ece,
        "bins": contract.ece_bins,
        "calibrated": fit.fitted,
    }
    if not fit.fitted:
        return gate | {"outcome": "inconclusive", "reason": fit.reason}
    # ECE is measured over every test step, so a value over the limit is a failure whatever
    # the per-class support; only a pass needs every class to reach the minimum.
    if ece is not None and ece > contract.max_ece:
        return gate | {"outcome": "fail"}
    if below:
        return gate | {"outcome": "inconclusive", "reason": below_minimum_reason(below)}
    if ece is None:
        return gate | {"outcome": "inconclusive", "reason": "No test steps to measure ECE on"}
    return gate | {"outcome": "pass"}


def abstention_scopes(rates: dict, contract: Contract) -> dict:
    available = {
        "overall": rates["overall"],
        "per_true_class": rates["per_true_class"],
        "mixed_contention": rates["mixed_contention"],
    }
    return {scope: available[scope] for scope in contract.abstention_rate_scopes}


def measured_rates(scopes: dict, contract: Contract) -> dict[str, float]:
    """Rates measured on enough steps to judge: overall, and each class or the mixed scope at
    its contract minimum."""
    measured = {}
    if "overall" in scopes and scopes["overall"]["rate"] is not None:
        measured["overall"] = scopes["overall"]["rate"]
    for name, value in scopes.get("per_true_class", {}).items():
        if value["rate"] is not None and value["steps"] >= contract.min_test_steps_per_class:
            measured[name] = value["rate"]
    mixed = scopes.get("mixed_contention")
    if (
        mixed is not None
        and mixed["rate"] is not None
        and mixed["steps"] >= contract.min_mixed_steps
    ):
        measured["mixed_contention"] = mixed["rate"]
    return measured


def abstention_gate(rates: dict, contract: Contract, fit: Fit, below: list[str]) -> dict:
    """The contract's abstention limit, applied to each scope it lists."""
    scopes = abstention_scopes(rates, contract)
    limit = contract.max_abstention_rate
    gate = {"value": rates["overall"]["rate"], "threshold": limit, "scopes": scopes}
    if not fit.fitted:
        return gate | {"outcome": "inconclusive", "reason": fit.reason}
    # A measured rate over the limit fails the gate even while another class lacks steps.
    measured = measured_rates(scopes, contract)
    exceeded = [name for name, value in measured.items() if value > limit]
    if exceeded:
        reason = f"Abstention above the limit for: {', '.join(exceeded)}"
        return gate | {"outcome": "fail", "reason": reason}
    if below:
        return gate | {"outcome": "inconclusive", "reason": below_minimum_reason(below)}
    mixed = scopes.get("mixed_contention")
    if mixed is not None and mixed["steps"] < contract.min_mixed_steps:
        reason = (
            f"{mixed['steps']} scored mixed steps; the contract needs at least "
            f"{contract.min_mixed_steps} to judge mixed-contention abstention"
        )
        return gate | {"outcome": "inconclusive", "reason": reason}
    return gate | {"outcome": "pass"}


def carried_gates(candidate_gates: dict) -> dict:
    return {
        name: gate | {"source": CARRIED_SOURCES[name]} if judged_carry(name, gate) else gate
        for name, gate in candidate_gates.items()
        if name not in COMPUTED_GATES
    }


def judged_carry(name: str, gate: dict) -> bool:
    """Whether a carried gate gets its source note: the generalization note describes metrics
    of a judged gate, so a not_evaluated generalization gate is carried without it."""
    if name not in CARRIED_SOURCES:
        return False
    return CARRIED_SOURCES[name] != GENERALIZATION_SOURCE or gate.get("outcome") != "not_evaluated"


def fit_summary(fit: Fit) -> dict:
    return {
        "split": "validation",
        "steps": fit.validation_steps,
        "usable_steps": fit.usable_steps,
        "early_stopping_on_fit_split": fit.early_stopping_on_fit_split,
        "limitation": EARLY_STOPPING_LIMITATION if fit.early_stopping_on_fit_split else None,
        "threshold_selection": fit.selection,
    }


def calibration_summary(fit: Fit, config: CalibrationConfig) -> dict:
    return {
        "version": config.version,
        "method": METHOD,
        "fitted": fit.fitted,
        "temperature": fit.temperature,
        "temperature_at_bound": fit.temperature_at_bound,
        "abstention_threshold": fit.threshold,
        "reason": fit.reason,
    }


def calibration_metrics(contract: Contract, scored: Scored) -> dict:
    correct, steps = scored.correct(), len(scored.rows)
    calibrated = scored.calibrated and steps > 0
    return {
        "bins": contract.ece_bins,
        "ece_uncalibrated": top_label_ece(scored.raw_confidences, correct, contract.ece_bins),
        "ece_calibrated": (
            top_label_ece(scored.confidences, correct, contract.ece_bins) if calibrated else None
        ),
        "accuracy_before_abstention": share(sum(correct), steps),
        "mean_confidence_uncalibrated": sum(scored.raw_confidences) / steps if steps else None,
        "mean_confidence_calibrated": sum(scored.confidences) / steps if calibrated else None,
    }


def build_calibration_report(
    contract: Contract,
    candidates: dict,
    candidates_identity: dict,
    fit: Fit,
    scored: Scored,
    config: CalibrationConfig,
    evidence_gates: dict,
) -> dict:
    """Calibration metrics on the test split, every contract gate, and the summary.

    `evidence_gates` holds the instrumentation-overhead and attribution-latency gates, judged
    from evidence files by the caller. Joint-only mixed steps are never scored. The four-class
    metrics cover single-class steps; mixed steps are scored by hit, and by the mixed-contention
    gate and slice.
    """
    full, scorable = scored, scored.without_joint_only()
    kept = scorable.abstained_predictions()
    scored_kept = [ABSTAINED if p is None else p for p in kept]
    single = [i for i, row in enumerate(scorable.rows) if not is_mixed(row)]
    mixed = [i for i, row in enumerate(scorable.rows) if is_mixed(row)]
    labels = [scorable.rows[i]["label_resource"] for i in single]
    scores = abstaining_scores(labels, [kept[i] for i in single], contract.classes)
    minimum = contract.min_test_steps_per_class
    below = [name for name in contract.classes if scores[name]["support"] < minimum]
    rule_predictions = [record["rule_prediction"] for record in scorable.records]
    rules = class_scores(confusion_matrix(labels, [rule_predictions[i] for i in single]))
    model_macro = macro_f1_all_classes(scores, contract.classes)
    rules_macro = macro_f1_all_classes(rules, contract.classes)
    rates = abstention_rates(labels, [scorable.abstained[i] for i in single], contract.classes)
    # Overall and mixed-contention rates cover every scored step, mixed ones included.
    rates["overall"] = rate(scorable.abstained)
    rates["mixed_contention"] = rate([scorable.abstained[i] for i in mixed])
    metrics = calibration_metrics(contract, scorable)
    absent = tuple((candidates.get("model") or {}).get("classes_absent_from_train", ()))
    gates = carried_gates(candidates["gates"]) | {
        "calibration": calibration_gate(metrics["ece_calibrated"], contract, fit, below),
        "abstention": abstention_gate(rates, contract, fit, below),
        **clean_gates(contract, scorable.rows, scored_kept),
        "gain_over_rules": gain_gate(model_macro, rules_macro, below, contract, absent),
        "mixed_contention_gain": mixed_gain_gate(
            contract, scorable.rows, scored_kept, rule_predictions, absent
        ),
    }
    if set(evidence_gates) != set(EVIDENCE_GATES):
        raise ValueError(f"evidence_gates must hold exactly {list(EVIDENCE_GATES)}")
    gates |= evidence_gates
    return {
        "rules": candidates["rules"],
        "contract": contract_identity(contract),
        "status": "evaluated",
        "evaluation": True,
        "dataset_version": candidates.get("dataset_version"),
        "split": candidates["split"],
        "scored_split": "test",
        "scored_steps": len(scorable.rows),
        "joint_only_steps_not_scored": len(full.rows) - len(scorable.rows),
        "candidates": candidates_identity,
        "model": candidates.get("model"),
        "calibration": calibration_summary(fit, config),
        "fit": fit_summary(fit),
        "metrics": {
            "model": {
                "class_scores": scores,
                "macro_f1": {
                    "all_classes": model_macro,
                    "defined_classes": macro_f1(scores),
                    "classes_below_minimum": below,
                    "abstention_scoring": "incorrect",
                },
                "abstention": rates,
            },
            "rules": {"macro_f1": {"all_classes": rules_macro, "defined_classes": macro_f1(rules)}},
            "calibration": metrics,
            "slices": slices(contract, full, scorable),
            **(
                {"reported": {"cpu_sandbox_recall_by_model_server_reading": (
                    cpu_sandbox_recall_by_reading(scorable)
                )}}
                if contract.cpu_sandbox_recall_by_model_server_reading
                else {}
            ),
        },
        "gates": gates,
        "summary": summary(gates),
    }
