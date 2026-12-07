"""decay-v1: selecting newer labelled evidence, judging the drop, and the CLI's verdict file.

Every row and pair here is synthetic (pair_fixtures, made-up releases and build reports); none is
recorded evidence.
"""

import json
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from training_fixtures import require_lightgbm

# pair_fixtures imports LightGBM, so the skip comes first.
require_lightgbm()

import pyarrow as pa
import pyarrow.parquet as pq
from agentwatch_attribution.inputs import MODEL_INPUTS_V5
from agentwatch_data.files import file_sha256
from agentwatch_data.splits import text_sha256
from agentwatch_model import decay_rescore
from agentwatch_model.contract import load_contract
from agentwatch_model.decay_rescore import (
    BREACH,
    NO_NEW_EVIDENCE,
    OK,
    DecayError,
    DecayThresholds,
    decay_verdict,
    load_thresholds,
    partition_evidence,
    select_new_evidence,
)
from pair_fixtures import synthetic_label, synthetic_rows, write_synthetic_pair

CONTRACT = Path(__file__).resolve().parents[1] / "evaluation-contract-v10.toml"
RELEASED_ON = date(2026, 12, 6)
REGISTERED = 0.9189
THRESHOLDS = DecayThresholds("decay-v1+test", 0.05, 1000, 3)
TRAINING_RELEASE = "steps-v1.7+000000000001"
EVIDENCE_RELEASE = "steps-v1.7+000000000002"
BUILT_AT = "2026-12-06T22:29:16.281495+00:00"
CLASSES = ("none", "cpu_sandbox", "inference", "retrieval")


def at(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 12, day, hour, tzinfo=UTC)


def step(experiment: str | None, recorded_at: datetime | None) -> dict:
    return {"experiment": experiment, "recorded_at": recorded_at}


# Thresholds and the verdict rule.


def test_declared_thresholds_are_the_teammate_values():
    thresholds = load_thresholds()
    assert thresholds.version.startswith("decay-v1+")
    assert (
        thresholds.max_macro_f1_drop,
        thresholds.min_labelled_steps,
        thresholds.min_experiments,
    ) == (0.05, 1000, 3)


def test_a_drop_over_the_limit_breaches():
    verdict = decay_verdict(REGISTERED, 0.86, 5000, 4, THRESHOLDS)
    assert verdict.status == BREACH
    assert verdict.macro_f1_drop == pytest.approx(0.0589)


def test_a_drop_exactly_at_the_limit_is_ok():
    # 0.9189 - 0.8689 computes as 0.05000000000000004 in binary floating point.
    assert REGISTERED - (REGISTERED - 0.05) > 0.05
    verdict = decay_verdict(REGISTERED, REGISTERED - 0.05, 5000, 4, THRESHOLDS)
    assert verdict.status == OK


def test_a_drop_just_past_the_tolerance_breaches():
    assert decay_verdict(REGISTERED, REGISTERED - 0.0501, 5000, 4, THRESHOLDS).status == BREACH


def test_a_rise_is_ok():
    assert decay_verdict(REGISTERED, 0.95, 5000, 4, THRESHOLDS).status == OK


def test_too_few_steps_is_no_new_evidence():
    verdict = decay_verdict(REGISTERED, 0.2, 999, 10, THRESHOLDS)
    assert (verdict.status, verdict.macro_f1_drop) == (NO_NEW_EVIDENCE, None)


def test_too_few_experiments_is_no_new_evidence():
    assert decay_verdict(REGISTERED, 0.2, 50_000, 2, THRESHOLDS).status == NO_NEW_EVIDENCE


def test_an_undefined_macro_f1_is_no_new_evidence_not_zero():
    verdict = decay_verdict(REGISTERED, None, 5000, 4, THRESHOLDS)
    assert (verdict.status, verdict.macro_f1_drop) == (NO_NEW_EVIDENCE, None)
    assert "undefined" in verdict.text


@pytest.mark.parametrize(
    ("rescored", "steps", "experiments"),
    [(0.86, 5000, 4), (0.9, 5000, 4), (0.2, 10, 1), (None, 5000, 4)],
)
def test_the_verdict_text_names_the_method_and_never_live(rescored, steps, experiments):
    text = decay_verdict(REGISTERED, rescored, steps, experiments, THRESHOLDS).text
    assert "re-score on recorded evidence" in text
    assert "live" not in text.lower()


# Selecting new evidence.


def test_training_release_experiments_are_never_selected():
    rows = [step("seen", at(9)), step("new", at(9))]
    assert select_new_evidence(rows, {"seen"}, RELEASED_ON) == [rows[1]]


def test_experiments_recorded_before_the_release_are_never_selected():
    rows = [step("old", at(1)), step("new", at(8))]
    assert select_new_evidence(rows, set(), RELEASED_ON) == [rows[1]]


def test_same_day_evidence_is_not_selected():
    # Recorded on the release date (after the build time, even): not strictly after it.
    rows = [step("same-day", at(6, 23)), step("next-day", at(7, 0))]
    assert select_new_evidence(rows, set(), RELEASED_ON) == [rows[1]]


def test_an_experiment_is_dated_by_its_earliest_step():
    # Its later steps are after the release, but it started on the release date.
    rows = [step("straddles", at(6, 23)), step("straddles", at(8))]
    assert select_new_evidence(rows, set(), RELEASED_ON) == []


def test_the_date_is_taken_in_utc():
    # 2026-12-07 01:00 at UTC+05:00 is 2026-12-06 20:00 UTC, the release date.
    local = datetime(2026, 12, 7, 1, tzinfo=timezone(timedelta(hours=5)))
    assert select_new_evidence([step("east", local)], set(), RELEASED_ON) == []


def test_null_experiment_and_recorded_at_rows_are_excluded_and_counted():
    rows = [
        step(None, at(9)),
        step("new", None),
        step("new", at(9)),
        step("other", at(9)),
        step("seen", at(9)),
        step("old", at(2)),
    ]
    selection = partition_evidence(rows, {"seen"}, RELEASED_ON)
    assert selection.selected == [rows[3]]
    assert selection.excluded == {
        "null_experiment": 1,
        "null_recorded_at": 1,
        "training_experiment": 1,
        # The rest of an experiment with an undated step: its earliest time is unknown.
        "undated_experiment": 1,
        "recorded_on_or_before_release": 1,
    }
    # Nothing is filled in on the excluded rows.
    assert rows[0]["experiment"] is None and rows[1]["recorded_at"] is None


def test_a_time_without_a_timezone_is_refused_not_guessed():
    with pytest.raises(DecayError, match="timezone-aware"):
        naive = at(9).replace(tzinfo=None)
        select_new_evidence([step("new", naive)], set(), RELEASED_ON)


# The CLI on a synthetic pair and synthetic releases.


def evidence_rows(experiments: dict[str, datetime], per_experiment: int, *, wrong: bool = False):
    """Labelled step rows over MODEL_INPUTS_V5, labelled by the pair fixture's rule; `wrong`
    rotates every label, so the pair's answers become misses."""
    rows = []
    features = synthetic_rows(per_experiment * len(experiments), seed=11)
    for number, (experiment, recorded_at) in enumerate(experiments.items()):
        for index in range(per_experiment):
            row = features[number * per_experiment + index]
            label = synthetic_label(row)
            if wrong:
                label = CLASSES[(CLASSES.index(label) + 1) % len(CLASSES)]
            rows.append(
                row
                | {
                    "run_id": f"run-{experiment}",
                    "step_id": f"step-{index}",
                    "task_id": f"task-{index % 4}",
                    "task_group": f"group-{index % 4}",
                    "experiment": experiment,
                    "recorded_at": recorded_at + timedelta(seconds=index),
                    "feature_version": "step-features-v5",
                    "condition": "clean" if label == "none" else "contended",
                    "label_resource": label,
                    "label_resources": "" if label == "none" else label,
                    "label_basis": "single",
                    "label_excess_fraction": 0.0 if label == "none" else 0.5,
                    "dataset_version": "steps-v1.7+synthetic",
                    "label_version": "labels-v2+synthetic",
                }
            )
    return rows


def write_release(datasets: Path, name: str, rows: list[dict], frozen_schema: Path) -> Path:
    """A release folder with a manifest that verifies, and a passed quality-gate verdict."""
    release = datasets / name
    release.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(rows), release / "steps.parquet")
    (release / "schema.json").write_text("{}\n", encoding="utf-8")
    manifest = {
        "release_format": 3,
        "dataset_version": name,
        "parquet_sha256": file_sha256(release / "steps.parquet"),
        "schema_sha256": file_sha256(release / "schema.json"),
    }
    (release / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    attempt = "20261206T222926138400Z-00000000"
    result = {
        "attempt": attempt,
        "release": name,
        "status": "passed",
        "validated_at": "2026-12-06T22:29:26+00:00",
        "release_parquet_sha256": manifest["parquet_sha256"],
        "release_contract_sha256": manifest["schema_sha256"],
        "schema_sha256": text_sha256(frozen_schema),
    }
    verdict = datasets / "validations" / name / attempt / "result.json"
    verdict.parent.mkdir(parents=True)
    verdict.write_text(json.dumps(result), encoding="utf-8")
    return release


def write_build_report(datasets: Path, release: str, built_at: str, build_id: str) -> None:
    builds = datasets / "builds"
    builds.mkdir(parents=True, exist_ok=True)
    report = {"build_id": build_id, "built_at": built_at, "release": release}
    (builds / f"{build_id}.json").write_text(json.dumps(report), encoding="utf-8")


@pytest.fixture
def setup(tmp_path):
    """A synthetic pair registered on a training release, and an evidence release beside it."""
    candidates, calibrated = write_synthetic_pair(tmp_path / "pair", inputs=MODEL_INPUTS_V5)
    contract = load_contract(CONTRACT)
    frozen_schema = tmp_path / "steps.pbtxt"
    frozen_schema.write_text("synthetic frozen schema\n", encoding="utf-8")
    datasets = tmp_path / "datasets"
    training = evidence_rows({"seen-1": at(5), "seen-2": at(6, 1)}, 20)
    write_release(datasets, TRAINING_RELEASE, training, frozen_schema)
    write_build_report(datasets, TRAINING_RELEASE, BUILT_AT, "20261206T222916281495Z-00000001")

    def register(macro_f1: float) -> None:
        report = {
            "status": "evaluated",
            "scored_split": "test",
            "dataset_version": TRAINING_RELEASE,
            "split": {"file": "split-v10+synthetic.json", "sha256": "0" * 64},
            "contract": {"version": contract.version, "hash": contract.hash, "status": "x"},
            "comparison": {"macro_f1_all_classes": {"model": macro_f1, "rules": 0.2}},
            "gates": {
                "unseen_tasks": {"train_task_groups": ["group-0"], "validation_task_groups": []}
            },
        }
        (candidates / "report.json").write_text(json.dumps(report), encoding="utf-8")

    def run(evidence: list[dict] | None, output: Path, *extra: str) -> int:
        release = datasets / TRAINING_RELEASE
        if evidence is not None:
            release = write_release(datasets, EVIDENCE_RELEASE, evidence, frozen_schema)
        return decay_rescore.main(
            [
                "--candidates",
                str(candidates),
                "--calibrated",
                str(calibrated),
                "--datasets",
                str(datasets),
                "--release",
                str(release),
                "--frozen-schema",
                str(frozen_schema),
                "--contract",
                str(CONTRACT),
                "--output",
                str(output),
                # Few resamples keep the test fast; the interval's width is not under test.
                "--resamples",
                "20",
                *extra,
            ]
        )

    return register, run, candidates


def read_verdict(output: Path) -> dict:
    return json.loads((output / "decay-verdict.json").read_text(encoding="utf-8"))


NEW_EXPERIMENTS = {"new-1": at(7), "new-2": at(8), "new-3": at(9)}


def test_cli_writes_an_ok_decay_verdict_v1(setup, tmp_path):
    register, run, _ = setup
    # Registered at zero, the re-score cannot drop: the verdict is ok whatever it measures.
    register(0.0)
    old = evidence_rows({"old": at(3)}, 30)
    assert run(evidence_rows(NEW_EXPERIMENTS, 400) + old, tmp_path / "out") == 0
    verdict = read_verdict(tmp_path / "out")
    assert verdict["schema"] == "decay-verdict-v1"
    assert verdict["method"] == "re-score on recorded evidence"
    assert verdict["status"] == OK
    assert "re-score on recorded evidence" in verdict["verdict"]
    assert "live" not in verdict["verdict"].lower()
    assert verdict["registered"]["macro_f1"] == 0.0
    assert verdict["training_release"]["released_on"] == "2026-12-06"
    assert verdict["selection"]["experiments"] == {"new-1": 400, "new-2": 400, "new-3": 400}
    assert verdict["selection"]["excluded"]["recorded_on_or_before_release"] == 30
    assert verdict["rescored"]["labelled_steps"] == 1200
    assert verdict["rescored"]["experiments"] == 3
    assert 0 <= verdict["rescored"]["macro_f1"] <= 1
    assert verdict["macro_f1_drop"] == -verdict["rescored"]["macro_f1"]
    assert verdict["rescored"]["task_groups"] == {
        "trained_or_validated": ["group-0"],
        "unseen": ["group-1", "group-2", "group-3"],
    }


def test_cli_reports_a_breach_and_exits_one(setup, tmp_path):
    register, run, _ = setup
    register(REGISTERED)
    assert run(evidence_rows(NEW_EXPERIMENTS, 400, wrong=True), tmp_path / "out") == 1
    verdict = read_verdict(tmp_path / "out")
    assert verdict["status"] == BREACH
    assert verdict["macro_f1_drop"] > 0.05


def test_cli_on_the_training_release_finds_no_new_evidence(setup, tmp_path):
    register, run, _ = setup
    register(REGISTERED)
    assert run(None, tmp_path / "out") == 0
    verdict = read_verdict(tmp_path / "out")
    assert verdict["status"] == NO_NEW_EVIDENCE
    assert verdict["macro_f1_drop"] is None
    assert verdict["rescored"]["macro_f1"] is None
    assert verdict["rescored"]["labelled_steps"] == 0
    assert verdict["selection"]["excluded"]["training_experiment"] == 40


def test_cli_refuses_a_pair_whose_release_has_no_build_report(setup, tmp_path, capsys):
    register, run, candidates = setup
    register(REGISTERED)
    report = json.loads((candidates / "report.json").read_text(encoding="utf-8"))
    report["dataset_version"] = "steps-v1.7+00000000000f"
    (candidates / "report.json").write_text(json.dumps(report), encoding="utf-8")
    assert run(None, tmp_path / "out") == 2
    assert "release date is unknown" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_cli_refuses_a_registration_that_disagrees_with_the_report(setup, tmp_path, capsys):
    register, run, _ = setup
    register(REGISTERED)
    registration = tmp_path / "registration.json"
    registration.write_text(
        json.dumps({"model": {"macro_f1": 0.5, "dataset_version": TRAINING_RELEASE}}),
        encoding="utf-8",
    )
    assert run(None, tmp_path / "out", "--registration", str(registration)) == 2
    assert "registration" in capsys.readouterr().err


def test_cli_never_overwrites_an_existing_verdict(setup, tmp_path, capsys):
    register, run, _ = setup
    register(REGISTERED)
    output = tmp_path / "out"
    output.mkdir()
    (output / "decay-verdict.json").write_text("{}", encoding="utf-8")
    assert run(None, output) == 2
    assert "already exists" in capsys.readouterr().err
    assert (output / "decay-verdict.json").read_text(encoding="utf-8") == "{}"


def test_cli_refuses_a_training_release_that_is_not_a_release_name(setup, tmp_path, capsys):
    register, run, candidates = setup
    register(REGISTERED)
    report = json.loads((candidates / "report.json").read_text(encoding="utf-8"))
    report["dataset_version"] = "../elsewhere"
    (candidates / "report.json").write_text(json.dumps(report), encoding="utf-8")
    assert run(None, tmp_path / "out") == 2
    assert "names no training release" in capsys.readouterr().err
