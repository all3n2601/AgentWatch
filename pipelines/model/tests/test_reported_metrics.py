"""eval-contract-v7's [reported] metric: cpu_sandbox recall by model server reading (ADR 0022).

Every row here is synthetic. The metric is report-only: it never enters a gate.
"""

from pathlib import Path

import pytest
from agentwatch_model.calibration_report import Scored, cpu_sandbox_recall_by_reading
from agentwatch_model.contract import DEFAULT_CONTRACT, ContractError, load_contract

V6_CONTRACT = Path(DEFAULT_CONTRACT).parent / "evaluation-contract-v6.toml"
READING = "model_server_psi_stall_fraction"


def scored(cases: list[tuple[dict, str, bool]]) -> Scored:
    """(row, prediction, abstained) per step; only what the metric reads is filled in."""
    rows = [row for row, _, _ in cases]
    return Scored(
        rows=rows,
        records=[{"prediction": prediction} for _, prediction, _ in cases],
        raw_confidences=[0.9] * len(rows),
        confidences=[0.9] * len(rows),
        abstained=[abstained for _, _, abstained in cases],
        probabilities=[{} for _ in rows],
        calibrated=True,
    )


def step(label: str, **reading: object) -> dict:
    return {"label_resource": label, "label_resources": label} | reading


def test_the_live_contract_reports_the_metric_and_the_kept_v6_does_not():
    live, v6 = load_contract(DEFAULT_CONTRACT), load_contract(V6_CONTRACT)
    assert (live.version, live.cpu_sandbox_recall_by_model_server_reading) == (
        "eval-contract-v7",
        True,
    )
    assert (v6.version, v6.cpu_sandbox_recall_by_model_server_reading) == (
        "eval-contract-v6",
        False,
    )


def test_a_reported_value_that_is_not_a_table_is_rejected(tmp_path):
    text = DEFAULT_CONTRACT.read_text()
    flag = "cpu_sandbox_recall_by_model_server_reading = true\n"
    assert text.count("[reported]\n") == text.count(flag) == 1
    # A top-level `reported` key, before the first table, in place of the table.
    without_table = text.replace("[reported]\n", "").replace(flag, "")
    broken = tmp_path / "contract.toml"
    broken.write_text("reported = 1\n" + without_table)
    with pytest.raises(ContractError, match=r"\[reported\] must be a table"):
        load_contract(broken)


def test_a_reported_flag_that_is_not_a_boolean_is_rejected(tmp_path):
    text = DEFAULT_CONTRACT.read_text()
    flag = "cpu_sandbox_recall_by_model_server_reading = true"
    assert text.count(flag) == 1
    broken = tmp_path / "contract.toml"
    broken.write_text(text.replace(flag, "cpu_sandbox_recall_by_model_server_reading = 1"))
    with pytest.raises(ContractError, match="must be true or false"):
        load_contract(broken)


def test_an_unknown_reported_key_is_rejected(tmp_path):
    text = DEFAULT_CONTRACT.read_text()
    flag = "cpu_sandbox_recall_by_model_server_reading = true\n"
    assert text.count(flag) == 1
    broken = tmp_path / "contract.toml"
    # A misspelled flag would otherwise read as false and silently drop the reported metric.
    broken.write_text(text.replace(flag, flag + "cpu_sandbox_recal_by_reading = true\n"))
    with pytest.raises(ContractError, match=r"unknown keys \['cpu_sandbox_recal_by_reading'\]"):
        load_contract(broken)


def test_recall_is_split_by_whether_the_reading_was_measured():
    report = cpu_sandbox_recall_by_reading(
        scored(
            [
                (step("cpu_sandbox", **{READING: 0.4}), "cpu_sandbox", False),  # hit
                # A measured zero stall is a reading, not a missing one.
                (step("cpu_sandbox", **{READING: 0.0}), "inference", False),  # miss
                (step("cpu_sandbox", **{READING: None}), "cpu_sandbox", False),  # hit
                # A row of a release before steps-v1.5 has no column: no reading.
                (step("cpu_sandbox"), "cpu_sandbox", True),  # abstained: a miss
                (step("none", **{READING: 0.5}), "cpu_sandbox", False),  # not cpu_sandbox
                (
                    step("mixed", **{READING: 0.5}) | {"label_resources": "cpu_sandbox,inference"},
                    "cpu_sandbox",
                    False,
                ),  # mixed steps are not single-class
            ]
        )
    )
    assert report == {
        "status": "report_only",
        "class": "cpu_sandbox",
        "reading": READING,
        "scope": "single-class test steps labeled cpu_sandbox; abstentions count as misses",
        "with_reading": {"steps": 2, "recalled": 1, "recall": 0.5},
        "without_reading": {"steps": 2, "recalled": 1, "recall": 0.5},
    }


def test_a_group_without_steps_has_no_recall_rather_than_zero():
    report = cpu_sandbox_recall_by_reading(
        scored([(step("cpu_sandbox", **{READING: 0.2}), "cpu_sandbox", False)])
    )
    assert report["with_reading"] == {"steps": 1, "recalled": 1, "recall": 1.0}
    assert report["without_reading"] == {"steps": 0, "recalled": 0, "recall": None}
