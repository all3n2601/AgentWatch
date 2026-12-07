"""decay-v1: selecting newer labelled evidence, judging the drop, and the CLI's verdict file.

Every row and pair here is synthetic (pair_fixtures, made-up releases and build reports); none is
recorded evidence.
"""

import json
import sys
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from training_fixtures import require_lightgbm

# pair_fixtures imports LightGBM, so the skip comes first.
require_lightgbm()

import pyarrow as pa
import pyarrow.parquet as pq
from agentwatch_attribution.inputs import MODEL_INPUTS_V5
from agentwatch_attribution.rules import load_rules
from agentwatch_attribution.served_model import load_served_model
from agentwatch_data.files import file_sha256
from agentwatch_data.splits import text_sha256
from agentwatch_model import decay_rescore
from agentwatch_model.candidates import load_training_config
from agentwatch_model.contract import load_contract
from agentwatch_model.decay_rescore import (
    BREACH,
    NO_NEW_EVIDENCE,
    OK,
    AllNewEvidence,
    DecayError,
    DecayThresholds,
    decay_verdict,
    load_thresholds,
    partition_evidence,
    rescore,
    select_new_evidence,
)
from agentwatch_model.train_candidates import attempt
from pair_fixtures import synthetic_label, synthetic_rows, write_synthetic_pair
from training_fixtures import dataset

CONTRACT = Path(__file__).resolve().parents[1] / "evaluation-contract-v10.toml"
RELEASED_ON = date(2026, 12, 6)
REGISTERED = 0.9189
THRESHOLDS = DecayThresholds("decay-v1+test", 0.05, 1000, 3, 1e-9)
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
        thresholds.drop_tolerance,
        thresholds.per_class_minimum,
        thresholds.population,
    ) == (0.05, 1000, 3, 1e-9, "contract", "unseen_task_groups")


def test_an_undeclared_population_is_refused(tmp_path):
    text = decay_rescore.DEFAULT_THRESHOLDS.read_text(encoding="utf-8")
    changed = tmp_path / "decay.toml"
    changed.write_text(
        text.replace('"unseen_task_groups"', '"all_new_experiments"'), encoding="utf-8"
    )
    with pytest.raises(DecayError, match="population"):
        load_thresholds(changed)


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


def test_exactly_the_minimum_steps_and_experiments_are_judged():
    assert decay_verdict(REGISTERED, 0.9, 1000, 3, THRESHOLDS).status == OK
    assert decay_verdict(REGISTERED, 0.5, 1000, 3, THRESHOLDS).status == BREACH


def test_a_class_below_the_contract_minimum_is_no_new_evidence():
    # The macro F1 is defined, but one class has 2 labelled steps.
    verdict = decay_verdict(
        REGISTERED, 0.5, 5000, 4, THRESHOLDS, classes_below_minimum=["retrieval"]
    )
    assert (verdict.status, verdict.macro_f1_drop) == (NO_NEW_EVIDENCE, None)
    assert "retrieval" in verdict.text


def test_the_verdict_names_the_judged_population_and_reports_the_other_figure_unjudged():
    all_new = AllNewEvidence(labelled_steps=1500, macro_f1=0.7, seen_task_group_steps=300)
    verdict = decay_verdict(REGISTERED, 0.9, 1200, 3, THRESHOLDS, all_new=all_new)
    assert "1,200 labelled steps from 3 new experiments in task groups the pair never trained" in (
        verdict.text
    )
    assert "For information, not judged" in verdict.text
    assert "over all 1,500 labelled steps" in verdict.text
    assert "300 of them from task groups the pair trained or validated on" in verdict.text
    assert "0.7000" in verdict.text
    # The all-new figure never decides the verdict: judged 0.9 is ok although 0.7 would breach.
    assert verdict.status == OK


def test_too_few_unseen_steps_is_no_new_evidence_however_many_new_steps_there_are():
    all_new = AllNewEvidence(labelled_steps=50_000, macro_f1=0.2, seen_task_group_steps=49_500)
    verdict = decay_verdict(REGISTERED, 0.2, 500, 5, THRESHOLDS, all_new=all_new)
    assert (verdict.status, verdict.macro_f1_drop) == (NO_NEW_EVIDENCE, None)
    assert "500 labelled steps" in verdict.text


def test_too_few_unseen_experiments_is_no_new_evidence():
    all_new = AllNewEvidence(labelled_steps=50_000, macro_f1=0.2, seen_task_group_steps=0)
    assert decay_verdict(REGISTERED, 0.2, 5000, 2, THRESHOLDS, all_new=all_new).status == (
        NO_NEW_EVIDENCE
    )


def test_an_undefined_all_new_figure_is_reported_as_undefined_not_zero():
    all_new = AllNewEvidence(labelled_steps=1500, macro_f1=None, seen_task_group_steps=0)
    verdict = decay_verdict(REGISTERED, 0.9, 1200, 3, THRESHOLDS, all_new=all_new)
    assert "is undefined" in verdict.text


def test_an_undefined_macro_f1_is_no_new_evidence_not_zero():
    verdict = decay_verdict(REGISTERED, None, 5000, 4, THRESHOLDS)
    assert (verdict.status, verdict.macro_f1_drop) == (NO_NEW_EVIDENCE, None)
    assert "undefined" in verdict.text


@pytest.mark.parametrize(
    ("rescored", "steps", "experiments"),
    [(0.86, 5000, 4), (0.9, 5000, 4), (0.2, 10, 1), (None, 5000, 4)],
)
@pytest.mark.parametrize("below", [(), ("retrieval",)])
def test_the_verdict_text_names_the_method_and_never_live(rescored, steps, experiments, below):
    text = decay_verdict(
        REGISTERED,
        rescored,
        steps,
        experiments,
        THRESHOLDS,
        classes_below_minimum=below,
        all_new=AllNewEvidence(labelled_steps=9000, macro_f1=0.8, seen_task_group_steps=7),
    ).text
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


def test_missing_experiment_and_null_recorded_at_rows_are_excluded_and_counted():
    rows = [
        step(None, at(9)),
        step("", at(9)),
        step("new", None),
        step("new", at(9)),
        step("other", at(9)),
        step("seen", at(9)),
        step("old", at(2)),
    ]
    selection = partition_evidence(rows, {"seen"}, RELEASED_ON)
    assert selection.selected == [rows[4]]
    assert selection.excluded == {
        # Null and empty both: split_assignment treats an empty experiment as none.
        "missing_experiment": 2,
        "null_recorded_at": 1,
        "training_experiment": 1,
        # The rest of an experiment with an undated step: its earliest time is unknown.
        "undated_experiment": 1,
        "recorded_on_or_before_release": 1,
    }
    # Nothing is filled in on the excluded rows.
    assert rows[0]["experiment"] is None and rows[2]["recorded_at"] is None


def test_a_time_without_a_timezone_is_refused_not_guessed():
    with pytest.raises(DecayError, match="timezone-aware"):
        naive = at(9).replace(tzinfo=None)
        select_new_evidence([step("new", naive)], set(), RELEASED_ON)


# Scoring reuse: the re-score reproduces the report train-candidates writes.


def test_rescoring_a_pair_on_its_own_test_rows_reproduces_its_report_macro_f1(tmp_path):
    contract, rules = load_contract(), load_rules()
    splits = {
        name: [row | {"experiment": f"{name}-experiment"} for row in dataset(count, name)]
        for name, count in (("train", 30), ("validation", 8), ("test", 8))
    }
    candidates = tmp_path / "candidates"
    report = attempt(
        contract,
        rules,
        load_training_config(),
        splits,
        "test",
        candidates,
        evaluation=True,
        resamples=0,
        seed=0,
    )
    preprocessing = json.loads((candidates / "preprocessing.json").read_text(encoding="utf-8"))
    calibrated = tmp_path / "calibration"
    calibrated.mkdir()
    calibration = {
        "version": "calibration-v1+synthetic",
        "status": "evaluated",
        "fitted": True,
        "training_version": preprocessing["training_version"],
        "probability_columns": preprocessing["probability_columns"],
        "temperature": 1.0,
        "abstention_threshold": 0.5,
        "blocks_promotion": True,
        "model_files": preprocessing["model_files"],
    }
    (calibrated / "calibration.json").write_text(json.dumps(calibration), encoding="utf-8")
    model = load_served_model(candidates, calibrated)
    rescored = rescore(model, rules, contract, splits["test"], frozenset(), resamples=0, seed=0)
    registered = report["comparison"]["macro_f1_all_classes"]["model"]
    assert registered is not None
    assert rescored["macro_f1"] == pytest.approx(registered, abs=1e-12)
    assert rescored["labelled_steps"] == report["comparison"]["rows"]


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
                    "source": "measured",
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

    model_files = {
        key: file_sha256(candidates / f"{key}.txt") for key in ("classifier", "regressor")
    }

    def register(macro_f1: float, **changes: object) -> None:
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
            "model_files": model_files,
        } | changes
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
    assert run(evidence_rows(NEW_EXPERIMENTS, 500) + old, tmp_path / "out") == 0
    verdict = read_verdict(tmp_path / "out")
    assert verdict["schema"] == "decay-verdict-v1"
    assert verdict["method"] == "re-score on recorded evidence"
    assert verdict["status"] == OK
    assert "re-score on recorded evidence" in verdict["verdict"]
    assert "live" not in verdict["verdict"].lower()
    assert verdict["registered"]["macro_f1"] == 0.0
    assert verdict["training_release"]["released_on"] == "2026-12-06"
    assert verdict["selection"]["experiments"] == {"new-1": 500, "new-2": 500, "new-3": 500}
    assert verdict["selection"]["excluded"]["recorded_on_or_before_release"] == 30
    # The all-new figures stay reported, beside the judged unseen-task-group subset.
    assert verdict["rescored"]["labelled_steps"] == 1500
    assert verdict["rescored"]["experiments"] == 3
    assert 0 <= verdict["rescored"]["macro_f1"] <= 1
    assert verdict["rescored"]["judged"] is False
    groups = verdict["rescored"]["task_groups"]
    assert groups == {
        "trained_or_validated": ["group-0"],
        "unseen": ["group-1", "group-2", "group-3"],
        "trained_or_validated_steps": 375,
    }
    unseen = verdict["rescored"]["unseen_task_groups"]
    assert (unseen["labelled_steps"], unseen["experiments"], unseen["judged"]) == (1125, 3, True)
    assert 0 <= unseen["macro_f1"] <= 1
    # The drop is that of the judged population, not of the all-new figure.
    assert verdict["macro_f1_drop"] == -unseen["macro_f1"]
    assert verdict["thresholds"]["population"] == "unseen_task_groups"
    text = verdict["verdict"]
    assert "1,125 labelled steps from 3 new experiments in task groups the pair never trained" in (
        text
    )
    assert "For information, not judged" in text
    assert "375 of them from task groups the pair trained or validated on" in text
    assert f"{verdict['rescored']['macro_f1']:.4f}" in text
    assert verdict["rescored"]["interval_of"] == "defined_classes"


def test_cli_reports_a_breach_and_exits_one(setup, tmp_path):
    register, run, _ = setup
    register(REGISTERED)
    assert run(evidence_rows(NEW_EXPERIMENTS, 500, wrong=True), tmp_path / "out") == 1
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
    assert verdict["rescored"]["unseen_task_groups"]["labelled_steps"] == 0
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


def write_registration(path: Path, candidates: Path, **changes: object) -> Path:
    """A registration record naming the synthetic pair, as register-model writes one."""
    model = {
        "macro_f1": REGISTERED,
        "dataset_version": TRAINING_RELEASE,
        "split_sha256": "0" * 64,
        "training_version": "training-v1+synthetic",
        "calibration_version": "calibration-v1+synthetic",
        "classifier_sha256": file_sha256(candidates / "classifier.txt"),
        "identity_sha256": "1" * 64,
    } | changes
    path.write_text(json.dumps({"model": model, "version": 1}), encoding="utf-8")
    return path


def test_cli_accepts_a_registration_that_names_the_pair(setup, tmp_path):
    register, run, candidates = setup
    register(REGISTERED)
    registration = write_registration(tmp_path / "registration.json", candidates)
    assert run(None, tmp_path / "out", "--registration", str(registration)) == 0
    recorded = read_verdict(tmp_path / "out")["registered"]["registration"]
    assert recorded["identity_sha256"] == "1" * 64


@pytest.mark.parametrize(
    "changes",
    [
        {"macro_f1": 0.5},
        {"split_sha256": "2" * 64},
        {"training_version": "training-v3+other"},
        {"calibration_version": "calibration-v1+other"},
        {"classifier_sha256": "3" * 64},
        {"classifier_sha256": None},
    ],
)
def test_cli_refuses_a_registration_that_disagrees_with_the_pair(setup, tmp_path, capsys, changes):
    register, run, candidates = setup
    register(REGISTERED)
    registration = write_registration(tmp_path / "registration.json", candidates, **changes)
    assert run(None, tmp_path / "out", "--registration", str(registration)) == 2
    assert "registration" in capsys.readouterr().err.lower()
    assert not (tmp_path / "out").exists()


def test_cli_refuses_a_report_whose_model_hashes_are_not_the_loaded_files(setup, tmp_path, capsys):
    register, run, _ = setup
    register(REGISTERED, model_files={"classifier": "4" * 64, "regressor": "5" * 64})
    assert run(None, tmp_path / "out") == 2
    assert "records model files" in capsys.readouterr().err


@pytest.mark.parametrize("gates", [[], {"unseen_tasks": []}, {"unseen_tasks": {}}])
def test_cli_refuses_malformed_gates_with_exit_two(setup, tmp_path, capsys, gates):
    register, run, _ = setup
    register(REGISTERED, gates=gates)
    assert run(None, tmp_path / "out") == 2
    assert "task groups" in capsys.readouterr().err


def test_an_unexpected_failure_exits_two_never_the_breach_code(
    setup, tmp_path, monkeypatch, capsys
):
    register, run, _ = setup
    register(REGISTERED)

    def fail(*args: object, **kwargs: object) -> dict:
        raise KeyError("unforeseen")

    monkeypatch.setattr(decay_rescore, "run", fail)
    assert run(None, tmp_path / "out") == 2
    assert "not a breach" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_fewer_than_one_resample_is_refused(setup, tmp_path):
    register, run, _ = setup
    register(REGISTERED)
    with pytest.raises(SystemExit) as raised:
        run(None, tmp_path / "out", "--resamples", "0")
    assert raised.value.code == 2


def test_cli_counts_a_training_experiment_recorded_after_the_release(setup, tmp_path):
    register, run, _ = setup
    register(REGISTERED)
    # seen-1 is in the training release; its later replays are still not new evidence.
    later = evidence_rows({"seen-1": at(9)}, 25)
    for row in later:
        row["run_id"] = "run-seen-1-later"
    assert run(evidence_rows(NEW_EXPERIMENTS, 10) + later, tmp_path / "out") == 0
    verdict = read_verdict(tmp_path / "out")
    assert verdict["selection"]["excluded"]["training_experiment"] == 25
    assert "seen-1" not in verdict["selection"]["experiments"]


def test_cli_scores_only_test_sources_and_the_pairs_feature_version(setup, tmp_path):
    register, run, _ = setup
    register(REGISTERED)
    rows = evidence_rows(NEW_EXPERIMENTS, 10)
    for row in rows[:4]:
        row["source"] = "simulated"
    for row in rows[4:7]:
        row["feature_version"] = "step-features-v3"
    assert run(rows, tmp_path / "out") == 0
    selection = read_verdict(tmp_path / "out")["selection"]
    assert (selection["selected_rows"], selection["test_sources"]) == (30, ["measured"])
    assert (selection["other_source"], selection["other_feature_version"]) == (4, 3)
    assert sum(selection["experiments"].values()) == 23


def without_retrieval(rows: list[dict], keep: int) -> list[dict]:
    """The rows with all but the first `keep` retrieval steps of unseen task groups left out (the
    pair trained on group-0, so no retrieval step of it is kept)."""
    kept, retrieval = [], 0
    for row in rows:
        if row["label_resource"] == "retrieval":
            retrieval += 1
            if retrieval > keep or row["task_group"] == "group-0":
                continue
        kept.append(row)
    return kept


def test_cli_an_undefined_macro_f1_is_no_new_evidence(setup, tmp_path):
    register, run, _ = setup
    register(REGISTERED)
    assert run(without_retrieval(evidence_rows(NEW_EXPERIMENTS, 800), 0), tmp_path / "out") == 0
    verdict = read_verdict(tmp_path / "out")
    unseen = verdict["rescored"]["unseen_task_groups"]
    assert unseen["labelled_steps"] >= 1000
    assert (verdict["status"], unseen["macro_f1"]) == (NO_NEW_EVIDENCE, None)
    assert verdict["macro_f1_drop"] is None
    assert "undefined" in verdict["verdict"]


def test_cli_a_class_with_two_steps_is_no_new_evidence(setup, tmp_path):
    register, run, _ = setup
    register(REGISTERED)
    assert run(without_retrieval(evidence_rows(NEW_EXPERIMENTS, 800), 2), tmp_path / "out") == 0
    verdict = read_verdict(tmp_path / "out")
    unseen = verdict["rescored"]["unseen_task_groups"]
    assert unseen["labelled_steps"] >= 1000
    assert unseen["macro_f1"] is not None
    assert unseen["classes_below_minimum"] == ["retrieval"]
    assert (verdict["status"], verdict["macro_f1_drop"]) == (NO_NEW_EVIDENCE, None)
    assert "retrieval" in verdict["verdict"]


def mostly_in_the_trained_group(rows: list[dict], unseen_per_experiment: int) -> list[dict]:
    """The rows with all but the first `unseen_per_experiment` of each experiment moved into
    group-0, which the synthetic pair trained on."""
    seen_in_experiment: dict[str, int] = {}
    for row in rows:
        count = seen_in_experiment.get(row["experiment"], 0)
        seen_in_experiment[row["experiment"]] = count + 1
        row["task_group"] = f"group-{1 + count % 3}" if count < unseen_per_experiment else "group-0"
    return rows


def test_cli_too_few_unseen_steps_is_no_new_evidence_though_all_new_steps_are_plenty(
    setup, tmp_path
):
    register, run, _ = setup
    # Registered at the all-new score's level so any judgement of it would not be lost: the
    # status must come from the unseen subset's size alone.
    register(REGISTERED)
    rows = mostly_in_the_trained_group(evidence_rows(NEW_EXPERIMENTS, 500, wrong=True), 100)
    assert run(rows, tmp_path / "out") == 0
    verdict = read_verdict(tmp_path / "out")
    assert verdict["rescored"]["labelled_steps"] == 1500  # more than the 1,000 minimum
    unseen = verdict["rescored"]["unseen_task_groups"]
    assert (unseen["labelled_steps"], unseen["experiments"]) == (300, 3)
    assert (verdict["status"], verdict["macro_f1_drop"]) == (NO_NEW_EVIDENCE, None)
    assert "300 labelled steps" in verdict["verdict"]
    # The all-new macro F1 is still reported, as information.
    assert verdict["rescored"]["macro_f1"] is not None
    assert "For information, not judged" in verdict["verdict"]


def test_cli_without_unseen_task_groups_is_no_new_evidence(setup, tmp_path):
    register, run, _ = setup
    register(REGISTERED)
    rows = mostly_in_the_trained_group(evidence_rows(NEW_EXPERIMENTS, 500, wrong=True), 0)
    assert run(rows, tmp_path / "out") == 0
    verdict = read_verdict(tmp_path / "out")
    assert verdict["rescored"]["task_groups"]["unseen"] == []
    unseen = verdict["rescored"]["unseen_task_groups"]
    assert (unseen["labelled_steps"], unseen["experiments"], unseen["macro_f1"]) == (0, 0, None)
    assert (verdict["status"], verdict["macro_f1_drop"]) == (NO_NEW_EVIDENCE, None)
    assert verdict["rescored"]["macro_f1"] is not None  # the all-new figure, not judged


def test_cli_judges_the_unseen_subset_not_the_all_new_figure(setup, tmp_path):
    register, run, _ = setup
    register(0.5)
    # Every unseen step is labelled correctly and every step of the trained group wrongly: the
    # unseen subset scores far above 0.5 - 0.05, the all-new figure well below it.
    rows = evidence_rows(NEW_EXPERIMENTS, 500)
    for row in rows:
        if row["task_group"] == "group-0":
            row["label_resource"] = CLASSES[(CLASSES.index(row["label_resource"]) + 1) % 4]
            row["label_resources"] = (
                "" if row["label_resource"] == "none" else row["label_resource"]
            )
    assert run(rows, tmp_path / "out") == 0
    verdict = read_verdict(tmp_path / "out")
    unseen = verdict["rescored"]["unseen_task_groups"]
    assert unseen["macro_f1"] > verdict["rescored"]["macro_f1"]
    assert verdict["status"] == OK
    assert verdict["macro_f1_drop"] == pytest.approx(0.5 - unseen["macro_f1"])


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


# The entry point: its exit status is trustworthy only once the module imported.


def test_the_entry_exits_two_with_a_one_line_message_when_an_import_fails(
    setup, tmp_path, monkeypatch, capsys
):
    register, _, _ = setup
    register(REGISTERED)
    # Python then raises ModuleNotFoundError for the served-model stack the run imports on use.
    monkeypatch.setitem(sys.modules, "agentwatch_attribution.served_model", None)
    code = decay_rescore.entry(
        [
            "--candidates",
            str(tmp_path),
            "--calibrated",
            str(tmp_path),
            "--datasets",
            str(tmp_path),
            "--frozen-schema",
            str(tmp_path),
            "--contract",
            str(CONTRACT),
            "--output",
            str(tmp_path / "out"),
        ]
    )
    assert code == 2
    lines = capsys.readouterr().err.strip().splitlines()
    assert len(lines) == 1
    assert "could not be imported" in lines[0]
    assert "no verdict was written" in lines[0]
    assert not (tmp_path / "out").exists()


def test_the_entry_passes_the_exit_status_of_main_through(monkeypatch):
    monkeypatch.setattr(decay_rescore, "main", lambda argv=None: 1)
    assert decay_rescore.entry([]) == 1
