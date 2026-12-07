"""run.py: the drift monitor driver. gcloud and the worker call are injected, so no test touches a
network or a real gcloud; the redirect test talks only to a loopback server."""

import importlib.util
import json
import sys
import threading
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

MONITOR = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("model_monitor_run", MONITOR / "run.py")
run = importlib.util.module_from_spec(spec)
sys.modules["model_monitor_run"] = run
spec.loader.exec_module(run)

TOKEN = "tok-secret-0123456789"
CLASSIFIER = "5f5124fc89b2f9aedaf547e960e12900fdf9b945006f0f6d934cd03dba9c2c25"
OTHER_CLASSIFIER = "a" * 64
MODEL_VERSION = "m-aaaaaaaaaaaa"
WORKER_URL = "https://worker.example.test"
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
RUN_URL = "https://github.example.test/runs/42"
ENV = {
    "GCP_PROJECT_ID": "proj",
    "GCP_LOCATION": "us-central1",
    "GCP_ARTIFACT_REPOSITORY": "agentwatch-models",
    "AGENTWATCH_DEPLOY_CHECK_TOKEN": TOKEN,
    "RUN_URL": RUN_URL,
}
NOT_FOUND = (
    "artifacts generic download failed (exit 1): ERROR: (gcloud.artifacts.generic.download) "
    "NOT_FOUND: Requested entity was not found."
)
THRESHOLDS = run.load_thresholds(MONITOR / "drift-v1.toml")


def reference_document(classifier: str = CLASSIFIER) -> dict:
    numeric = {
        "kind": "numeric",
        "edges": [1.0, 2.0, 3.0],
        "shares": [0.25, 0.25, 0.25, 0.25],
        "missing_share": 0.0,
    }
    return {
        "version": "reference-stats-v1",
        "feature_version": "step-features-v3",
        "model_identity": MODEL_VERSION,
        "classifier_sha256": classifier,
        "split_sha256": "b" * 64,
        "rows": 4000,
        "features": {
            "latency_a": dict(numeric),
            "latency_b": dict(numeric),
            "latency_c": dict(numeric),
            "tool": {
                "kind": "category",
                "categories": ["read", "write"],
                "shares": [0.5, 0.5],
                "missing_share": 0.0,
            },
        },
    }


def worker_response(drifted: Sequence[str] = (), *, steps=1000, runs=50, classifier=CLASSIFIER):
    """Live counts: uniform (matching the reference) except the named numeric features."""
    features = {
        name: {"counts": [1000, 0, 0, 0] if name in drifted else [250] * 4, "missing": 0}
        for name in ("latency_a", "latency_b", "latency_c")
    }
    features["tool"] = {"counts": [500, 500, 0], "missing": 0}
    return {
        "feature_version": "step-features-v3",
        "serving_key": "key",
        "identity": {"classifier_sha256": classifier},
        "window_hours": 24,
        "runs": runs,
        "steps": steps,
        "skipped_runs": 0,
        "truncated": False,
        "truncated_by": None,
        "features": features,
    }


class FakeGcloud:
    """A recording `Runner` that answers like gcloud for the commands the driver issues."""

    def __init__(
        self,
        lane: str = "production",
        *,
        reference: object = "default",
        fail: Mapping[str, str] | None = None,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        self.lane = lane
        self.reference = reference_document() if reference == "default" else reference
        self.fail = dict(fail or {})
        package = "attribution-champion" if lane == "production" else "attribution-candidate"
        self.labels = {"model-package": package, "model-version": MODEL_VERSION}
        if labels is not None:
            self.labels = dict(labels)
        self.commands: list[list[str]] = []

    def __call__(self, command: Sequence[str]) -> str:
        self.commands.append(list(command))
        key = " ".join(command[1:4])
        if key in self.fail:
            raise run.GcloudError(self.fail[key])
        if key == "run services describe":
            service = (
                "agentwatch-worker" if self.lane == "production" else "agentwatch-worker-candidate"
            )
            assert command[4] == service
            return json.dumps(
                {
                    "metadata": {"labels": {"model-version": "m-from-the-service-not-traffic"}},
                    "status": {
                        "url": WORKER_URL,
                        "traffic": [
                            {"revisionName": "worker-00008-new", "percent": 0, "tag": "v-x"},
                            {"revisionName": "worker-00007-live", "percent": 100},
                        ],
                    },
                }
            )
        if key == "run revisions describe":
            assert command[4] == "worker-00007-live"
            return json.dumps({"metadata": {"labels": self.labels}})
        if key == "artifacts generic download":
            flags = {part.split("=", 1)[0]: part.split("=", 1)[1] for part in command[4:]}
            assert flags["--package"] == "attribution-reference"
            assert flags["--version"] == MODEL_VERSION
            destination = Path(flags["--destination"])
            destination.mkdir(parents=True, exist_ok=True)
            text = self.reference if isinstance(self.reference, str) else json.dumps(self.reference)
            (destination / flags["--name"]).write_text(text, encoding="utf-8")
            return ""
        if key == "artifacts repositories describe":
            return "{}"
        raise AssertionError(f"unexpected gcloud command: {command}")

    def called(self, key: str) -> list[list[str]]:
        return [c for c in self.commands if " ".join(c[1:4]) == key]


class FakePost:
    """A recording worker call: one canned (status, body) answer or an exception to raise."""

    def __init__(
        self, status: int = 200, body: object | None = None, error: Exception | None = None
    ):
        self.status = status
        self.body = worker_response() if body is None else body
        self.error = error
        self.calls: list[tuple[str, Mapping[str, str], Mapping, float]] = []

    def __call__(self, url: str, headers: Mapping[str, str], body: Mapping, timeout: float):
        self.calls.append((url, dict(headers), body, timeout))
        if self.error is not None:
            raise self.error
        text = self.body if isinstance(self.body, str) else json.dumps(self.body)
        return self.status, text


def drive(tmp_path: Path, gcloud=None, post=None, *extra: str, lane: str = "production", env=None):
    gcloud = gcloud or FakeGcloud(lane)
    post = post or FakePost()
    output = tmp_path / "out"
    code = run.main(
        ["--lane", lane, "--output-dir", str(output), *extra],
        ENV if env is None else env,
        runner=gcloud,
        post=post,
        clock=lambda: NOW,
        workdir=tmp_path,
    )
    return code, output, gcloud, post


def read_verdict(output: Path) -> dict:
    return json.loads((output / "drift-verdict.json").read_text(encoding="utf-8"))


def previous_verdict(status: str, *, alerted_at: datetime | None = NOW, **overrides) -> dict:
    document = {
        "version": "drift-verdict-v1",
        "lane": "production",
        "model_version": MODEL_VERSION,
        "status": status,
        "alerted_at": alerted_at.isoformat() if alerted_at else None,
    }
    document.update(overrides)
    return document


def current_verdict(status: str, **overrides) -> dict:
    document = {
        "version": "drift-verdict-v1",
        "lane": "production",
        "model_version": MODEL_VERSION,
        "status": status,
    }
    document.update(overrides)
    return document


# --- reference and worker outcomes ---------------------------------------------------------


def test_no_reference_package_gives_no_reference_verdict_without_calling_the_worker(tmp_path):
    gcloud = FakeGcloud(fail={"artifacts generic download": NOT_FOUND})
    code, output, _, post = drive(tmp_path, gcloud)

    assert code == 0
    assert post.calls == []
    verdict = read_verdict(output)
    assert verdict["status"] == "no_reference"
    assert MODEL_VERSION in verdict["reason"]
    assert verdict["reference_version"] is None
    assert verdict["features"] == {}


def test_409_is_reported_not_compared(tmp_path):
    post = FakePost(409, {"detail": "No serving model: there are no live rows to compare"})
    code, output, _, _ = drive(tmp_path, post=post)

    assert code == 0
    verdict = read_verdict(output)
    assert verdict["status"] == "no_reference"
    assert "No serving model" in verdict["reason"]
    assert verdict["features"] == {}
    assert verdict["steps"] == 0


def test_classifier_mismatch_is_no_reference(tmp_path):
    post = FakePost(body=worker_response(drifted=("latency_a",), classifier=OTHER_CLASSIFIER))
    code, output, _, _ = drive(tmp_path, post=post)

    assert code == 0
    verdict = read_verdict(output)
    assert verdict["status"] == "no_reference"
    assert verdict["reason"] == "reference does not belong to the serving model"
    assert verdict["features"] == {}
    assert verdict["steps"] == 0  # the counts of another model are not used


def test_worker_without_an_identity_is_no_reference(tmp_path):
    body = worker_response()
    body["identity"] = None
    _, output, _, _ = drive(tmp_path, post=FakePost(body=body))

    assert read_verdict(output)["status"] == "no_reference"


def test_matching_counts_give_an_ok_verdict_with_the_documented_shape(tmp_path):
    code, output, _, post = drive(tmp_path)

    assert code == 0
    verdict = read_verdict(output)
    assert list(verdict) == [
        "version",
        "lane",
        "model_package",
        "model_version",
        "reference_version",
        "thresholds_version",
        "window_hours",
        "steps",
        "runs",
        "truncated",
        "truncated_by",
        "status",
        "reason",
        "features",
        "unscored",
        "generated_at",
        "run_url",
        "alerted_at",
    ]
    assert verdict["version"] == "drift-verdict-v1"
    assert verdict["status"] == "ok"
    assert verdict["lane"] == "production"
    assert verdict["model_package"] == "attribution-champion"
    assert verdict["model_version"] == MODEL_VERSION
    assert verdict["reference_version"] == f"reference-stats-v1+{MODEL_VERSION}"
    assert verdict["thresholds_version"] == "drift-v2"
    assert verdict["unscored"] == []
    assert verdict["steps"] == 1000
    assert verdict["runs"] == 50
    assert verdict["generated_at"] == NOW.isoformat()
    assert verdict["run_url"] == RUN_URL
    assert verdict["alerted_at"] is None
    assert set(verdict["features"]) == set(reference_document()["features"])
    assert all(set(entry) == {"psi", "status"} for entry in verdict["features"].values())
    assert not (output / "slack.json").exists()  # an ok first run is not an alert
    assert len(post.calls) == 1


def test_request_is_built_from_the_reference_and_the_thresholds(tmp_path):
    _, _, _, post = drive(tmp_path)

    url, headers, body, timeout = post.calls[0]
    assert url == WORKER_URL + "/v1/live/drift"
    assert timeout == 30.0
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert body["feature_version"] == "step-features-v3"
    assert body["window_hours"] == THRESHOLDS.window_hours
    assert body["max_runs"] == THRESHOLDS.max_runs
    by_name = {feature["name"]: feature for feature in body["features"]}
    assert by_name["latency_a"] == {
        "name": "latency_a",
        "kind": "numeric",
        "edges": [1.0, 2.0, 3.0],
    }
    assert by_name["tool"] == {"name": "tool", "kind": "category", "categories": ["read", "write"]}


def test_serving_version_comes_from_the_traffic_revision_of_the_lane_service(tmp_path):
    gcloud = FakeGcloud("candidate")
    _, output, _, _ = drive(tmp_path, gcloud, lane="candidate")

    assert read_verdict(output)["model_package"] == "attribution-candidate"
    assert gcloud.called(
        "run revisions describe"
    )  # the labels are the revision's, not the service's
    download = gcloud.called("artifacts generic download")[0]
    assert f"--version={MODEL_VERSION}" in download
    assert "--repository=agentwatch-models" in download
    assert "--location=us-central1" in download
    assert "--project=proj" in download


def test_service_without_a_model_version_label_is_no_reference(tmp_path):
    gcloud = FakeGcloud(labels={"model-package": "attribution-champion"})
    code, output, _, post = drive(tmp_path, gcloud)

    assert code == 0
    assert post.calls == []
    verdict = read_verdict(output)
    assert verdict["status"] == "no_reference"
    assert verdict["model_version"] is None
    assert "model-version" in verdict["reason"]
    assert gcloud.called("artifacts generic download") == []
    # No model version to label a series with, and nothing was measured: no points, no "None".
    assert json.loads((output / "metrics.json").read_text(encoding="utf-8")) == []
    assert "None" not in (output / "metrics.json").read_text(encoding="utf-8")


def test_insufficient_live_rows_are_reported_as_insufficient_data(tmp_path):
    post = FakePost(body=worker_response(steps=10, runs=2))
    code, output, _, _ = drive(tmp_path, post=post)

    assert code == 0
    assert read_verdict(output)["status"] == "insufficient_data"


@pytest.mark.parametrize("status", [401, 403, 404, 500, 302])
def test_other_worker_statuses_fail_the_run(tmp_path, status):
    code, output, _, _ = drive(tmp_path, post=FakePost(status, {"detail": "nope"}))

    assert code == 1
    assert f"HTTP {status}" in (output / "summary.md").read_text(encoding="utf-8")
    assert not (output / "drift-verdict.json").exists()


def test_transport_error_fails_the_run_with_a_summary_line(tmp_path):
    code, output, _, _ = drive(tmp_path, post=FakePost(error=TimeoutError("timed out")))

    assert code == 1
    assert "TimeoutError" in (output / "summary.md").read_text(encoding="utf-8")


def test_worker_body_that_is_not_json_fails_the_run(tmp_path):
    code, _, _, _ = drive(tmp_path, post=FakePost(body="<html>not json</html>"))

    assert code == 1


def test_counts_the_decision_refuses_fail_the_run(tmp_path):
    body = worker_response()
    body["features"]["latency_a"]["counts"] = [250, 250]  # wrong bin count
    code, output, _, _ = drive(tmp_path, post=FakePost(body=body))

    assert code == 1
    assert "latency_a" in (output / "summary.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "missing", ["GCP_PROJECT_ID", "GCP_LOCATION", "AGENTWATCH_DEPLOY_CHECK_TOKEN"]
)
def test_missing_setup_fails_before_any_call(tmp_path, missing):
    env = {key: value for key, value in ENV.items() if key != missing}
    gcloud = FakeGcloud()
    code, output, _, post = drive(tmp_path, gcloud, env=env)

    assert code == 1
    assert missing in (output / "summary.md").read_text(encoding="utf-8")
    assert gcloud.commands == []
    assert post.calls == []


# --- fetch_reference -----------------------------------------------------------------------


def fetch(gcloud, tmp_path):
    return run.fetch_reference(
        MODEL_VERSION,
        repository="agentwatch-models",
        location="us-central1",
        project="proj",
        run=gcloud,
        workdir=tmp_path,
    )


def test_fetch_reference_returns_the_parsed_reference(tmp_path):
    assert fetch(FakeGcloud(), tmp_path) == reference_document()


def test_fetch_reference_returns_none_for_a_missing_package_in_an_existing_repository(tmp_path):
    gcloud = FakeGcloud(fail={"artifacts generic download": NOT_FOUND})

    assert fetch(gcloud, tmp_path) is None
    assert gcloud.called("artifacts repositories describe")


def test_fetch_reference_raises_when_the_repository_cannot_be_confirmed(tmp_path):
    gcloud = FakeGcloud(
        fail={
            "artifacts generic download": NOT_FOUND,
            "artifacts repositories describe": "artifacts repositories failed (exit 1): NOT_FOUND:",
        }
    )

    with pytest.raises(run.MonitorError, match="agentwatch-models"):
        fetch(gcloud, tmp_path)


@pytest.mark.parametrize(
    "stderr",
    [
        "artifacts generic download failed (exit 1): ERROR: PERMISSION_DENIED: no access",
        "artifacts generic download failed (exit 1): ERROR: the file not found on disk",
        "artifacts generic download timed out after 300 seconds",
    ],
)
def test_fetch_reference_other_failures_raise(tmp_path, stderr):
    gcloud = FakeGcloud(fail={"artifacts generic download": stderr})

    with pytest.raises(run.MonitorError):
        fetch(gcloud, tmp_path)


@pytest.mark.parametrize(
    "reference",
    [
        "{not json",
        "[]",
        json.dumps({**reference_document(), "version": "reference-stats-v2"}),
        json.dumps({k: v for k, v in reference_document().items() if k != "classifier_sha256"}),
        json.dumps({**reference_document(), "features": []}),
        json.dumps(
            {**reference_document(), "features": {"x": {"kind": "ordinal", "shares": [1.0]}}}
        ),
    ],
)
def test_malformed_reference_raises(tmp_path, reference):
    with pytest.raises(run.MonitorError):
        fetch(FakeGcloud(reference=reference), tmp_path)


def test_malformed_reference_fails_the_run(tmp_path):
    code, _, _, post = drive(tmp_path, FakeGcloud(reference="{not json"))

    assert code == 1
    assert post.calls == []


# --- the worker call ------------------------------------------------------------------------


def test_call_drift_sends_the_token_only_in_the_header():
    post = FakePost()
    status, body = run.call_drift(WORKER_URL + "/", TOKEN, {"window_hours": 24}, post)

    url, headers, sent, timeout = post.calls[0]
    assert (status, body["steps"]) == (200, 1000)
    assert url == WORKER_URL + "/v1/live/drift"
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in url
    assert TOKEN not in json.dumps(sent)
    assert timeout == 30.0


def test_call_drift_error_text_never_carries_the_token():
    post = FakePost(error=RuntimeError(f"connection reset while sending Bearer {TOKEN}"))

    with pytest.raises(run.MonitorError) as raised:
        run.call_drift(WORKER_URL, TOKEN, {}, post)

    assert TOKEN not in str(raised.value)
    assert TOKEN not in "".join(
        __import__("traceback").format_exception(raised.type, raised.value, raised.tb)
    )


class RedirectingServer(BaseHTTPRequestHandler):
    seen: ClassVar[list[tuple[str, str | None]]] = []

    def do_POST(self):
        type(self).seen.append((self.path, self.headers.get("Authorization")))
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        if self.path == "/v1/live/drift":
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()
        else:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


def test_redirect_is_refused():
    RedirectingServer.seen = []
    server = HTTPServer(("127.0.0.1", 0), RedirectingServer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/v1/live/drift"
        status, _ = run.post_json(url, {"Authorization": f"Bearer {TOKEN}"}, {"a": 1}, 5.0)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

    assert status == 302
    assert [path for path, _ in RedirectingServer.seen] == ["/v1/live/drift"]  # never followed


def test_post_json_has_the_same_bounds_as_the_status_check():
    assert run.MAX_BODY_BYTES == 1_000_000
    assert run.WORKER_TIMEOUT_SECONDS == 30.0


# --- alerting -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("ok", None),
        ("insufficient_data", None),
        ("no_reference", None),
        ("warn", "changed"),
        ("breach", "changed"),
    ],
)
def test_first_run_alerts_only_on_warn_or_breach(status, expected):
    assert run.should_alert(None, current_verdict(status), now=NOW) == expected


@pytest.mark.parametrize("status", ["warn", "breach"])
def test_unchanged_breach_reminds_after_24_hours_not_before(status):
    previous = previous_verdict(status, alerted_at=NOW - timedelta(hours=24))
    just_before = previous_verdict(status, alerted_at=NOW - timedelta(hours=24, seconds=-1))

    assert run.should_alert(previous, current_verdict(status), now=NOW) == "reminder"
    assert run.should_alert(just_before, current_verdict(status), now=NOW) is None


def test_reminder_clock_starts_at_the_last_alert_not_the_last_check():
    previous = previous_verdict("breach", alerted_at=NOW - timedelta(hours=30))
    previous["generated_at"] = (NOW - timedelta(hours=1)).isoformat()

    assert run.should_alert(previous, current_verdict("breach"), now=NOW) == "reminder"


@pytest.mark.parametrize("status", ["warn", "breach"])
def test_return_to_ok_alerts(status):
    assert run.should_alert(previous_verdict(status), current_verdict("ok"), now=NOW) == "changed"


def test_change_between_warn_and_breach_alerts():
    assert (
        run.should_alert(previous_verdict("warn"), current_verdict("breach"), now=NOW) == "changed"
    )
    assert (
        run.should_alert(previous_verdict("breach"), current_verdict("warn"), now=NOW) == "changed"
    )


@pytest.mark.parametrize("status", ["insufficient_data", "no_reference"])
def test_insufficient_data_never_alerts(status):
    for previous in (None, previous_verdict("ok"), previous_verdict("breach")):
        assert run.should_alert(previous, current_verdict(status), now=NOW) is None


@pytest.mark.parametrize("status", ["insufficient_data", "no_reference"])
def test_ok_after_insufficient_data_does_not_alert(status):
    assert run.should_alert(previous_verdict(status), current_verdict("ok"), now=NOW) is None
    assert run.should_alert(previous_verdict("ok"), current_verdict("ok"), now=NOW) is None


@pytest.mark.parametrize("status", ["insufficient_data", "no_reference"])
def test_previous_insufficient_state_counts_as_no_previous(status):
    previous = previous_verdict(status)

    assert run.should_alert(previous, current_verdict("breach"), now=NOW) == "changed"
    assert run.should_alert(previous, current_verdict("warn"), now=NOW) == "changed"


@pytest.mark.parametrize("overrides", [{"model_version": "m-bbbbbbbbbbbb"}, {"lane": "candidate"}])
def test_previous_verdict_for_another_model_is_ignored(overrides):
    previous = previous_verdict("breach", **overrides)

    # The same status within 24 hours would be quiet; as a new model it is a first run.
    assert run.should_alert(previous, current_verdict("breach"), now=NOW) == "changed"
    assert (
        run.should_alert(previous_verdict("warn", **overrides), current_verdict("ok"), now=NOW)
        is None
    )


@pytest.mark.parametrize(
    "previous",
    [
        {},
        {"status": "breach"},
        {**previous_verdict("breach"), "status": "exploded"},
        {**previous_verdict("breach"), "version": "drift-verdict-v0"},
        "breach",
        ["breach"],
        42,
    ],
)
def test_malformed_previous_is_ignored(previous):
    assert run.should_alert(previous, current_verdict("breach"), now=NOW) == "changed"
    assert run.should_alert(previous, current_verdict("ok"), now=NOW) is None


@pytest.mark.parametrize("alerted_at", [None, "yesterday", "2026-12-07T12:00:00", 5])
def test_unreadable_alerted_at_is_treated_as_due(alerted_at):
    previous = previous_verdict("breach", alerted_at=None)
    previous["alerted_at"] = alerted_at

    assert run.should_alert(previous, current_verdict("breach"), now=NOW) == "reminder"


# --- metrics, Slack, outputs ----------------------------------------------------------------


def verdict_with_features(**overrides) -> dict:
    document = current_verdict(
        "breach",
        steps=1000,
        unscored=[],
        features={
            "a": {"psi": 0.30, "status": "breach"},
            "b": {"psi": 0.12, "status": "warn"},
            "c": {"psi": 0.40, "status": "breach"},
            "d": {"psi": 0.01, "status": "ok"},
        },
    )
    document.update(overrides)
    return document


def test_metric_points_labels_and_values():
    points = run.metric_points(verdict_with_features())

    labels = {"lane": "production", "model_version": MODEL_VERSION}
    assert points == [
        {"metric": "agentwatch/drift/psi_max", "value": 0.40, "labels": labels},
        {"metric": "agentwatch/drift/breached_features", "value": 2, "labels": labels},
        {"metric": "agentwatch/drift/rows", "value": 1000, "labels": labels},
    ]


def test_metric_points_omit_psi_max_when_a_decided_verdict_has_no_features():
    points = run.metric_points(current_verdict("ok", steps=900, features={}))

    assert [p["metric"] for p in points] == [
        "agentwatch/drift/breached_features",
        "agentwatch/drift/rows",
    ]
    assert [p["value"] for p in points] == [0, 900]


def test_metric_points_for_no_reference_are_empty():
    assert run.metric_points(current_verdict("no_reference", steps=0, features={})) == []


def test_metric_points_for_insufficient_data_report_only_the_rows_read():
    points = run.metric_points(current_verdict("insufficient_data", steps=3, features={}))

    assert points == [
        {
            "metric": "agentwatch/drift/rows",
            "value": 3,
            "labels": {"lane": "production", "model_version": MODEL_VERSION},
        }
    ]


@pytest.mark.parametrize("status", ["ok", "warn", "breach"])
def test_metric_points_for_a_decided_verdict_carry_every_point(status):
    document = verdict_with_features(status=status)

    assert [p["metric"] for p in run.metric_points(document)] == [
        "agentwatch/drift/psi_max",
        "agentwatch/drift/breached_features",
        "agentwatch/drift/rows",
    ]


@pytest.mark.parametrize("status", ["ok", "warn", "breach", "insufficient_data", "no_reference"])
def test_metric_points_never_label_a_missing_model_version(status):
    assert run.metric_points(verdict_with_features(status=status, model_version=None)) == []


def test_slack_payload_names_the_lane_model_verdict_breaches_and_top_features():
    payload = run.slack_payload(verdict_with_features(), "changed", RUN_URL)

    assert list(payload) == ["text"]
    text = payload["text"]
    for expected in ("production", MODEL_VERSION, "breach", RUN_URL):
        assert expected in text
    assert "2 features breaching" in text
    assert text.index("c ") < text.index("a ") < text.index("b ")
    assert "d " not in text  # only the top three by PSI


def test_slack_payload_escapes_slack_markup():
    document = verdict_with_features(
        features={"<!channel> & co": {"psi": 0.5, "status": "breach"}}, lane="a&b"
    )
    text = run.slack_payload(document, "changed", RUN_URL + "?x=<1>")["text"]

    assert "<" not in text.replace("&lt;", "").replace("&gt;", "")
    assert "&lt;!channel&gt; &amp; co" in text


def test_slack_payload_for_a_reminder_says_so():
    assert "reminder" in run.slack_payload(verdict_with_features(), "reminder", RUN_URL)["text"]


def breach_gcloud_and_post():
    return FakeGcloud(), FakePost(
        body=worker_response(drifted=("latency_a", "latency_b", "latency_c"))
    )


def test_breach_exits_zero_and_writes_the_alert(tmp_path):
    gcloud, post = breach_gcloud_and_post()
    code, output, _, _ = drive(tmp_path, gcloud, post)

    assert code == 0
    verdict = read_verdict(output)
    assert verdict["status"] == "breach"
    assert verdict["alerted_at"] == NOW.isoformat()
    slack = json.loads((output / "slack.json").read_text(encoding="utf-8"))
    assert "breach" in slack["text"]
    metrics = json.loads((output / "metrics.json").read_text(encoding="utf-8"))
    assert {p["metric"] for p in metrics} == {
        "agentwatch/drift/psi_max",
        "agentwatch/drift/breached_features",
        "agentwatch/drift/rows",
    }
    assert "breach" in (output / "summary.md").read_text(encoding="utf-8")


def test_dry_run_writes_the_verdict_but_posts_nothing(tmp_path):
    gcloud, post = breach_gcloud_and_post()
    code, output, _, _ = drive(tmp_path, gcloud, post, "--dry-run")

    assert code == 0
    assert read_verdict(output)["status"] == "breach"
    assert (output / "metrics.json").is_file()
    assert (output / "summary.md").is_file()
    assert not (output / "slack.json").exists()


def test_unchanged_alert_inside_24_hours_is_quiet_and_copies_alerted_at_forward(tmp_path):
    gcloud, post = breach_gcloud_and_post()
    alerted = NOW - timedelta(hours=6)
    previous = tmp_path / "previous.json"
    previous.write_text(
        json.dumps(previous_verdict("breach", alerted_at=alerted)), encoding="utf-8"
    )
    _, output, _, _ = drive(tmp_path, gcloud, post, "--previous", str(previous))

    assert not (output / "slack.json").exists()
    assert read_verdict(output)["alerted_at"] == alerted.isoformat()


def test_reminder_after_24_hours_alerts_and_resets_alerted_at(tmp_path):
    gcloud, post = breach_gcloud_and_post()
    previous = tmp_path / "previous.json"
    previous.write_text(
        json.dumps(previous_verdict("breach", alerted_at=NOW - timedelta(hours=25))),
        encoding="utf-8",
    )
    _, output, _, _ = drive(tmp_path, gcloud, post, "--previous", str(previous))

    assert "reminder" in json.loads((output / "slack.json").read_text(encoding="utf-8"))["text"]
    assert read_verdict(output)["alerted_at"] == NOW.isoformat()


@pytest.mark.parametrize("content", [None, "{not json", "[]"])
def test_missing_or_malformed_previous_file_is_ignored(tmp_path, content):
    previous = tmp_path / "previous.json"
    if content is not None:
        previous.write_text(content, encoding="utf-8")
    gcloud, post = breach_gcloud_and_post()
    code, output, _, _ = drive(tmp_path, gcloud, post, "--previous", str(previous))

    assert code == 0
    assert (output / "slack.json").exists()  # no usable previous: a first run


def test_previous_verdict_for_another_model_is_ignored_by_main(tmp_path):
    previous = tmp_path / "previous.json"
    previous.write_text(
        json.dumps(previous_verdict("breach", model_version="m-bbbbbbbbbbbb", alerted_at=NOW)),
        encoding="utf-8",
    )
    gcloud, post = breach_gcloud_and_post()
    _, output, _, _ = drive(tmp_path, gcloud, post, "--previous", str(previous))

    assert (output / "slack.json").exists()
    assert read_verdict(output)["alerted_at"] == NOW.isoformat()


def test_outputs_are_written_atomically(tmp_path):
    _, output, _, _ = drive(tmp_path)

    assert sorted(path.name for path in output.iterdir()) == [
        "drift-verdict.json",
        "metrics.json",
        "summary.md",
    ]  # no leftover temporary files


# --- the token --------------------------------------------------------------------------------


def all_text(output: Path, *extra: str) -> str:
    parts = [path.read_text(encoding="utf-8") for path in output.iterdir()]
    return "\n".join([*parts, *extra])


def test_token_is_never_in_arguments_output_or_verdict(tmp_path, capsys):
    gcloud, post = breach_gcloud_and_post()
    _, output, _, _ = drive(tmp_path, gcloud, post)
    captured = capsys.readouterr()

    assert all(TOKEN not in part for command in gcloud.commands for part in command)
    assert TOKEN not in all_text(output, captured.out, captured.err)
    # The one place it travels is the Authorization header of the worker call.
    assert post.calls[0][1]["Authorization"] == f"Bearer {TOKEN}"
    assert all(TOKEN not in str(value) for call in post.calls for value in (call[0], call[2]))


@pytest.mark.parametrize(
    "case", ["ok", "breach", "no_reference", "conflict_echo", "transport", "gcloud", "bad_status"]
)
def test_secret_scrubbing_in_every_outcome(tmp_path, capsys, case):
    echo = f"rejected credentials Bearer {TOKEN}"
    gcloud, post = FakeGcloud(), FakePost()
    if case == "breach":
        gcloud, post = breach_gcloud_and_post()
    elif case == "no_reference":
        gcloud = FakeGcloud(fail={"artifacts generic download": NOT_FOUND + " " + TOKEN})
    elif case == "conflict_echo":
        post = FakePost(409, {"detail": echo})
    elif case == "transport":
        post = FakePost(error=OSError(echo))
    elif case == "gcloud":
        gcloud = FakeGcloud(fail={"run services describe": f"describe failed: {echo}"})
    elif case == "bad_status":
        post = FakePost(500, {"detail": echo})
    code, output, _, _ = drive(tmp_path, gcloud, post)
    captured = capsys.readouterr()

    assert code == (1 if case in ("transport", "gcloud", "bad_status") else 0)
    assert TOKEN not in all_text(output, captured.out, captured.err)
    slack = run.slack_payload(
        read_verdict(output)
        if (output / "drift-verdict.json").exists()
        else current_verdict("ok", features={}),
        "changed",
        RUN_URL,
    )
    assert TOKEN not in json.dumps(slack)


def test_main_exception_text_never_carries_the_token(tmp_path):
    gcloud = FakeGcloud(fail={"run services describe": f"describe failed: Bearer {TOKEN}"})

    with pytest.raises(run.MonitorError) as raised:
        run.run_monitor(
            "production",
            ENV,
            runner=gcloud,
            post=FakePost(),
            now=NOW,
            workdir=tmp_path,
            previous=None,
        )

    assert TOKEN not in str(raised.value)


def test_gcloud_runner_returns_stdout_and_raises_on_failure():
    assert run.gcloud_runner([sys.executable, "-c", "print('ok')"]).strip() == "ok"
    with pytest.raises(run.GcloudError, match="exit 3"):
        run.gcloud_runner([sys.executable, "-c", "import sys; sys.exit(3)"])


# --- fix round 1: alerted_at, response shape, outputs and setup errors -------------------------


def write_previous(tmp_path: Path, document: dict) -> Path:
    path = tmp_path / "previous.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def carried_alerted_at(tmp_path: Path, alerted_at: object) -> object:
    """Run an ok check after an ok previous with this `alerted_at`; nothing alerts."""
    previous = write_previous(tmp_path, {**previous_verdict("ok"), "alerted_at": alerted_at})
    _, output, _, _ = drive(tmp_path, None, None, "--previous", str(previous))
    assert not (output / "slack.json").exists()
    return read_verdict(output)["alerted_at"]


def test_a_valid_alerted_at_is_carried_forward_as_utc(tmp_path):
    assert carried_alerted_at(tmp_path, "2026-12-08T05:00:00-05:00") == "2026-12-08T10:00:00+00:00"


@pytest.mark.parametrize(
    "alerted_at",
    [
        {"when": "2026-12-08T10:00:00+00:00"},
        12345,
        True,
        ["2026-12-08T10:00:00+00:00"],
        "x" * 1_000_000,
        "yesterday",
        "2026-12-08T10:00:00",  # naive
        "2026-12-09T10:00:00+00:00",  # in the future
    ],
    ids=["dict", "number", "bool", "list", "megabyte", "garbage", "naive", "future"],
)
def test_an_unreadable_alerted_at_is_dropped_not_carried_forward(tmp_path, alerted_at):
    assert carried_alerted_at(tmp_path, alerted_at) is None


def test_an_alerted_at_in_the_future_is_unreadable_so_a_reminder_is_due():
    future = previous_verdict("breach", alerted_at=NOW + timedelta(hours=1))

    assert run.should_alert(future, current_verdict("breach"), now=NOW) == "reminder"


def test_dry_run_does_not_record_an_alert_that_was_not_sent(tmp_path):
    gcloud, post = breach_gcloud_and_post()
    _, output, _, _ = drive(tmp_path, gcloud, post, "--dry-run")

    assert read_verdict(output)["alerted_at"] is None


def test_dry_run_keeps_the_previous_alerted_at(tmp_path):
    alerted = NOW - timedelta(hours=25)
    previous = write_previous(tmp_path, previous_verdict("breach", alerted_at=alerted))
    gcloud, post = breach_gcloud_and_post()
    _, output, _, _ = drive(tmp_path, gcloud, post, "--dry-run", "--previous", str(previous))

    assert read_verdict(output)["alerted_at"] == alerted.isoformat()


@pytest.mark.parametrize("features", [[], None, "x", {"latency_a": [1, 2]}, {"latency_a": {}}])
def test_a_counts_response_with_the_wrong_shape_fails_the_run(tmp_path, features):
    body = worker_response()
    if features is None:
        del body["features"]
    else:
        body["features"] = features
    code, output, _, _ = drive(tmp_path, post=FakePost(body=body))

    assert code == 1
    assert "drift response" in (output / "summary.md").read_text(encoding="utf-8")
    assert not (output / "drift-verdict.json").exists()


@pytest.mark.parametrize("missing", ["steps", "runs"])
def test_a_counts_response_without_steps_or_runs_fails_the_run(tmp_path, missing):
    body = worker_response()
    del body[missing]
    code, output, _, _ = drive(tmp_path, post=FakePost(body=body))

    assert code == 1
    assert (output / "summary.md").is_file()


def test_a_stale_slack_file_is_removed_when_no_alert_is_due(tmp_path):
    output = tmp_path / "out"
    output.mkdir()
    (output / "slack.json").write_text('{"text": "old"}', encoding="utf-8")
    _, output, _, _ = drive(tmp_path)

    assert not (output / "slack.json").exists()


def test_a_stale_slack_file_is_removed_on_a_dry_run(tmp_path):
    output = tmp_path / "out"
    output.mkdir()
    (output / "slack.json").write_text('{"text": "old"}', encoding="utf-8")
    gcloud, post = breach_gcloud_and_post()
    _, output, _, _ = drive(tmp_path, gcloud, post, "--dry-run")

    assert not (output / "slack.json").exists()


def test_a_stale_slack_file_is_removed_when_the_run_fails(tmp_path):
    output = tmp_path / "out"
    output.mkdir()
    (output / "slack.json").write_text('{"text": "old"}', encoding="utf-8")
    code, output, _, _ = drive(tmp_path, post=FakePost(500, {}))

    assert code == 1
    assert not (output / "slack.json").exists()


def test_the_reference_download_is_capped_in_size(tmp_path):
    padding = " " * (run.MAX_BODY_BYTES + 1)
    with pytest.raises(run.MonitorError, match="larger than"):
        fetch(FakeGcloud(reference=json.dumps(reference_document()) + padding), tmp_path)


def test_the_reference_cap_matches_the_worker_response_cap():
    assert run._registry.MAX_REFERENCE_BYTES == run.MAX_BODY_BYTES


def test_a_symlinked_reference_is_refused(tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(reference_document()), encoding="utf-8")

    class SymlinkingGcloud(FakeGcloud):
        def __call__(self, command):
            if " ".join(command[1:4]) != "artifacts generic download":
                return super().__call__(command)
            self.commands.append(list(command))
            flags = dict(part.split("=", 1) for part in command[4:])
            destination = Path(flags["--destination"])
            destination.mkdir(parents=True, exist_ok=True)
            (destination / flags["--name"]).symlink_to(outside)
            return ""

    with pytest.raises(run.MonitorError, match="symbolic link"):
        fetch(SymlinkingGcloud(), tmp_path)


def test_an_unusable_thresholds_file_fails_with_a_summary_line(tmp_path, monkeypatch, capsys):
    bad = tmp_path / "bad.toml"
    bad.write_text('version = "drift-v9"\npsi_warn = "high"\n', encoding="utf-8")
    monkeypatch.setattr(run, "THRESHOLDS_FILE", bad)
    code, output, _, post = drive(tmp_path)
    err = capsys.readouterr().err

    assert code == 1
    assert post.calls == []
    assert "thresholds" in (output / "summary.md").read_text(encoding="utf-8")
    assert err.count("\n") == 1 and "thresholds" in err
    assert TOKEN not in err


def test_a_missing_thresholds_file_fails_cleanly(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "THRESHOLDS_FILE", tmp_path / "absent.toml")
    code, output, _, _ = drive(tmp_path)

    assert code == 1
    assert "thresholds" in (output / "summary.md").read_text(encoding="utf-8")


def test_an_unwritable_output_directory_exits_one_with_one_stderr_line(tmp_path, capsys):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a directory", encoding="utf-8")
    code = run.main(
        ["--lane", "production", "--output-dir", str(blocker / "out")],
        ENV,
        runner=FakeGcloud(),
        post=FakePost(),
        clock=lambda: NOW,
        workdir=tmp_path,
    )
    err = capsys.readouterr().err

    assert code == 1  # and the failure-path write did not raise over the original error
    assert err.count("\n") == 1
    assert "could not write" in err
    assert TOKEN not in err


def test_a_failure_summary_is_still_written_when_the_directory_is_writable(tmp_path):
    code, output, _, _ = drive(tmp_path, post=FakePost(error=OSError("boom")))

    assert code == 1
    assert "drift check failed" in (output / "summary.md").read_text(encoding="utf-8")


def test_worker_text_in_the_summary_cannot_inject_markdown_or_html(tmp_path):
    detail = "# Pwned\n| a | b |\n<script>alert(1)</script> `code` [x](http://evil.example)"
    _, output, _, _ = drive(tmp_path, post=FakePost(409, {"detail": detail}))
    summary = (output / "summary.md").read_text(encoding="utf-8")

    assert "<script>" not in summary
    assert "`code`" not in summary
    assert "&lt;script&gt;" in summary
    reason_line = next(line for line in summary.splitlines() if line.startswith("- Reason:"))
    assert "\n" not in reason_line
    assert len(summary.splitlines()) == len(summary.rstrip("\n").splitlines())
    assert not any(line.startswith(("#", "|")) for line in summary.splitlines()[2:])
    assert read_verdict(output)["reason"].startswith("# Pwned")  # the record keeps what was said


def test_the_conflict_reason_keeps_its_300_character_cap(tmp_path):
    _, output, _, _ = drive(tmp_path, post=FakePost(409, {"detail": "x" * 1000}))

    assert len(read_verdict(output)["reason"]) == 300


# --- fix round 2: extreme alerted_at, truncated_by, dry-run artifacts ----------------------------

EXTREME_ALERTED_AT = [
    "0001-01-01T00:00:00+05:00",  # converting to UTC underflows
    "9999-12-31T23:59:59-05:00",  # converting to UTC overflows
    "2019-12-31T23:59:59+00:00",  # parses fine but is before any plausible alert
    "0001-01-01T00:00:00+00:00",
]


@pytest.mark.parametrize("alerted_at", EXTREME_ALERTED_AT)
def test_an_extreme_alerted_at_is_unreadable_so_a_reminder_is_due(alerted_at):
    previous = {**previous_verdict("breach"), "alerted_at": alerted_at}

    assert run.should_alert(previous, current_verdict("breach"), now=NOW) == "reminder"


@pytest.mark.parametrize("alerted_at", EXTREME_ALERTED_AT)
def test_an_extreme_alerted_at_is_not_carried_forward(alerted_at):
    previous = {**previous_verdict("ok"), "alerted_at": alerted_at}

    assert run.carried_alerted_at(previous, NOW) is None


def test_the_earliest_plausible_alerted_at_is_still_carried_forward():
    previous = {**previous_verdict("ok"), "alerted_at": "2020-01-01T00:00:00+00:00"}

    assert run.carried_alerted_at(previous, NOW) == "2020-01-01T00:00:00+00:00"


@pytest.mark.parametrize("alerted_at", EXTREME_ALERTED_AT)
@pytest.mark.parametrize("extra", [(), ("--dry-run",)], ids=["not-alerting", "dry-run"])
def test_an_extreme_alerted_at_never_crashes_a_run(tmp_path, alerted_at, extra):
    previous = write_previous(tmp_path, {**previous_verdict("ok"), "alerted_at": alerted_at})
    code, output, _, _ = drive(tmp_path, None, None, *extra, "--previous", str(previous))

    assert code == 0
    assert (output / "summary.md").is_file()
    assert read_verdict(output)["alerted_at"] is None


@pytest.mark.parametrize("truncated_by", ["max_runs", "deadline"])
def test_a_known_truncation_reason_is_kept(tmp_path, truncated_by):
    body = worker_response()
    body["truncated"], body["truncated_by"] = True, truncated_by
    _, output, _, _ = drive(tmp_path, post=FakePost(body=body))
    verdict = read_verdict(output)

    assert (verdict["truncated"], verdict["truncated_by"]) == (True, truncated_by)
    assert truncated_by in (output / "summary.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "hostile",
    ["<script>x</script>", "# Pwned", "`rm`", {"a": 1}, ["max_runs"], 7, "x" * 5000],
    ids=["html", "heading", "code", "dict", "list", "number", "long"],
)
def test_a_hostile_truncation_reason_becomes_null_and_never_reaches_the_summary(tmp_path, hostile):
    body = worker_response()
    body["truncated"], body["truncated_by"] = True, hostile
    code, output, _, _ = drive(tmp_path, post=FakePost(body=body))
    verdict = read_verdict(output)
    summary = (output / "summary.md").read_text(encoding="utf-8")

    assert code == 0
    assert verdict["truncated_by"] is None
    assert verdict["truncated"] is False
    assert "<script>" not in summary
    assert "Pwned" not in summary
    assert "`rm`" not in summary


def test_summary_markdown_escapes_truncated_by_even_if_it_were_unexpected():
    document = verdict_with_features(
        truncated=True, truncated_by="<b>x</b>", reason=None, model_package="p", runs=1,
        window_hours=24, run_url="",
    )  # fmt: skip

    assert "<b>" not in run.summary_markdown(document, None)


def unscored_input_drive(tmp_path: Path):
    """A reference and live counts where an input the worker never serves live has shifted."""
    reference = reference_document()
    reference["features"]["tests_per_step"] = dict(reference["features"]["latency_a"])
    body = worker_response()
    body["features"]["tests_per_step"] = {"counts": [1000, 0, 0, 0], "missing": 0}
    return drive(tmp_path, FakeGcloud(reference=reference), FakePost(body=body))


def test_an_input_with_no_live_producer_is_left_out_and_named(tmp_path):
    code, output, _, _ = unscored_input_drive(tmp_path)

    assert code == 0
    verdict = read_verdict(output)
    assert verdict["status"] == "ok"
    assert verdict["unscored"] == ["tests_per_step"]
    assert "tests_per_step" not in verdict["features"]
    summary = (output / "summary.md").read_text(encoding="utf-8")
    assert "- Not scored (no live producer): tests_per_step" in summary


def test_counts_the_worker_did_not_send_for_an_unscored_input_are_not_required(tmp_path):
    reference = reference_document()
    reference["features"]["tests_per_step"] = dict(reference["features"]["latency_a"])
    body = worker_response()  # no entry at all for tests_per_step
    code, output, _, _ = drive(tmp_path, FakeGcloud(reference=reference), FakePost(body=body))

    assert code == 0
    assert read_verdict(output)["status"] == "ok"
    assert read_verdict(output)["unscored"] == ["tests_per_step"]


def test_the_summary_escapes_unscored_names():
    document = verdict_with_features(
        unscored=["<b>x</b>"], truncated=False, reason=None, model_package="p", runs=1,
        window_hours=24, run_url="",
    )  # fmt: skip

    summary = run.summary_markdown(document, None)

    assert "<b>" not in summary
    assert "&lt;b&gt;x&lt;/b&gt;" in summary


def test_the_summary_has_no_unscored_line_when_every_input_is_scored():
    document = verdict_with_features(
        truncated=False, reason=None, model_package="p", runs=1, window_hours=24, run_url=""
    )

    assert "Not scored" not in run.summary_markdown(document, None)


def test_a_dry_run_marks_its_verdict_and_a_normal_run_does_not(tmp_path):
    (tmp_path / "dry").mkdir()
    (tmp_path / "real").mkdir()
    gcloud, post = breach_gcloud_and_post()
    _, dry, _, _ = drive(tmp_path / "dry", gcloud, post, "--dry-run")
    _, real, _, _ = drive(tmp_path / "real", *breach_gcloud_and_post())

    assert read_verdict(dry)["dry_run"] is True
    assert "dry_run" not in read_verdict(real)


def test_a_previous_verdict_from_a_dry_run_is_ignored():
    previous = {**previous_verdict("warn", alerted_at=None), "dry_run": True}

    assert run.should_alert(previous, current_verdict("warn"), now=NOW) == "changed"
    assert run.usable_previous(previous, current_verdict("warn")) is None


def test_a_later_real_run_after_a_dry_run_first_warn_reports_changed_not_reminder(tmp_path):
    drifted = ("latency_a",)  # one breaching feature: a warn verdict
    (tmp_path / "dry").mkdir()
    _, dry, _, _ = drive(
        tmp_path / "dry", FakeGcloud(), FakePost(body=worker_response(drifted)), "--dry-run"
    )
    assert read_verdict(dry)["status"] == "warn"
    assert not (dry / "slack.json").exists()

    (tmp_path / "real").mkdir()
    _, real, _, _ = drive(
        tmp_path / "real",
        FakeGcloud(),
        FakePost(body=worker_response(drifted)),
        "--previous",
        str(dry / "drift-verdict.json"),
    )
    text = json.loads((real / "slack.json").read_text(encoding="utf-8"))["text"]

    assert "(changed)" in text
    assert "dry_run" not in read_verdict(real)
