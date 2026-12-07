"""decay.py: the glue around the weekly decay re-score. Every verdict here is a synthetic document
written by the test (the shape decay_rescore writes), never recorded evidence; gcloud is a stub, so
no test touches a network, a clock or the model."""

import importlib.util
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest

MONITOR = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


decay = _load("model_monitor_decay_test", MONITOR / "decay.py")
retrain = _load("model_monitor_decay_retrain_test", MONITOR / "retrain.py")
publish_metrics = _load("model_monitor_decay_publish_test", MONITOR / "publish_metrics.py")

MODEL_VERSION = "m-aaaaaaaaaaaa"
RUN_URL = "https://github.example.test/runs/7"
NOW = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)


def verdict(status: str = "no_new_evidence", **overrides: object) -> dict:
    """A decay-verdict-v1 document with the fields decay.py reads."""
    measured = status != "no_new_evidence"
    document = {
        "schema": "decay-verdict-v1",
        "status": status,
        "verdict": f"{status}: synthetic test verdict <b>&</b>",
        "macro_f1_drop": (0.08 if status == "breach" else 0.01) if measured else None,
        "registered": {"macro_f1": 0.9189},
        "thresholds": {"max_macro_f1_drop": 0.05},
        "rescored": {
            "unseen_task_groups": {
                "macro_f1": (0.8389 if status == "breach" else 0.9089) if measured else None,
                "labelled_steps": 1200 if measured else 0,
                "experiments": 4 if measured else 0,
            }
        },
    }
    document.update(overrides)
    return document


def write_json(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def run_report(
    tmp_path: Path, document: object, exit_code: int, **kwargs: object
) -> tuple[int, Path]:
    verdict_path = write_json(tmp_path / "decay-verdict.json", document)
    out = tmp_path / "out"
    argv = [
        "report",
        "--verdict",
        str(verdict_path),
        "--exit-code",
        str(exit_code),
        "--model-version",
        MODEL_VERSION,
        "--output-dir",
        str(out),
        "--run-url",
        RUN_URL,
    ]
    for flag, value in kwargs.items():
        if value is True:
            argv.append(f"--{flag.replace('_', '-')}")
        elif value is not False:
            argv += [f"--{flag.replace('_', '-')}", str(value)]
    return decay.main(argv, {}), out


def read(out: Path, name: str):
    return json.loads((out / name).read_text(encoding="utf-8"))


# --- the verdict and the exit code ----------------------------------------------------------------


@pytest.mark.parametrize(("status", "code"), [("ok", 0), ("no_new_evidence", 0), ("breach", 1)])
def test_each_verdict_with_its_own_exit_code_is_accepted(tmp_path, capsys, status, code):
    exit_code, out = run_report(tmp_path, verdict(status), code)
    assert exit_code == 0
    assert capsys.readouterr().out.splitlines()[0] == f"status={status}"
    assert (out / "retrain-input.json").is_file()


@pytest.mark.parametrize(("status", "code"), [("ok", 1), ("no_new_evidence", 1), ("breach", 0)])
def test_an_exit_code_that_contradicts_the_verdict_is_an_error(tmp_path, capsys, status, code):
    exit_code, out = run_report(tmp_path, verdict(status), code)
    assert exit_code == 1
    assert "not trusted" in capsys.readouterr().err
    assert not (out / "retrain-input.json").exists()


@pytest.mark.parametrize("code", [2, 3, 137, -1])
def test_exit_two_or_anything_else_is_an_error_whatever_the_file_says(tmp_path, code):
    for status in ("ok", "breach", "no_new_evidence"):
        exit_code, out = run_report(tmp_path, verdict(status), code)
        assert exit_code == 1
        assert not out.exists() or list(out.iterdir()) == []


def test_a_missing_verdict_file_is_an_error(tmp_path, capsys):
    code = decay.main(
        [
            "report",
            "--verdict",
            str(tmp_path / "absent.json"),
            "--exit-code",
            "0",
            "--model-version",
            MODEL_VERSION,
            "--output-dir",
            str(tmp_path / "out"),
        ],
        {},
    )
    assert code == 1
    assert "cannot read" in capsys.readouterr().err


@pytest.mark.parametrize("document", [[], "ok", 7, None])
def test_a_verdict_that_is_not_an_object_is_an_error(tmp_path, capsys, document):
    code, _ = run_report(tmp_path, document, 0)
    assert code == 1
    assert capsys.readouterr().err.count("\n") == 1


def test_an_unreadable_verdict_is_a_one_line_error_that_quotes_nothing(tmp_path, capsys):
    path = tmp_path / "decay-verdict.json"
    path.write_text("{not json\nsecret-looking-line", encoding="utf-8")
    code = decay.main(
        ["report", "--verdict", str(path), "--exit-code", "0", "--model-version", MODEL_VERSION]
        + ["--output-dir", str(tmp_path / "out")],
        {},
    )
    assert code == 1
    err = capsys.readouterr().err
    assert err.count("\n") == 1
    assert "secret-looking-line" not in err


@pytest.mark.parametrize(
    "overrides",
    [
        {"schema": "decay-verdict-v2"},
        {"schema": None},
        {"status": "error"},
        {"status": "warn"},
        {"status": ["breach"]},
        {"verdict": None},
    ],
)
def test_a_verdict_with_the_wrong_schema_status_or_text_is_an_error(tmp_path, overrides):
    document = {**verdict("breach"), **overrides}
    code, out = run_report(tmp_path, document, 1)
    assert code == 1
    assert not (out / "retrain-input.json").exists()


@pytest.mark.parametrize("drop", [None, "0.1", True, float("nan"), float("inf")])
def test_a_measured_verdict_needs_a_finite_drop(tmp_path, drop):
    # json.dumps writes NaN and Infinity, which json.loads reads back as floats.
    code, _ = run_report(tmp_path, verdict("breach", macro_f1_drop=drop), 1)
    assert code == 1


def test_no_new_evidence_must_not_carry_a_drop(tmp_path):
    code, _ = run_report(tmp_path, verdict("no_new_evidence", macro_f1_drop=0.0), 0)
    assert code == 1


# --- metrics: only measured values --------------------------------------------------------------


def test_no_new_evidence_publishes_no_metric_not_a_zero(tmp_path):
    code, out = run_report(tmp_path, verdict("no_new_evidence"), 0)
    assert code == 0
    assert read(out, "metrics.json") == []


@pytest.mark.parametrize(("status", "code", "drop"), [("ok", 0, 0.01), ("breach", 1, 0.08)])
def test_a_measured_verdict_publishes_the_drop_labelled_for_production(
    tmp_path, status, code, drop
):
    assert run_report(tmp_path, verdict(status), code)[0] == 0
    points = read(tmp_path / "out", "metrics.json")
    assert points == [
        {
            "metric": "agentwatch/decay/macro_f1_drop",
            "value": drop,
            "labels": {"lane": "production", "model_version": MODEL_VERSION},
        }
    ]


def test_an_improvement_is_published_as_a_negative_drop(tmp_path):
    assert run_report(tmp_path, verdict("ok", macro_f1_drop=-0.004), 0)[0] == 0
    assert read(tmp_path / "out", "metrics.json")[0]["value"] == -0.004


def test_the_metrics_file_is_accepted_by_the_publisher(tmp_path):
    run_report(tmp_path, verdict("breach"), 1)
    points = read(tmp_path / "out", "metrics.json")
    sent: list[dict] = []

    def post(url: str, headers: object, body: dict, timeout: float) -> tuple[int, str]:
        sent.append(body)
        return 200, "{}"

    count = publish_metrics.publish(
        points, project="proj-123456", now=NOW, post=post, token_provider=lambda: "token"
    )
    assert count == 1
    [series] = sent[0]["timeSeries"]
    assert series["metric"]["type"] == "custom.googleapis.com/agentwatch/decay/macro_f1_drop"


# --- Slack: breach, and the return to ok; never no_new_evidence ----------------------------------


def test_a_breach_writes_a_slack_message_with_the_figures_and_the_run(tmp_path):
    run_report(tmp_path, verdict("breach"), 1)
    text = read(tmp_path / "out", "slack.json")["text"]
    assert "decay" in text
    assert "breach" in text
    assert MODEL_VERSION in text
    assert "0.8389" in text
    assert "0.9189" in text
    assert "1200 labelled steps from 4 newer experiments" in text
    assert "not a measured cause" in text
    assert RUN_URL in text


def test_the_slack_text_is_escaped(tmp_path):
    document = verdict("breach", registered={"macro_f1": 0.9189})
    run_report(tmp_path, document, 1, run_url="<http://x|y>&")
    text = read(tmp_path / "out", "slack.json")["text"]
    assert "<" not in text
    assert "&lt;http://x|y&gt;&amp;" in text


def test_no_new_evidence_never_writes_a_slack_message_even_after_a_breach(tmp_path, capsys):
    previous = write_json(tmp_path / "previous.json", verdict("breach"))
    code, out = run_report(tmp_path, verdict("no_new_evidence"), 0, previous=previous)
    assert code == 0
    assert not (out / "slack.json").exists()
    assert capsys.readouterr().out.splitlines()[1] == "alert=none"


def test_the_printed_alert_matches_the_files(tmp_path, capsys):
    run_report(tmp_path, verdict("no_new_evidence"), 0)
    assert capsys.readouterr().out.splitlines() == ["status=no_new_evidence", "alert=none"]
    run_report(tmp_path, verdict("breach"), 1)
    assert capsys.readouterr().out.splitlines() == ["status=breach", "alert=breach"]


def test_a_first_ok_is_quiet(tmp_path):
    code, out = run_report(tmp_path, verdict("ok"), 0)
    assert code == 0
    assert not (out / "slack.json").exists()


def test_ok_after_ok_or_no_new_evidence_is_quiet(tmp_path):
    for earlier in ("ok", "no_new_evidence"):
        previous = write_json(tmp_path / "previous.json", verdict(earlier))
        _, out = run_report(tmp_path, verdict("ok"), 0, previous=previous)
        assert not (out / "slack.json").exists()


def test_ok_after_a_breach_says_it_is_back_to_ok(tmp_path, capsys):
    previous = write_json(tmp_path / "previous.json", verdict("breach"))
    code, out = run_report(tmp_path, verdict("ok"), 0, previous=previous)
    assert code == 0
    assert capsys.readouterr().out.splitlines()[1] == "alert=recovered"
    text = read(out, "slack.json")["text"]
    assert "back to ok" in text
    assert "0.9089" in text


@pytest.mark.parametrize("content", ["{not json", '{"status": "breach"}', "[]", '"breach"'])
def test_an_unusable_previous_verdict_is_treated_as_none(tmp_path, content):
    previous = tmp_path / "previous.json"
    previous.write_text(content, encoding="utf-8")
    code, out = run_report(tmp_path, verdict("ok"), 0, previous=previous)
    assert code == 0
    assert not (out / "slack.json").exists()
    assert "Previous verdict: none found" in (out / "summary.md").read_text(encoding="utf-8")


def test_a_missing_previous_file_is_treated_as_none(tmp_path):
    code, out = run_report(tmp_path, verdict("breach"), 1, previous=tmp_path / "absent.json")
    assert code == 0
    assert (out / "slack.json").is_file()


def test_a_dry_run_writes_no_slack_message_and_marks_the_retrain_input(tmp_path, capsys):
    code, out = run_report(tmp_path, verdict("breach"), 1, dry_run=True)
    assert code == 0
    assert not (out / "slack.json").exists()
    assert capsys.readouterr().out.splitlines()[1] == "alert=none"
    assert read(out, "retrain-input.json")["dry_run"] is True


# --- the retrain input ----------------------------------------------------------------------------


def test_the_retrain_input_names_the_kind_lane_and_status(tmp_path):
    run_report(tmp_path, verdict("breach"), 1)
    assert read(tmp_path / "out", "retrain-input.json") == {
        "kind": "decay",
        "lane": "production",
        "status": "breach",
        "model_version": MODEL_VERSION,
        "dry_run": False,
    }


@pytest.mark.parametrize(
    ("status", "code", "triggers"),
    [("breach", 1, True), ("ok", 0, False), ("no_new_evidence", 0, False)],
)
def test_the_retrain_decision_reads_the_wrappers_output(tmp_path, status, code, triggers):
    run_report(tmp_path, verdict(status), code)
    document = read(tmp_path / "out", "retrain-input.json")
    assert retrain.retrain_decision(document, [], now=NOW).trigger is triggers


def test_a_dry_run_breach_does_not_retrain(tmp_path):
    run_report(tmp_path, verdict("breach"), 1, dry_run=True)
    document = read(tmp_path / "out", "retrain-input.json")
    assert retrain.retrain_decision(document, [], now=NOW).trigger is False


# --- the summary and the files ----------------------------------------------------------------------


def test_the_summary_says_no_new_evidence_is_quiet_and_not_a_measurement(tmp_path):
    run_report(tmp_path, verdict("no_new_evidence"), 0)
    text = (tmp_path / "out" / "summary.md").read_text(encoding="utf-8")
    assert "Verdict: no_new_evidence" in text
    assert "not measured" in text
    assert "not a measurement" in text
    assert "<b>" not in text  # the verdict text is escaped for Markdown


def test_stale_outputs_from_an_earlier_run_are_removed_even_on_error(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    for name in decay.OUTPUT_FILES:
        (out / name).write_text("stale", encoding="utf-8")
    code, _ = run_report(tmp_path, verdict("ok"), 2)
    assert code == 1
    assert [path.name for path in out.iterdir()] == []


def test_a_successful_run_leaves_only_the_expected_files(tmp_path):
    run_report(tmp_path, verdict("breach"), 1)
    names = sorted(path.name for path in (tmp_path / "out").iterdir())
    assert names == ["metrics.json", "retrain-input.json", "slack.json", "summary.md"]


@pytest.mark.parametrize("version", ["", "M-ABC", "../x", "a b", "-x", "x" * 80])
def test_an_unusable_model_version_is_an_error(tmp_path, version):
    verdict_path = write_json(tmp_path / "decay-verdict.json", verdict("ok"))
    code = decay.main(
        ["report", "--verdict", str(verdict_path), "--exit-code", "0", f"--model-version={version}"]
        + ["--output-dir", str(tmp_path / "out")],
        {},
    )
    assert code == 1


# --- serving ----------------------------------------------------------------------------------------


class FakeGcloud:
    def __init__(self, labels: dict | None = None, *, traffic: bool = True, fail: str = ""):
        self.labels = (
            {"model-package": "attribution-champion", "model-version": MODEL_VERSION}
            if labels is None
            else labels
        )
        self.traffic = traffic
        self.fail = fail
        self.commands: list[list[str]] = []

    def __call__(self, command: Sequence[str]) -> str:
        self.commands.append(list(command))
        key = " ".join(command[1:4])
        if self.fail and key == self.fail:
            raise decay.GcloudError("describe failed")
        if key == "run services describe":
            assert command[4] == "agentwatch-worker"  # the production service, never the candidate
            traffic = (
                [{"revisionName": "worker-00007-live", "percent": 100}] if self.traffic else []
            )
            return json.dumps(
                {"status": {"url": "https://worker.example.test", "traffic": traffic}}
            )
        if key == "run revisions describe":
            return json.dumps({"metadata": {"labels": self.labels}})
        raise AssertionError(f"unexpected gcloud command: {command}")


def serving(gcloud: FakeGcloud, capsys) -> tuple[int, str, str]:
    code = decay.main(
        ["serving", "--project", "proj-123456", "--region", "us-central1"], {}, runner=gcloud
    )
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_serving_prints_the_production_version_and_package(capsys):
    code, out, _ = serving(FakeGcloud(), capsys)
    assert code == 0
    assert out.splitlines() == [
        f"model_version={MODEL_VERSION}",
        "model_package=attribution-champion",
    ]


def test_serving_with_no_version_label_is_an_error(capsys):
    code, out, err = serving(FakeGcloud(labels={"model-package": "attribution-champion"}), capsys)
    assert (code, out) == (1, "")
    assert "no model version" in err


def test_serving_with_no_traffic_is_an_error(capsys):
    code, _, err = serving(FakeGcloud(traffic=False), capsys)
    assert code == 1
    assert "no model version" in err


def test_serving_a_package_other_than_the_champion_is_an_error(capsys):
    labels = {"model-package": "attribution-candidate", "model-version": MODEL_VERSION}
    code, out, err = serving(FakeGcloud(labels=labels), capsys)
    assert (code, out) == (1, "")
    assert "attribution-champion" in err


def test_a_gcloud_failure_is_an_error(capsys):
    code, out, err = serving(FakeGcloud(fail="run services describe"), capsys)
    assert (code, out) == (1, "")
    assert "describe failed" in err


# --- resolve ----------------------------------------------------------------------------------------


def make_contract(directory: Path, name: str, version: str) -> None:
    (directory / name).write_text(f'version = "{version}"\n', encoding="utf-8")


def make_candidates(directory: Path, contract: object) -> Path:
    candidates = directory / "candidates"
    candidates.mkdir()
    write_json(candidates / "report.json", {"contract": contract})
    return candidates


def test_the_contract_is_found_by_the_version_the_pair_report_names(tmp_path):
    contracts = tmp_path / "contracts"
    contracts.mkdir()
    make_contract(contracts, "evaluation-contract.toml", "eval-contract-v7")
    make_contract(contracts, "evaluation-contract-v10.toml", "eval-contract-v10")
    candidates = make_candidates(tmp_path, {"version": "eval-contract-v10", "hash": "09a7ae79"})
    assert (
        decay.resolve_contract(candidates, contracts) == contracts / "evaluation-contract-v10.toml"
    )


@pytest.mark.parametrize("contract", [None, {}, {"version": ""}, {"version": 10}, "v10"])
def test_a_report_that_names_no_contract_version_is_an_error(tmp_path, contract):
    candidates = make_candidates(tmp_path, contract)
    with pytest.raises(decay.DecayCheckError, match="no contract version"):
        decay.resolve_contract(candidates, tmp_path)


def test_no_matching_or_two_matching_contract_files_are_an_error(tmp_path):
    contracts = tmp_path / "contracts"
    contracts.mkdir()
    candidates = make_candidates(tmp_path, {"version": "eval-contract-v10"})
    with pytest.raises(decay.DecayCheckError, match="0 contract files"):
        decay.resolve_contract(candidates, contracts)
    make_contract(contracts, "evaluation-contract-v10.toml", "eval-contract-v10")
    make_contract(contracts, "evaluation-contract-v10-copy.toml", "eval-contract-v10")
    with pytest.raises(decay.DecayCheckError, match="2 contract files"):
        decay.resolve_contract(candidates, contracts)


def test_an_unreadable_contract_file_is_an_error(tmp_path):
    contracts = tmp_path / "contracts"
    contracts.mkdir()
    (contracts / "evaluation-contract-v1.toml").write_text("not = [toml", encoding="utf-8")
    candidates = make_candidates(tmp_path, {"version": "eval-contract-v10"})
    with pytest.raises(decay.DecayCheckError, match="cannot read the contract file"):
        decay.resolve_contract(candidates, contracts)


def test_the_newest_schema_is_the_highest_version_not_the_last_name(tmp_path):
    for name in ("steps-v1.9.pbtxt", "steps-v1.10.pbtxt", "steps-v1.7.pbtxt", "steps.pbtxt"):
        (tmp_path / name).write_text("", encoding="utf-8")
    (tmp_path / "steps-v2.pbtxt.bak").write_text("", encoding="utf-8")
    assert decay.newest_schema(tmp_path) == tmp_path / "steps-v1.10.pbtxt"


def test_no_versioned_schema_is_an_error(tmp_path):
    (tmp_path / "steps.pbtxt").write_text("", encoding="utf-8")
    with pytest.raises(decay.DecayCheckError, match="no steps-v"):
        decay.newest_schema(tmp_path)
    with pytest.raises(decay.DecayCheckError):
        decay.newest_schema(tmp_path / "absent")


def test_resolve_prints_both_paths_for_the_workflow(tmp_path, capsys):
    contracts, schemas = tmp_path / "contracts", tmp_path / "schemas"
    contracts.mkdir()
    schemas.mkdir()
    make_contract(contracts, "evaluation-contract-v10.toml", "eval-contract-v10")
    (schemas / "steps-v1.7.pbtxt").write_text("", encoding="utf-8")
    candidates = make_candidates(tmp_path, {"version": "eval-contract-v10"})
    argv = ["resolve", "--candidates", str(candidates), "--contracts-dir", str(contracts)]
    code = decay.main([*argv, "--schemas-dir", str(schemas)], {})
    assert code == 0
    assert capsys.readouterr().out.splitlines() == [
        f"contract={contracts / 'evaluation-contract-v10.toml'}",
        f"schema={schemas / 'steps-v1.7.pbtxt'}",
    ]
