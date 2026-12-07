"""retrain.py: when a drift breach starts the Model pipeline workflow. Pure functions and a small
CLI over files; no test touches a network, gh or a clock."""

import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

MONITOR = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("model_monitor_retrain", MONITOR / "retrain.py")
retrain = importlib.util.module_from_spec(spec)
sys.modules["model_monitor_retrain"] = retrain
spec.loader.exec_module(retrain)

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
RUN_URL = "https://github.example.test/runs/42"


def verdict(status: str = "breach", **extra: object) -> dict:
    return {"status": status, "lane": "candidate", "model_version": "m-aaaaaaaaaaaa", **extra}


def run_entry(age: timedelta, event: str = "schedule", status: str = "completed") -> dict:
    created = (NOW - age).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"createdAt": created, "event": event, "status": status}


def decide(document: dict, runs: list | None = None, **kwargs: object):
    return retrain.retrain_decision(document, runs or [], now=NOW, **kwargs)


@pytest.mark.parametrize("status", ["ok", "warn", "insufficient_data", "no_reference", "bogus"])
def test_only_a_breach_triggers(status: str) -> None:
    decision = decide(verdict(status))
    assert decision.trigger is False
    assert status in decision.reason


def test_a_missing_or_non_string_status_does_not_trigger() -> None:
    assert decide({"lane": "candidate"}).trigger is False
    assert decide({"status": ["breach"]}).trigger is False


def test_a_breach_with_no_recent_run_triggers() -> None:
    decision = decide(verdict("breach"))
    assert decision.trigger is True
    assert decision.reason


def test_a_dry_run_breach_never_triggers() -> None:
    decision = decide(verdict("breach", dry_run=True))
    assert decision.trigger is False
    assert "dry run" in decision.reason


def test_a_recent_manual_dispatch_blocks_inside_the_cooldown() -> None:
    runs = [run_entry(timedelta(hours=23, minutes=59), event="workflow_dispatch")]
    decision = decide(verdict(), runs)
    assert decision.trigger is False
    assert "24" in decision.reason


def test_a_manual_dispatch_past_the_cooldown_allows() -> None:
    runs = [run_entry(timedelta(hours=24, minutes=1), event="workflow_dispatch")]
    assert decide(verdict(), runs).trigger is True


def test_the_cooldown_ends_exactly_at_its_length() -> None:
    runs = [run_entry(timedelta(hours=24), event="workflow_dispatch", status="completed")]
    assert decide(verdict(), runs).trigger is True


def test_the_cooldown_length_is_a_parameter() -> None:
    runs = [run_entry(timedelta(hours=2), event="workflow_dispatch")]
    assert decide(verdict(), runs, cooldown_hours=1).trigger is True
    assert decide(verdict(), runs, cooldown_hours=3).trigger is False


@pytest.mark.parametrize("status", ["queued", "in_progress"])
def test_an_active_run_blocks(status: str) -> None:
    runs = [run_entry(timedelta(hours=1), event="push", status=status)]
    assert decide(verdict(), runs).trigger is False


def test_a_scheduled_or_push_run_does_not_block() -> None:
    runs = [
        run_entry(timedelta(minutes=5), event="schedule", status="completed"),
        run_entry(timedelta(minutes=5), event="push", status="completed"),
        run_entry(timedelta(minutes=5), event="pull_request", status="completed"),
    ]
    assert decide(verdict(), runs).trigger is True


def test_a_finished_dispatch_inside_the_window_still_blocks() -> None:
    runs = [run_entry(timedelta(hours=2), event="workflow_dispatch", status="completed")]
    assert decide(verdict(), runs).trigger is False


def test_an_old_active_run_does_not_block() -> None:
    runs = [run_entry(timedelta(hours=30), event="push", status="in_progress")]
    assert decide(verdict(), runs).trigger is True


@pytest.mark.parametrize(
    "created",
    [
        "not a date",
        "2026-12-08T10:00:00",  # naive: cannot be compared with now
        "2026-12-09T10:00:00Z",  # in the future
        "0001-01-01T00:00:00+23:59",  # overflows when converted to UTC
        "9999-12-31T23:59:59-23:59",
        "2019-12-31T23:59:59Z",  # before AgentWatch existed
        "2026-12-08T11:00:00Z" + "0" * 100,  # longer than any timestamp
        "",
        None,
        12345,
        ["2026-12-08T11:00:00Z"],
    ],
)
def test_a_hostile_timestamp_is_ignored_and_does_not_block(created: object) -> None:
    runs = [{"createdAt": created, "event": "workflow_dispatch", "status": "in_progress"}]
    assert decide(verdict(), runs).trigger is True


def test_malformed_run_entries_are_ignored() -> None:
    runs = ["text", 7, None, {}, {"createdAt": "2026-12-08T11:00:00Z"}, ["x"]]
    assert decide(verdict(), runs).trigger is True


def test_one_valid_blocking_run_among_hostile_ones_blocks() -> None:
    runs = [
        {"createdAt": "garbage", "event": "workflow_dispatch", "status": "queued"},
        run_entry(timedelta(hours=1), event="workflow_dispatch"),
    ]
    assert decide(verdict(), runs).trigger is False


# --- the command line ---------------------------------------------------------------------------


def write_json(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def cli(tmp_path: Path, document: object, runs: object, capsys, env: dict | None = None) -> int:
    verdict_path = write_json(tmp_path / "drift-verdict.json", document)
    runs_path = write_json(tmp_path / "runs.json", runs)
    return retrain.main(
        [
            "--verdict",
            str(verdict_path),
            "--runs",
            str(runs_path),
            "--output-dir",
            str(tmp_path / "out"),
        ],
        {"RUN_URL": RUN_URL} if env is None else env,
        clock=lambda: NOW,
    )


def test_a_trigger_writes_both_files_and_prints_the_output(tmp_path: Path, capsys) -> None:
    assert cli(tmp_path, verdict("breach"), [], capsys) == 0
    assert capsys.readouterr().out == "trigger=true\n"
    result = json.loads((tmp_path / "out" / "retrain.json").read_text(encoding="utf-8"))
    assert result["trigger"] is True
    assert result["reason"]
    assert set(result) == {"trigger", "reason"}
    slack = json.loads((tmp_path / "out" / "retrain-slack.json").read_text(encoding="utf-8"))
    assert set(slack) == {"text"}
    text = slack["text"]
    assert "candidate" in text
    assert "Model pipeline" in text
    assert "gates" in text
    assert RUN_URL in text


def test_no_trigger_writes_only_the_result(tmp_path: Path, capsys) -> None:
    assert cli(tmp_path, verdict("warn"), [], capsys) == 0
    assert capsys.readouterr().out == "trigger=false\n"
    result = json.loads((tmp_path / "out" / "retrain.json").read_text(encoding="utf-8"))
    assert result["trigger"] is False
    assert not (tmp_path / "out" / "retrain-slack.json").exists()


def test_a_stale_slack_file_is_removed_when_nothing_triggers(tmp_path: Path, capsys) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "retrain-slack.json").write_text('{"text": "stale"}', encoding="utf-8")
    (out / "retrain.json").write_text('{"trigger": true, "reason": "stale"}', encoding="utf-8")
    runs = [run_entry(timedelta(hours=1), event="workflow_dispatch")]
    assert cli(tmp_path, verdict("breach"), runs, capsys) == 0
    assert capsys.readouterr().out == "trigger=false\n"
    assert not (out / "retrain-slack.json").exists()
    assert json.loads((out / "retrain.json").read_text(encoding="utf-8"))["trigger"] is False


def test_a_dry_run_verdict_writes_no_slack(tmp_path: Path, capsys) -> None:
    assert cli(tmp_path, verdict("breach", dry_run=True), [], capsys) == 0
    assert capsys.readouterr().out == "trigger=false\n"
    assert not (tmp_path / "out" / "retrain-slack.json").exists()


def test_the_slack_text_is_escaped(tmp_path: Path, capsys) -> None:
    document = verdict("breach", lane="<!channel> & <http://evil|click>")
    assert cli(tmp_path, document, [], capsys, env={"RUN_URL": "<http://x|y>&"}) == 0
    text = json.loads((tmp_path / "out" / "retrain-slack.json").read_text(encoding="utf-8"))["text"]
    assert "<" not in text
    assert ">" not in text
    assert "&lt;!channel&gt; &amp; &lt;http://evil|click&gt;" in text
    assert "&lt;http://x|y&gt;&amp;" in text


def test_a_missing_run_url_is_said_not_blank(tmp_path: Path, capsys) -> None:
    assert cli(tmp_path, verdict("breach"), [], capsys, env={}) == 0
    text = json.loads((tmp_path / "out" / "retrain-slack.json").read_text(encoding="utf-8"))["text"]
    assert "not available" in text


def test_hostile_run_timestamps_do_not_crash_the_cli(tmp_path: Path, capsys) -> None:
    runs = [{"createdAt": "9999-12-31T23:59:59-23:59", "event": "workflow_dispatch"}]
    assert cli(tmp_path, verdict("breach"), runs, capsys) == 0
    assert capsys.readouterr().out == "trigger=true\n"


@pytest.mark.parametrize("document", [["breach"], "breach", 7, None])
def test_a_verdict_that_is_not_an_object_is_an_input_error(
    tmp_path: Path, capsys, document: object
) -> None:
    assert cli(tmp_path, document, [], capsys) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.count("\n") == 1


@pytest.mark.parametrize("runs", [{"createdAt": "x"}, "runs", 7, None])
def test_a_runs_file_that_is_not_a_list_is_an_input_error(
    tmp_path: Path, capsys, runs: object
) -> None:
    assert cli(tmp_path, verdict("breach"), runs, capsys) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.count("\n") == 1
    assert not (tmp_path / "out" / "retrain-slack.json").exists()


def test_an_unreadable_file_is_a_one_line_error_that_clears_stale_output(
    tmp_path: Path, capsys
) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "retrain-slack.json").write_text('{"text": "stale"}', encoding="utf-8")
    runs_path = write_json(tmp_path / "runs.json", [])
    bad = tmp_path / "drift-verdict.json"
    bad.write_text("{not json\nsecret-looking-line", encoding="utf-8")
    code = retrain.main(
        ["--verdict", str(bad), "--runs", str(runs_path), "--output-dir", str(out)],
        {},
        clock=lambda: NOW,
    )
    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.count("\n") == 1
    assert "secret-looking-line" not in captured.err
    assert not (out / "retrain-slack.json").exists()


def test_a_missing_file_is_an_input_error(tmp_path: Path, capsys) -> None:
    code = retrain.main(
        [
            "--verdict",
            str(tmp_path / "absent.json"),
            "--runs",
            str(tmp_path / "also-absent.json"),
            "--output-dir",
            str(tmp_path / "out"),
        ],
        {},
        clock=lambda: NOW,
    )
    assert code == 1
    assert capsys.readouterr().err.count("\n") == 1


def test_the_writes_leave_no_temporary_files(tmp_path: Path, capsys) -> None:
    assert cli(tmp_path, verdict("breach"), [], capsys) == 0
    names = sorted(path.name for path in (tmp_path / "out").iterdir())
    assert names == ["retrain-slack.json", "retrain.json"]
