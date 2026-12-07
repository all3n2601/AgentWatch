"""publish_metrics.py: the Cloud Monitoring write. The HTTP post, the token provider and gcloud are
stubs, so no test touches a network or a real gcloud, and nothing sleeps."""

import importlib.util
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

MONITOR = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "model_monitor_publish_test", MONITOR / "publish_metrics.py"
)
publish_metrics = importlib.util.module_from_spec(spec)
sys.modules["model_monitor_publish_test"] = publish_metrics
spec.loader.exec_module(publish_metrics)

TOKEN = "ya29.access-token-secret-0123456789"
PROJECT = "proj-123456"
NOW = datetime(2026, 12, 8, 12, 0, 5, 123456, tzinfo=UTC)
LABELS = {"lane": "candidate", "model_version": "m-aaaaaaaaaaaa"}
URL = f"https://monitoring.googleapis.com/v3/projects/{PROJECT}/timeSeries"


def point(metric: str = "agentwatch/drift/psi_max", value: object = 0.31, labels: object = None):
    return {"metric": metric, "value": value, "labels": dict(LABELS) if labels is None else labels}


class RecordingPost:
    """A stand-in for the HTTP post that records every call and answers with a fixed result."""

    def __init__(self, status: int = 200, text: str = "{}") -> None:
        self.status, self.text = status, text
        self.calls: list[tuple[str, Mapping[str, str], Mapping[str, Any], float]] = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append((url, headers, body, timeout))
        return self.status, self.text


def token_provider() -> str:
    return TOKEN


def forbidden_token() -> str:
    raise AssertionError("no access token should be requested")


def send(points: Sequence[dict], post: RecordingPost, now: datetime = NOW) -> int:
    return publish_metrics.publish(
        list(points), project=PROJECT, now=now, post=post, token_provider=token_provider
    )


def test_no_points_posts_nothing_and_asks_for_no_token():
    post = RecordingPost()
    sent = publish_metrics.publish(
        [], project=PROJECT, now=NOW, post=post, token_provider=forbidden_token
    )
    assert sent == 0
    assert post.calls == []


def test_one_point_makes_this_exact_request():
    post = RecordingPost()
    assert send([point()], post) == 1
    [(url, headers, body, timeout)] = post.calls
    assert url == URL
    assert headers == {"Authorization": f"Bearer {TOKEN}"}
    assert timeout == 30.0
    assert body == {
        "timeSeries": [
            {
                "metric": {
                    "type": "custom.googleapis.com/agentwatch/drift/psi_max",
                    "labels": {"lane": "candidate", "model_version": "m-aaaaaaaaaaaa"},
                },
                "resource": {"type": "global", "labels": {"project_id": PROJECT}},
                "points": [
                    {
                        "interval": {"endTime": "2026-12-08T12:00:05Z"},
                        "value": {"doubleValue": 0.31},
                    }
                ],
            }
        ]
    }


def test_all_points_go_in_one_request_and_integers_become_doubles():
    post = RecordingPost()
    points = [
        point("agentwatch/drift/psi_max", 0.5),
        point("agentwatch/drift/breached_features", 2),
        point("agentwatch/drift/rows", 4000),
    ]
    assert send(points, post) == 3
    assert len(post.calls) == 1
    series = post.calls[0][2]["timeSeries"]
    assert [s["metric"]["type"] for s in series] == [
        "custom.googleapis.com/agentwatch/drift/psi_max",
        "custom.googleapis.com/agentwatch/drift/breached_features",
        "custom.googleapis.com/agentwatch/drift/rows",
    ]
    values = [s["points"][0]["value"]["doubleValue"] for s in series]
    assert values == [0.5, 2.0, 4000.0]
    assert all(isinstance(v, float) for v in values)


def test_end_time_is_utc_whatever_the_zone_of_now():
    post = RecordingPost()
    eastern = timezone(timedelta(hours=-5))
    send([point()], post, now=datetime(2026, 12, 8, 7, 0, 5, tzinfo=eastern))
    end_time = post.calls[0][2]["timeSeries"][0]["points"][0]["interval"]["endTime"]
    assert end_time == "2026-12-08T12:00:05Z"


def test_a_naive_now_is_refused():
    post = RecordingPost()
    with pytest.raises(publish_metrics.PublishError, match="timezone"):
        send([point()], post, now=NOW.replace(tzinfo=None))
    assert post.calls == []


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), True, "0.3", None])
def test_a_value_that_is_not_a_finite_number_is_refused(value):
    post = RecordingPost()
    with pytest.raises(publish_metrics.PublishError, match="value"):
        send([point(), point(value=value)], post)
    assert post.calls == []  # one bad point stops the whole batch


@pytest.mark.parametrize(
    "labels",
    [
        {},
        None,
        ["lane", "candidate"],
        {"lane": ""},
        {"": "candidate"},
        {"lane": 1},
        {1: "candidate"},
        {"lane": None},
    ],
)
def test_labels_must_be_a_non_empty_mapping_of_non_empty_strings(labels):
    post = RecordingPost()
    bad = point()
    bad["labels"] = labels
    with pytest.raises(publish_metrics.PublishError, match="labels"):
        send([bad], post)
    assert post.calls == []


@pytest.mark.parametrize(
    "metric",
    ["", "psi_max", "custom.googleapis.com/agentwatch/drift/psi_max", "agentwatch/other/x", 7],
)
def test_the_metric_must_be_a_short_agentwatch_drift_name(metric):
    post = RecordingPost()
    with pytest.raises(publish_metrics.PublishError, match="metric"):
        send([point(metric=metric)], post)
    assert post.calls == []


def test_the_decay_metric_is_published_as_a_custom_metric_and_may_be_negative():
    # A negative drop (the re-score beat the registered figure) is a measurement, not an error.
    post = RecordingPost()
    labels = {"lane": "production", "model_version": "m-aaaaaaaaaaaa"}
    assert send([point("agentwatch/decay/macro_f1_drop", -0.012, labels)], post) == 1
    [series] = post.calls[0][2]["timeSeries"]
    assert series["metric"]["type"] == "custom.googleapis.com/agentwatch/decay/macro_f1_drop"
    assert series["metric"]["labels"] == labels
    assert series["points"][0]["value"] == {"doubleValue": -0.012}


@pytest.mark.parametrize("metric", ["agentwatch/decay", "agentwatch/decay/", "agentwatch/decay/A"])
def test_a_malformed_decay_metric_name_is_refused(metric):
    post = RecordingPost()
    with pytest.raises(publish_metrics.PublishError, match="metric"):
        send([point(metric=metric)], post)
    assert post.calls == []


def test_a_point_that_is_not_a_mapping_or_lacks_a_field_is_refused():
    post = RecordingPost()
    with pytest.raises(publish_metrics.PublishError):
        send(["psi_max"], post)  # type: ignore[list-item]
    with pytest.raises(publish_metrics.PublishError):
        send([{"metric": "agentwatch/drift/rows", "value": 1}], post)
    assert post.calls == []


def test_two_points_for_one_series_are_refused():
    post = RecordingPost()
    with pytest.raises(publish_metrics.PublishError, match="twice"):
        send([point(), point(value=0.4)], post)
    assert post.calls == []


def test_a_project_that_is_not_a_project_id_is_refused_before_any_request():
    post = RecordingPost()
    with pytest.raises(publish_metrics.PublishError, match="project"):
        publish_metrics.publish(
            [point()], project="../evil?x=", now=NOW, post=post, token_provider=token_provider
        )
    assert post.calls == []


@pytest.mark.parametrize("status", [400, 403, 429, 500])
def test_an_http_error_becomes_a_scrubbed_error(status):
    body = json.dumps({"error": {"status": "PERMISSION_DENIED", "message": f"bad {TOKEN}"}})
    post = RecordingPost(status, body)
    with pytest.raises(publish_metrics.PublishError) as caught:
        send([point()], post)
    message = str(caught.value)
    assert f"HTTP {status}" in message
    assert "PERMISSION_DENIED" in message
    assert TOKEN not in message
    assert TOKEN not in repr(caught.value)


def test_a_transport_failure_names_only_the_exception_type():
    def failing_post(url, headers, body, timeout):
        raise OSError(f"connection to {url} with {headers['Authorization']} dropped")

    with pytest.raises(publish_metrics.PublishError) as caught:
        publish_metrics.publish(
            [point()], project=PROJECT, now=NOW, post=failing_post, token_provider=token_provider
        )
    assert "OSError" in str(caught.value)
    assert TOKEN not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


def test_a_token_that_is_not_a_single_header_value_is_refused_without_echoing_it():
    post = RecordingPost()
    for bad in ("", "  ", "two words", f"{TOKEN}\nX-Injected: 1"):
        with pytest.raises(publish_metrics.PublishError) as caught:
            publish_metrics.publish(
                [point()], project=PROJECT, now=NOW, post=post, token_provider=lambda b=bad: b
            )
        assert "X-Injected" not in str(caught.value)
        assert TOKEN not in str(caught.value)
    assert post.calls == []


def test_a_failing_token_provider_is_reported_without_a_traceback_chain():
    def broken() -> str:
        raise RuntimeError(f"gcloud said {TOKEN}")

    with pytest.raises(publish_metrics.PublishError) as caught:
        publish_metrics.publish(
            [point()], project=PROJECT, now=NOW, post=RecordingPost(), token_provider=broken
        )
    assert TOKEN not in str(caught.value)
    assert caught.value.__cause__ is None


def write_metrics(tmp_path: Path, points: object) -> Path:
    path = tmp_path / "metrics.json"
    path.write_text(json.dumps(points), encoding="utf-8")
    return path


class RecordingRunner:
    def __init__(self, output: str = TOKEN + "\n") -> None:
        self.output = output
        self.commands: list[Sequence[str]] = []

    def __call__(self, command: Sequence[str]) -> str:
        self.commands.append(command)
        return self.output


def run_main(tmp_path, points, post, runner=None, extra=()):
    runner = runner or RecordingRunner()
    code = publish_metrics.main(
        ["--metrics", str(write_metrics(tmp_path, points)), "--project", PROJECT, *extra],
        runner=runner,
        post=post,
        clock=lambda: NOW,
    )
    return code, runner


def test_main_reads_the_file_gets_a_token_from_gcloud_and_posts(tmp_path, capsys):
    post = RecordingPost()
    code, runner = run_main(tmp_path, [point(), point("agentwatch/drift/rows", 4000)], post)
    assert code == 0
    assert runner.commands == [["gcloud", "auth", "print-access-token"]]
    assert len(post.calls) == 1
    assert post.calls[0][1] == {"Authorization": f"Bearer {TOKEN}"}
    captured = capsys.readouterr()
    assert TOKEN not in captured.out + captured.err
    assert "2" in captured.out


def test_main_with_no_points_exits_zero_and_calls_neither_gcloud_nor_the_api(tmp_path, capsys):
    post = RecordingPost()
    code, runner = run_main(tmp_path, [], post)
    assert code == 0
    assert runner.commands == []
    assert post.calls == []
    assert "no metric points" in capsys.readouterr().out


def test_main_exits_one_on_an_http_error_and_prints_nothing_secret(tmp_path, capsys):
    post = RecordingPost(
        403, json.dumps({"error": {"status": "PERMISSION_DENIED", "message": TOKEN}})
    )
    code, _ = run_main(tmp_path, [point()], post)
    captured = capsys.readouterr()
    assert code == 1
    assert "HTTP 403" in captured.err
    assert TOKEN not in captured.out + captured.err


def test_main_exits_one_when_gcloud_cannot_give_a_token(tmp_path, capsys):
    def failing_runner(command):
        raise publish_metrics.GcloudError("auth print-access-token failed (exit 1): not logged in")

    post = RecordingPost()
    code, _ = run_main(tmp_path, [point()], post, runner=failing_runner)
    assert code == 1
    assert post.calls == []
    assert "access token" in capsys.readouterr().err


@pytest.mark.parametrize("content", ["not json", '{"metric": "x"}', "[1, 2]"])
def test_main_exits_one_for_a_metrics_file_that_is_not_a_list_of_points(tmp_path, content, capsys):
    path = tmp_path / "metrics.json"
    path.write_text(content, encoding="utf-8")
    post = RecordingPost()
    code = publish_metrics.main(
        ["--metrics", str(path), "--project", PROJECT],
        runner=RecordingRunner(),
        post=post,
        clock=lambda: NOW,
    )
    assert code == 1
    assert post.calls == []
    assert capsys.readouterr().err


def test_main_exits_one_for_a_missing_metrics_file(tmp_path, capsys):
    post = RecordingPost()
    code = publish_metrics.main(
        ["--metrics", str(tmp_path / "absent.json"), "--project", PROJECT],
        runner=RecordingRunner(),
        post=post,
        clock=lambda: NOW,
    )
    assert code == 1
    assert post.calls == []
    assert capsys.readouterr().err
