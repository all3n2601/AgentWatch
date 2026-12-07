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
    return {"status": status, "lane": "production", "model_version": "m-aaaaaaaaaaaa", **extra}


def run_entry(age: timedelta, event: str = "workflow_dispatch", status: str = "completed") -> dict:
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
    assert decide({"lane": "production"}).trigger is False
    assert decide({"status": ["breach"], "lane": "production"}).trigger is False


def test_a_breach_with_no_recent_run_triggers() -> None:
    decision = decide(verdict("breach"))
    assert decision.trigger is True
    assert decision.reason


def test_a_dry_run_breach_never_triggers() -> None:
    decision = decide(verdict("breach", dry_run=True), allow_candidate=True)
    assert decision.trigger is False
    assert "dry run" in decision.reason


# --- lanes: the candidate lane sees synthetic demo traffic --------------------------------------


def test_a_production_breach_triggers_with_or_without_the_candidate_flag() -> None:
    assert decide(verdict(lane="production")).trigger is True
    assert decide(verdict(lane="production"), allow_candidate=True).trigger is True


def test_a_candidate_breach_never_triggers_without_the_flag() -> None:
    decision = decide(verdict(lane="candidate"))
    assert decision.trigger is False
    assert decision.reason == (
        "candidate lane breaches are reported but never start a retrain "
        "unless retrain_on_candidate is set"
    )


def test_a_candidate_breach_triggers_with_the_flag() -> None:
    assert decide(verdict(lane="candidate"), allow_candidate=True).trigger is True


@pytest.mark.parametrize("lane", ["staging", "", "Production", None, 3, ["production"]])
def test_an_unknown_lane_never_triggers(lane: object) -> None:
    assert decide(verdict(lane=lane), allow_candidate=True).trigger is False
    assert decide({"status": "breach", **({} if lane is None else {"lane": lane})}).trigger is False


def test_a_non_breach_candidate_reports_its_status_not_its_lane() -> None:
    assert "warn" in decide(verdict("warn", lane="candidate")).reason


# --- one dispatch per run -------------------------------------------------------------------------


def test_a_breach_after_a_dispatch_in_the_same_run_does_not_trigger_again() -> None:
    decision = decide(verdict(lane="candidate"), allow_candidate=True, already_dispatched=True)
    assert decision.trigger is False
    assert decision.reason == "a retrain was already dispatched in this run"


def test_already_dispatched_does_not_hide_why_a_verdict_never_triggers() -> None:
    assert "warn" in decide(verdict("warn"), already_dispatched=True).reason
    assert "dry run" in decide(verdict(dry_run=True), already_dispatched=True).reason
    assert (
        "retrain_on_candidate" in decide(verdict(lane="candidate"), already_dispatched=True).reason
    )


def test_the_cli_records_the_later_lane_as_not_triggered(tmp_path: Path, capsys) -> None:
    document = verdict("breach", lane="candidate")
    extra = ("--allow-candidate", "--already-dispatched")
    assert cli(tmp_path, document, [], capsys, extra=extra) == 0
    assert capsys.readouterr().out == "trigger=false\n"
    result = json.loads((tmp_path / "out" / "retrain.json").read_text(encoding="utf-8"))
    assert result == {"trigger": False, "reason": "a retrain was already dispatched in this run"}
    assert not (tmp_path / "out" / "retrain-slack.json").exists()


# --- cooldown: only Model pipeline workflow_dispatch runs count ---------------------------------


def test_a_recent_dispatch_blocks_inside_the_cooldown() -> None:
    runs = [run_entry(timedelta(hours=23, minutes=59))]
    decision = decide(verdict(), runs)
    assert decision.trigger is False
    assert "24" in decision.reason


def test_a_dispatch_past_the_cooldown_allows() -> None:
    assert decide(verdict(), [run_entry(timedelta(hours=24, minutes=1))]).trigger is True


def test_the_cooldown_ends_exactly_at_its_length() -> None:
    assert decide(verdict(), [run_entry(timedelta(hours=24))]).trigger is True


def test_the_cooldown_length_is_a_parameter() -> None:
    runs = [run_entry(timedelta(hours=2))]
    assert decide(verdict(), runs, cooldown_hours=1).trigger is True
    assert decide(verdict(), runs, cooldown_hours=3).trigger is False


@pytest.mark.parametrize(
    "status", ["completed", "queued", "in_progress", "waiting", "pending", "cancelled", "x"]
)
def test_a_dispatch_inside_the_window_blocks_whatever_its_status(status: str) -> None:
    assert decide(verdict(), [run_entry(timedelta(hours=1), status=status)]).trigger is False


@pytest.mark.parametrize("status", ["completed", "queued", "in_progress"])
@pytest.mark.parametrize("event", ["schedule", "push", "pull_request", "workflow_run", "x", None])
def test_a_run_that_is_not_a_dispatch_is_ignored_entirely(event: object, status: str) -> None:
    runs = [
        {
            "createdAt": (NOW - timedelta(minutes=5)).isoformat(),
            "event": event,
            "status": status,
        }
    ]
    assert decide(verdict(), runs).trigger is True


def test_an_old_dispatch_does_not_block() -> None:
    runs = [run_entry(timedelta(hours=30), status="in_progress")]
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
def test_a_dispatch_with_an_unreadable_timestamp_blocks_and_says_so(created: object) -> None:
    runs = [{"createdAt": created, "event": "workflow_dispatch", "status": "completed"}]
    decision = decide(verdict(), runs)
    assert decision.trigger is False
    assert "unreadable" in decision.reason


def test_a_dispatch_with_no_timestamp_blocks() -> None:
    assert decide(verdict(), [{"event": "workflow_dispatch"}]).trigger is False


@pytest.mark.parametrize("event", ["schedule", "pull_request", None])
def test_an_unreadable_timestamp_on_a_non_dispatch_run_is_ignored(event: object) -> None:
    runs = [{"createdAt": "garbage", "event": event, "status": "in_progress"}]
    assert decide(verdict(), runs).trigger is True


def test_malformed_run_entries_are_ignored() -> None:
    runs = ["text", 7, None, {}, {"createdAt": "2026-12-08T11:00:00Z"}, ["x"]]
    assert decide(verdict(), runs).trigger is True


def test_a_readable_old_dispatch_among_unreadable_non_dispatch_runs_allows() -> None:
    runs = [
        {"createdAt": "garbage", "event": "push", "status": "queued"},
        run_entry(timedelta(hours=48)),
    ]
    assert decide(verdict(), runs).trigger is True


# --- the command line ---------------------------------------------------------------------------


def write_json(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def cli(
    tmp_path: Path,
    document: object,
    runs: object,
    capsys,
    env: dict | None = None,
    extra: tuple[str, ...] = (),
) -> int:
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
            *extra,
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
    assert "production" in text
    assert "demo traffic" not in text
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
    assert cli(tmp_path, verdict("breach"), [], capsys, env={"RUN_URL": "<http://x|y>&"}) == 0
    text = json.loads((tmp_path / "out" / "retrain-slack.json").read_text(encoding="utf-8"))["text"]
    assert "<" not in text
    assert ">" not in text
    assert "&lt;http://x|y&gt;&amp;" in text


def test_the_slack_payload_escapes_a_hostile_lane() -> None:
    text = retrain.slack_payload({"lane": "<!channel> & <http://evil|click>"}, RUN_URL)["text"]
    assert "<" not in text
    assert ">" not in text
    assert "&lt;!channel&gt; &amp; &lt;http://evil|click&gt;" in text


def test_a_candidate_trigger_with_the_flag_says_it_is_demo_traffic(tmp_path: Path, capsys) -> None:
    document = verdict("breach", lane="candidate")
    assert cli(tmp_path, document, [], capsys, extra=("--allow-candidate",)) == 0
    assert capsys.readouterr().out == "trigger=true\n"
    text = json.loads((tmp_path / "out" / "retrain-slack.json").read_text(encoding="utf-8"))["text"]
    assert "candidate lane" in text
    assert "demo traffic" in text


def test_a_candidate_breach_without_the_flag_writes_the_reason_and_no_slack(
    tmp_path: Path, capsys
) -> None:
    assert cli(tmp_path, verdict("breach", lane="candidate"), [], capsys) == 0
    assert capsys.readouterr().out == "trigger=false\n"
    result = json.loads((tmp_path / "out" / "retrain.json").read_text(encoding="utf-8"))
    assert result["trigger"] is False
    assert "retrain_on_candidate" in result["reason"]
    assert not (tmp_path / "out" / "retrain-slack.json").exists()


def test_a_missing_run_url_is_said_not_blank(tmp_path: Path, capsys) -> None:
    assert cli(tmp_path, verdict("breach"), [], capsys, env={}) == 0
    text = json.loads((tmp_path / "out" / "retrain-slack.json").read_text(encoding="utf-8"))["text"]
    assert "not available" in text


def test_hostile_run_timestamps_do_not_crash_the_cli_and_fail_closed(
    tmp_path: Path, capsys
) -> None:
    runs = [{"createdAt": "9999-12-31T23:59:59-23:59", "event": "workflow_dispatch"}]
    assert cli(tmp_path, verdict("breach"), runs, capsys) == 0
    assert capsys.readouterr().out == "trigger=false\n"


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


# --- the message that ends the chain: retrain -> pipeline -> redeploy ---------------------------


def test_a_successful_pipeline_says_the_redeploy_was_dispatched_candidate_first() -> None:
    text = retrain.redeploy_slack_payload("success", "123", RUN_URL)["text"]
    assert "succeeded" in text
    assert "dispatched" in text
    assert text.index("candidate") < text.index("production")
    assert "123" in text
    assert RUN_URL in text


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out", "skipped"])
def test_a_pipeline_that_did_not_succeed_says_nothing_is_redeployed(conclusion: str) -> None:
    text = retrain.redeploy_slack_payload(conclusion, "123", RUN_URL)["text"]
    assert "no deploy" in text.lower()
    assert conclusion in text
    assert "dispatched the deploy" not in text


def test_a_wait_that_ran_out_says_so_in_plain_words() -> None:
    text = retrain.redeploy_slack_payload("poll_timeout", "123", RUN_URL)["text"]
    assert "did not finish" in text
    assert "no deploy" in text.lower()


def test_a_pipeline_run_that_never_appeared_is_not_reported_as_a_failure() -> None:
    text = retrain.redeploy_slack_payload("not_found", "", RUN_URL)["text"]
    assert "could not find" in text
    assert "no deploy" in text.lower()


def test_a_failed_deploy_dispatch_says_which_step_broke() -> None:
    text = retrain.redeploy_slack_payload("deploy_dispatch_failed", "123", RUN_URL)["text"]
    assert "could not dispatch" in text
    assert "Deploy model" in text


def test_the_redeploy_text_escapes_a_hostile_outcome_and_url() -> None:
    text = retrain.redeploy_slack_payload("<!channel> & x", "1<2", "<http://x|y>&")["text"]
    assert "<" not in text
    assert ">" not in text
    assert "&lt;!channel&gt; &amp; x" in text


def test_an_empty_run_url_is_said_not_blank() -> None:
    assert "not available" in retrain.redeploy_slack_payload("success", "123", "")["text"]


def test_the_redeploy_message_command_writes_a_slack_file(tmp_path: Path) -> None:
    target = tmp_path / "redeploy-slack.json"
    status = retrain.main(
        [
            "redeploy-message",
            "--outcome",
            "failure",
            "--pipeline-run-id",
            "55",
            "--output",
            str(target),
        ],
        {"RUN_URL": RUN_URL},
    )
    assert status == 0
    text = json.loads(target.read_text(encoding="utf-8"))["text"]
    assert "failure" in text
    assert RUN_URL in text


def test_the_redeploy_text_names_drift_by_default_and_decay_when_asked() -> None:
    assert "model drift retrain" in retrain.redeploy_slack_payload("success", "1", RUN_URL)["text"]
    text = retrain.redeploy_slack_payload("failure", "1", RUN_URL, cause="decay")["text"]
    assert "model decay retrain" in text
    assert "drift" not in text


def test_the_redeploy_message_command_takes_the_cause(tmp_path: Path) -> None:
    target = tmp_path / "redeploy-slack.json"
    argv = ["redeploy-message", "--outcome", "success", "--cause", "decay", "--output", str(target)]
    assert retrain.main(argv, {"RUN_URL": RUN_URL}) == 0
    assert "model decay retrain" in json.loads(target.read_text(encoding="utf-8"))["text"]


def test_the_redeploy_message_command_rejects_an_unknown_cause(tmp_path: Path) -> None:
    argv = ["redeploy-message", "--outcome", "success", "--cause", "x", "--output", "unused.json"]
    with pytest.raises(SystemExit):
        retrain.main(argv, {"RUN_URL": RUN_URL})


def test_the_redeploy_message_command_rejects_an_empty_outcome(tmp_path: Path, capsys) -> None:
    target = tmp_path / "redeploy-slack.json"
    status = retrain.main(
        ["redeploy-message", "--outcome", "", "--output", str(target)], {"RUN_URL": RUN_URL}
    )
    assert status == 1
    assert not target.exists()
    assert "outcome" in capsys.readouterr().err


# --- decay: the weekly re-score on newer labelled evidence (decay.py writes the document) --------


def decay(status: object = "breach", **extra: object) -> dict:
    return {
        "kind": "decay",
        "status": status,
        "lane": "production",
        "model_version": "m-aaaaaaaaaaaa",
        **extra,
    }


def test_a_decay_breach_on_production_triggers() -> None:
    decision = decide(decay("breach"))
    assert decision.trigger is True
    assert "decay" in decision.reason


@pytest.mark.parametrize("status", ["ok", "no_new_evidence", "error", "warn", "bogus", None])
def test_only_a_decay_breach_triggers(status: object) -> None:
    decision = decide(decay(status))
    assert decision.trigger is False
    assert "only a breach retrains" in decision.reason


def test_a_decay_breach_never_triggers_on_the_candidate_lane_even_when_allowed() -> None:
    decision = decide(decay("breach", lane="candidate"), allow_candidate=True)
    assert decision.trigger is False
    assert decision.reason == retrain.DECAY_LANE_REFUSAL


@pytest.mark.parametrize("lane", ["staging", "", None, 3])
def test_a_decay_breach_on_an_unknown_lane_never_triggers(lane: object) -> None:
    assert decide(decay("breach", lane=lane), allow_candidate=True).trigger is False


@pytest.mark.parametrize("kind", ["forecast", "", None, 3, ["decay"]])
def test_an_unknown_kind_never_triggers(kind: object) -> None:
    decision = decide(decay("breach", kind=kind))
    assert decision.trigger is False
    assert "not known" in decision.reason


def test_a_decay_dry_run_breach_never_triggers() -> None:
    decision = decide(decay("breach", dry_run=True))
    assert decision.trigger is False
    assert "dry run" in decision.reason


def test_a_document_without_kind_is_still_a_drift_verdict() -> None:
    assert decide(verdict("breach")).trigger is True
    assert decide(verdict("breach", kind="drift")).trigger is True


def test_a_recent_dispatch_blocks_a_decay_breach() -> None:
    runs = [run_entry(timedelta(hours=1))]
    decision = decide(decay("breach"), runs)
    assert decision.trigger is False
    assert "24" in decision.reason


def test_the_cooldown_is_shared_between_drift_and_decay() -> None:
    # Both kinds read the same list of Model pipeline dispatches, whoever made them.
    recent = [run_entry(timedelta(hours=2))]
    assert decide(decay("breach"), recent).trigger is False
    assert decide(verdict("breach"), recent).trigger is False
    old = [run_entry(timedelta(hours=25))]
    assert decide(decay("breach"), old).trigger is True
    assert decide(verdict("breach"), old).trigger is True


def test_a_decay_breach_after_a_dispatch_in_the_same_run_does_not_trigger_again() -> None:
    decision = decide(decay("breach"), already_dispatched=True)
    assert decision.trigger is False
    assert decision.reason == retrain.ALREADY_DISPATCHED


def test_the_decay_slack_message_says_decay(tmp_path: Path, capsys) -> None:
    assert cli(tmp_path, decay("breach"), [], capsys) == 0
    assert capsys.readouterr().out == "trigger=true\n"
    text = json.loads((tmp_path / "out" / "retrain-slack.json").read_text(encoding="utf-8"))["text"]
    assert "model decay breach" in text
    assert "production lane" in text
    assert "drift" not in text
    assert RUN_URL in text


def test_a_decay_no_new_evidence_writes_only_the_result(tmp_path: Path, capsys) -> None:
    assert cli(tmp_path, decay("no_new_evidence"), [], capsys) == 0
    assert capsys.readouterr().out == "trigger=false\n"
    assert not (tmp_path / "out" / "retrain-slack.json").exists()
