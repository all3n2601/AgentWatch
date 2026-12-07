"""demo_drift.py: synthetic runs that sit inside or far outside a training reference. The HTTP
call is injected, so no test touches a network; posted step events are turned into feature rows
with the repo's own agentwatch_features code and binned with the reference builder's rule."""

import hashlib
import http.server
import importlib.util
import json
import math
import re
import threading
from bisect import bisect_left
from collections import Counter, defaultdict
from pathlib import Path
from typing import ClassVar
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from agentwatch_features import compute_feature_rows_v2, compute_feature_rows_v5
from agentwatch_sdk.live import RunCreate, StepEvent

SCRIPT = Path(__file__).resolve().parents[1] / "demo_drift.py"
spec = importlib.util.spec_from_file_location("demo_drift", SCRIPT)
demo_drift = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo_drift)

TOKEN_ENV = "AGENTWATCH_DEMO_TOKEN"
TOKEN = "aw_live_demo-secret-0123456789"
CANDIDATE_URL = "https://agentwatch-worker-candidate-abc123xyz-uc.a.run.app"
DRIVEN = ("queue_seconds", "execution_seconds", "cpu_seconds", "previous_step_gap_seconds")

# A small reference in the reference-stats-v1 format: deciles would have ten bins; five do here.
REFERENCE_FEATURES = {
    "queue_seconds": {
        "kind": "numeric",
        "edges": [0.0, 0.001, 0.002, 0.005, 0.01],
        "shares": [0.1, 0.2, 0.2, 0.2, 0.2, 0.1],
        "missing_share": 0.0,
    },
    "execution_seconds": {
        "kind": "numeric",
        "edges": [0.5, 1.0, 2.0, 4.0, 8.0],
        "shares": [0.1, 0.2, 0.2, 0.2, 0.2, 0.1],
        "missing_share": 0.0,
    },
    "duration_seconds": {
        "kind": "numeric",
        "edges": [0.5, 1.0, 2.0, 4.0, 8.5],
        "shares": [0.1, 0.2, 0.2, 0.2, 0.2, 0.1],
        "missing_share": 0.0,
    },
    "cpu_seconds": {
        "kind": "numeric",
        "edges": [0.01, 0.1, 0.5, 1.0, 2.0],
        "shares": [0.05, 0.25, 0.2, 0.2, 0.2, 0.1],
        "missing_share": 0.0,
    },
    "previous_step_gap_seconds": {
        "kind": "numeric",
        "edges": [0.01, 0.05, 0.1, 0.5, 1.0],
        "shares": [0.1, 0.2, 0.2, 0.2, 0.15, 0.1],
        "missing_share": 0.05,
    },
    "telemetry_sample_count": {
        "kind": "numeric",
        "edges": [],
        "shares": [1.0],
        "missing_share": 0.0,
    },
    "cpu_pressure_available": {
        "kind": "category",
        "categories": ["False", "True"],
        "shares": [0.3, 0.7],
        "missing_share": 0.0,
    },
}


def reference_document(feature_version="step-features-v5", features=None, **overrides):
    document = {
        "version": "reference-stats-v1",
        "feature_version": feature_version,
        "model_identity": "m-fixture",
        "classifier_sha256": "0" * 64,
        "split_sha256": "1" * 64,
        "rows": 1000,
        "features": REFERENCE_FEATURES if features is None else features,
    }
    return document | overrides


@pytest.fixture
def reference(tmp_path):
    path = tmp_path / "reference-stats.json"
    path.write_text(json.dumps(reference_document()))
    return path


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv(TOKEN_ENV, TOKEN)


class FakeWorker:
    """The live API's answers to the demo's four requests per run, with an optional failure."""

    def __init__(self, fail=None):
        self.fail = fail  # (call number, status) or (call number, exception)
        self.calls = []

    def __call__(self, url, body, headers, timeout):
        self.calls.append(
            {"url": url, "body": json.loads(body), "headers": dict(headers), "timeout": timeout}
        )
        if self.fail is not None and len(self.calls) == self.fail[0]:
            outcome = self.fail[1]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome, json.dumps({"detail": "refused"})
        path, payload = urlsplit(url).path, self.calls[-1]["body"]
        if path == "/v1/live/runs":
            return 201, json.dumps({"run_id": str(uuid4()), "created": True})
        run_id = path.split("/")[4]
        if path.endswith("/state"):
            revision = 1 if payload["state"] == "running" else 2
            return 200, json.dumps({"run_id": run_id, "revision": revision, "changed": True})
        acknowledgements = [
            {"record_id": record["event_id"], "disposition": "applied"}
            for record in payload["records"]
        ]
        return 200, json.dumps(
            {
                "run_id": run_id,
                "added": len(acknowledgements),
                "acknowledgements": acknowledgements,
                "gaps": [],
            }
        )

    def paths(self, suffix):
        return [call for call in self.calls if urlsplit(call["url"]).path.endswith(suffix)]

    def registrations(self):
        return [
            call["body"] for call in self.calls if urlsplit(call["url"]).path == "/v1/live/runs"
        ]

    def batches(self):
        return [call["body"]["records"] for call in self.paths("/records")]


def run_demo(reference, phase="baseline", runs=3, url=CANDIDATE_URL, worker=None, extra=()):
    worker = FakeWorker() if worker is None else worker
    argv = [
        "--worker-url",
        url,
        "--token-env",
        TOKEN_ENV,
        "--reference",
        str(reference),
        "--phase",
        phase,
        "--runs",
        str(runs),
        *extra,
    ]
    return demo_drift.main(argv, post=worker), worker


def posted_features(worker, compute=compute_feature_rows_v5):
    """Each feature's values over every posted step, computed from the posted step events."""
    values = defaultdict(list)
    for records in worker.batches():
        events = [StepEvent.model_validate(record) for record in records]
        computed = compute(events, [], None)
        assert not computed.invalid_step_ids and not computed.incomplete_step_ids
        for row in computed.rows:
            for name, value in row.features.model_dump().items():
                values[name].append(value)
    return values


def bins_of(name, values):
    return [bisect_left(REFERENCE_FEATURES[name]["edges"], value) for value in values]


# Host allowlist


@pytest.mark.parametrize(
    "url",
    [
        "https://agentwatch-worker-abc123xyz-uc.a.run.app",
        "https://agentwatch-worker-123456789012.us-central1.run.app",
        "https://v-0123456789ab---agentwatch-worker-abc123xyz-uc.a.run.app",
        "https://AGENTWATCH-WORKER-abc123xyz-uc.a.run.app/",
    ],
)
def test_the_production_service_is_refused_before_any_request(reference, capsys, url):
    code, worker = run_demo(reference, url=url)
    assert code == demo_drift.EXIT_USAGE
    assert worker.calls == []
    assert "refusing the production service agentwatch-worker" in capsys.readouterr().err


@pytest.mark.parametrize(
    "url",
    [
        "https://worker.example.com",
        "https://agentwatch-worker-candidate-abc.a.run.app.example.com",
        "https://evil---agentwatch-worker-candidate-abc.example.com",
        "https://other-service-abc-uc.a.run.app",
        "https://10.0.0.1:8090",
        "https://localhost.example.com",
    ],
)
def test_an_unknown_host_is_refused_before_any_request(reference, capsys, url):
    code, worker = run_demo(reference, url=url)
    assert code == demo_drift.EXIT_USAGE
    assert worker.calls == []
    assert "refusing host" in capsys.readouterr().err


@pytest.mark.parametrize(
    "url",
    [
        "http://agentwatch-worker-candidate-abc.a.run.app",
        "http://v-0123456789ab---agentwatch-worker-candidate-abc.a.run.app",
    ],
)
def test_plain_http_to_the_candidate_is_refused_before_any_request(reference, capsys, url):
    code, worker = run_demo(reference, url=url)
    assert code == demo_drift.EXIT_USAGE
    assert worker.calls == []
    assert "must use https for any host other than loopback" in capsys.readouterr().err


@pytest.mark.parametrize("url", ["http://localhost:8090", "http://127.0.0.1:8090", "http://[::1]"])
def test_plain_http_to_loopback_is_accepted(reference, url):
    code, worker = run_demo(reference, url=url, runs=1)
    assert code == 0
    assert len(worker.registrations()) == 1


def test_a_candidate_name_without_a_hash_is_refused():
    # Read as the production service with the hash "candidate"; refused either way.
    with pytest.raises(demo_drift.DemoError, match="refusing"):
        demo_drift.check_worker_url("https://agentwatch-worker-candidate.a.run.app")


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("ftp://127.0.0.1", "http or https"),
        ("https://user:pass@agentwatch-worker-candidate-abc.a.run.app", "user information"),
        ("https://user@127.0.0.1", "user information"),
        ("https://agentwatch-worker-candidate-abc.a.run.app/v1", "base URL"),
        ("https://agentwatch-worker-candidate-abc.a.run.app?x=1", "base URL"),
        ("http://127.0.0.1:notaport", "not a valid URL"),
        ("http://[::1", "not a valid URL"),
    ],
)
def test_malformed_or_credentialed_urls_are_refused(url, message):
    with pytest.raises(demo_drift.DemoError, match=message):
        demo_drift.check_worker_url(url)


@pytest.mark.parametrize(
    ("url", "base"),
    [
        (CANDIDATE_URL, CANDIDATE_URL),
        (
            "https://v-0123456789ab---agentwatch-worker-candidate-abc123xyz-uc.a.run.app/",
            "https://v-0123456789ab---agentwatch-worker-candidate-abc123xyz-uc.a.run.app",
        ),
        (
            "https://agentwatch-worker-candidate-123456789012.us-central1.run.app",
            "https://agentwatch-worker-candidate-123456789012.us-central1.run.app",
        ),
        ("http://localhost:8090", "http://localhost:8090"),
        ("http://127.0.0.1:8090/", "http://127.0.0.1:8090"),
        ("http://127.1.2.3", "http://127.1.2.3"),
        ("http://[::1]:8090", "http://[::1]:8090"),
    ],
)
def test_candidate_and_loopback_urls_are_accepted(url, base):
    assert demo_drift.check_worker_url(url) == base


def test_a_tagged_candidate_url_receives_the_runs(reference):
    url = "https://v-0123456789ab---agentwatch-worker-candidate-abc123xyz-uc.a.run.app"
    code, worker = run_demo(reference, url=url, runs=1)
    assert code == 0
    assert all(call["url"].startswith(url + "/v1/live/runs") for call in worker.calls)


# Posted runs


def test_exactly_n_runs_are_posted_each_marked_synthetic(reference):
    code, worker = run_demo(reference, runs=4)
    assert code == 0
    registrations = worker.registrations()
    assert len(registrations) == 4
    for body in registrations:
        RunCreate.model_validate(body)
        assert body["task_id"] == "agentwatch-demo-synthetic"
        assert body["model"] == "synthetic-drift-demo"
        assert body["configuration_digest"] == demo_drift.SYNTHETIC_CONFIGURATION_DIGEST
        assert "metadata" not in body
    assert len({body["request_id"] for body in registrations}) == 4
    assert len(worker.batches()) == 4
    completions = [call for call in worker.paths("/state") if call["body"]["state"] == "completed"]
    assert len(completions) == 4
    for records in worker.batches():
        assert len(records) == demo_drift.STEPS_PER_RUN * demo_drift.EVENTS_PER_STEP
        assert {record["task_id"] for record in records} == {"agentwatch-demo-synthetic"}
    assert all(call["timeout"] == demo_drift.REQUEST_TIMEOUT_SECONDS for call in worker.calls)


def test_the_digest_is_the_sha256_of_the_documented_constant():
    expected = hashlib.sha256(demo_drift.SYNTHETIC_CONFIGURATION.encode()).hexdigest()
    assert demo_drift.SYNTHETIC_CONFIGURATION_DIGEST == expected


def test_baseline_lands_across_the_training_bins_in_proportion(reference):
    runs = 10
    code, worker = run_demo(reference, runs=runs)
    assert code == 0
    values = posted_features(worker)
    for name in DRIVEN:
        measured = [value for value in values[name] if value is not None]
        edges = REFERENCE_FEATURES[name]["edges"]
        shares = REFERENCE_FEATURES[name]["shares"]
        counts = Counter(bins_of(name, measured))
        for index, share in enumerate(shares):
            expected = share / sum(shares)
            assert abs(counts[index] / len(measured) - expected) <= 1 / len(measured), name
        inner = sum(counts[index] for index in range(1, len(edges)))
        assert inner / len(measured) == pytest.approx(sum(shares[1:-1]) / sum(shares), abs=0.01)
        # Inside the training range: the outer bins reach one bin width past the edges.
        assert min(measured) >= max(edges[0] - (edges[1] - edges[0]), 0.0)
        assert max(measured) <= edges[-1] + (edges[-1] - edges[-2])
    # Only the first step of each run has no previous step.
    assert values["previous_step_gap_seconds"].count(None) == runs
    assert len(values["queue_seconds"]) == runs * demo_drift.STEPS_PER_RUN


def test_shifted_puts_every_driven_value_in_the_top_bin(reference):
    code, worker = run_demo(reference, phase="shifted", runs=3)
    assert code == 0
    values = posted_features(worker)
    for name in (*DRIVEN, "duration_seconds"):
        measured = [value for value in values[name] if value is not None]
        edges = REFERENCE_FEATURES[name]["edges"]
        assert set(bins_of(name, measured)) == {len(edges)}, name
        # Beyond every baseline value, which stays within one bin width of the top edge.
        assert min(measured) > edges[-1] + (edges[-1] - edges[-2]), name


def test_a_feature_without_edges_is_reported_and_not_driven(reference, capsys):
    features = {
        **REFERENCE_FEATURES,
        "cpu_seconds": {"kind": "numeric", "edges": [], "shares": [1.0], "missing_share": 0.0},
    }
    reference.write_text(json.dumps(reference_document(features=features)))
    code, worker = run_demo(reference, phase="shifted", runs=1)
    assert code == 0
    out = capsys.readouterr().out
    assert "cpu_seconds: no training range: held fixed" in out
    assert "not driven (2): telemetry_sample_count, cpu_pressure_available" in out
    assert set(posted_features(worker)["cpu_seconds"]) == {demo_drift.FIXED_SECONDS["cpu_seconds"]}


@pytest.mark.parametrize("phase", ["baseline", "shifted"])
def test_cpu_seconds_honours_the_reference_missing_share(reference, capsys, phase):
    cpu = {
        "kind": "numeric",
        "edges": [0.01, 0.1, 0.5, 1.0, 2.0],
        "shares": [0.02, 0.05, 0.04, 0.04, 0.03, 0.02],  # 0.2 measured
        "missing_share": 0.8,
    }
    reference.write_text(
        json.dumps(reference_document(features={**REFERENCE_FEATURES, "cpu_seconds": cpu}))
    )
    runs = 5
    code, worker = run_demo(reference, phase=phase, runs=runs)
    assert code == 0
    steps = runs * demo_drift.STEPS_PER_RUN
    values = posted_features(worker)["cpu_seconds"]
    assert values.count(None) == round(0.8 * steps)
    measured = [value for value in values if value is not None]
    bins = Counter(bisect_left(cpu["edges"], value) for value in measured)
    if phase == "shifted":
        assert set(bins) == {len(cpu["edges"])}
    else:
        for index, share in enumerate(cpu["shares"]):
            assert abs(bins[index] / steps - share) <= 1 / steps
    # A missing reading is posted with both fields null, spread over the runs.
    completed = [r for records in worker.batches() for r in records if r["state"] == "completed"]
    assert all((r["cpu_seconds"] is None) == (r["cpu_scope"] is None) for r in completed)
    per_run = [
        sum(r["cpu_seconds"] is None for r in records if r["state"] == "completed")
        for records in worker.batches()
    ]
    assert sum(1 for count in per_run if count) > 1  # spread over runs, not bunched
    assert f"{round(0.8 * steps)} missing (training missing share 0.8)" in capsys.readouterr().out


def test_an_all_missing_cpu_reference_posts_no_cpu_time(reference):
    cpu = {"kind": "numeric", "edges": [], "shares": [0.0], "missing_share": 1.0}
    reference.write_text(
        json.dumps(reference_document(features={**REFERENCE_FEATURES, "cpu_seconds": cpu}))
    )
    code, worker = run_demo(reference, runs=1)
    assert code == 0
    assert set(posted_features(worker)["cpu_seconds"]) == {None}


def test_a_step_features_v2_reference_drives_the_v2_timings(reference):
    features = {
        name: entry
        for name, entry in REFERENCE_FEATURES.items()
        if name != "previous_step_gap_seconds"
    }
    reference.write_text(json.dumps(reference_document("step-features-v2", features)))
    code, worker = run_demo(reference, phase="shifted", runs=2)
    assert code == 0
    values = posted_features(worker, compute_feature_rows_v2)
    for name in ("queue_seconds", "execution_seconds", "cpu_seconds", "duration_seconds"):
        assert set(bins_of(name, values[name])) == {len(REFERENCE_FEATURES[name]["edges"])}


# Reference validation


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (reference_document(version="reference-stats-v2"), "unknown reference version"),
        (reference_document("step-features-v4"), "unsupported feature_version 'step-features-v4'"),
        (
            reference_document(features={"not_an_input": REFERENCE_FEATURES["cpu_seconds"]}),
            "not inputs of step-features-v5",
        ),
        (
            reference_document(
                features={
                    "cpu_seconds": {
                        "kind": "numeric",
                        "edges": [2, 1],
                        "shares": [0, 1, 0],
                        "missing_share": 0,
                    }
                }
            ),
            "strictly increasing",
        ),
        (
            reference_document(
                features={
                    "cpu_seconds": {
                        "kind": "numeric",
                        "edges": [1],
                        "shares": [1],
                        "missing_share": 0,
                    }
                }
            ),
            "len\\(edges\\) \\+ 1",
        ),
        (reference_document(features={"cpu_seconds": {"kind": "histogram"}}), "unknown kind"),
        (
            reference_document(
                features={"cpu_seconds": REFERENCE_FEATURES["cpu_pressure_available"]}
            ),
            "must be numeric",
        ),
    ],
)
def test_an_unusable_reference_is_refused_before_any_request(reference, capsys, document, message):
    reference.write_text(json.dumps(document))
    code, worker = run_demo(reference)
    assert code == demo_drift.EXIT_USAGE
    assert worker.calls == []
    assert re.search(message, capsys.readouterr().err)


def test_a_missing_reference_file_is_refused(tmp_path, capsys):
    code, worker = run_demo(tmp_path / "absent.json")
    assert code == demo_drift.EXIT_USAGE and worker.calls == []
    assert "cannot read the reference" in capsys.readouterr().err


# Token handling


def test_a_missing_or_empty_token_variable_fails_clearly(reference, monkeypatch, capsys):
    monkeypatch.delenv(TOKEN_ENV)
    code, worker = run_demo(reference)
    assert code == demo_drift.EXIT_USAGE and worker.calls == []
    assert f"environment variable {TOKEN_ENV} is unset or empty" in capsys.readouterr().err
    monkeypatch.setenv(TOKEN_ENV, "")
    code, worker = run_demo(reference)
    assert code == demo_drift.EXIT_USAGE and worker.calls == []


def test_a_token_passed_as_the_variable_name_is_not_echoed(reference, capsys):
    argv = [
        "--worker-url",
        CANDIDATE_URL,
        "--token-env",
        TOKEN,
        "--reference",
        str(reference),
        "--phase",
        "baseline",
        "--runs",
        "1",
    ]
    worker = FakeWorker()
    assert demo_drift.main(argv, post=worker) == demo_drift.EXIT_USAGE
    captured = capsys.readouterr()
    assert worker.calls == []
    assert TOKEN not in captured.out + captured.err
    assert "NAME of an environment variable" in captured.err


def test_a_token_with_whitespace_is_refused_without_echoing_it(reference, monkeypatch, capsys):
    monkeypatch.setenv(TOKEN_ENV, TOKEN + "\n")
    code, worker = run_demo(reference)
    captured = capsys.readouterr()
    assert code == demo_drift.EXIT_USAGE and worker.calls == []
    assert TOKEN not in captured.out + captured.err


@pytest.mark.parametrize(
    "fail",
    [
        None,
        (1, 401),
        (3, 500),
        (6, OSError(f"connection reset while sending Bearer {TOKEN}")),
        (2, 302),
    ],
)
def test_the_token_is_never_printed(reference, capsys, fail):
    run_demo(reference, runs=2, worker=FakeWorker(fail=fail))
    captured = capsys.readouterr()
    assert TOKEN not in captured.out + captured.err


def test_the_token_is_sent_only_as_the_bearer_header(reference):
    _, worker = run_demo(reference, runs=1)
    for call in worker.calls:
        assert call["headers"]["Authorization"] == f"Bearer {TOKEN}"
        assert TOKEN not in json.dumps(call["body"]) and TOKEN not in call["url"]
    assert TOKEN not in repr(demo_drift.LiveWorker(CANDIDATE_URL, TOKEN, worker))


# Run count bounds


@pytest.mark.parametrize("runs", ["0", "-1", str(demo_drift.MAX_RUNS + 1), "two", "1.5"])
def test_runs_out_of_bounds_are_refused(reference, runs, capsys):
    code, worker = run_demo(reference, runs=runs)
    assert code == demo_drift.EXIT_USAGE and worker.calls == []
    assert f"--runs must be an integer from 1 to {demo_drift.MAX_RUNS}" in capsys.readouterr().err


@pytest.mark.parametrize(
    "extra",
    [
        [TOKEN],  # a token pasted as a stray positional argument
        [f"--token={TOKEN}"],
        [f"--tok={TOKEN}"],  # an abbreviation is not taken for --token-env
    ],
)
def test_a_stray_argument_is_refused_without_echoing_it(reference, capsys, extra):
    with pytest.raises(SystemExit) as raised:
        run_demo(reference, runs=1, extra=extra)
    assert raised.value.code == demo_drift.EXIT_USAGE
    captured = capsys.readouterr()
    assert TOKEN not in captured.out + captured.err
    assert "values are not repeated" in captured.err


def test_a_bad_phase_value_is_refused_without_echoing_it(reference, capsys):
    code, worker = run_demo(reference, phase=TOKEN)
    assert code == demo_drift.EXIT_USAGE and worker.calls == []
    captured = capsys.readouterr()
    assert TOKEN not in captured.out + captured.err
    assert "--phase must be one of baseline, shifted" in captured.err


def test_a_missing_required_option_is_named(capsys):
    with pytest.raises(SystemExit):
        demo_drift.main(["--worker-url", CANDIDATE_URL], post=FakeWorker())
    assert "the following arguments are required: --token-env" in capsys.readouterr().err


def test_the_upper_bound_is_accepted(reference):
    code, worker = run_demo(reference, phase="shifted", runs=demo_drift.MAX_RUNS)
    assert code == 0
    assert len(worker.registrations()) == demo_drift.MAX_RUNS


# Failures


def test_an_http_failure_stops_at_the_first_failed_request(reference, capsys):
    # Four requests per run (register, start, events, complete): the seventh is the second
    # run's batch of step events.
    worker = FakeWorker(fail=(7, 422))
    code, _ = run_demo(reference, runs=3, worker=worker)
    assert code == demo_drift.EXIT_FAILED
    assert len(worker.calls) == 7
    err = capsys.readouterr().err
    assert "/records returned HTTP 422" in err
    assert "left open" in err
    assert "Stopped after 1 of 3 runs were posted" in err


def test_a_rejected_token_names_the_status_and_endpoint(reference, capsys):
    code, worker = run_demo(reference, worker=FakeWorker(fail=(1, 401)))
    assert code == demo_drift.EXIT_FAILED and len(worker.calls) == 1
    err = capsys.readouterr().err
    assert "POST /v1/live/runs returned HTTP 401: the worker rejected the token" in err
    assert "Stopped after 0 of 3 runs were posted" in err


def test_a_transport_failure_reports_only_its_type(reference, capsys):
    worker = FakeWorker(fail=(1, TimeoutError("timed out")))
    code, _ = run_demo(reference, worker=worker)
    assert code == demo_drift.EXIT_FAILED
    assert "POST /v1/live/runs failed: TimeoutError" in capsys.readouterr().err


def test_a_timed_out_completion_reports_the_run_state_as_unknown(reference, capsys):
    worker = FakeWorker(fail=(4, TimeoutError("timed out")))
    code, _ = run_demo(reference, worker=worker)
    assert code == demo_drift.EXIT_FAILED and len(worker.calls) == 4
    err = capsys.readouterr().err
    assert "its state is unknown" in err and "left open" not in err
    assert "Stopped after 0 of 3 runs were posted" in err


def test_a_refused_completion_leaves_the_run_open(reference, capsys):
    code, _ = run_demo(reference, worker=FakeWorker(fail=(4, 409)))
    assert code == demo_drift.EXIT_FAILED
    assert "left open" in capsys.readouterr().err


# default_post against a local server (127.0.0.1 only)


class LocalHandler(http.server.BaseHTTPRequestHandler):
    hits: ClassVar[list[str]] = []

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        LocalHandler.hits.append(self.path)
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = b"x" * (demo_drift.MAX_RESPONSE_BYTES * 2)
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def local_server():
    LocalHandler.hits = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_default_post_refuses_a_redirect(local_server):
    status, _ = demo_drift.default_post(
        local_server + "/redirect", b"{}", {"Authorization": f"Bearer {TOKEN}"}, 5
    )
    assert status == 302
    assert LocalHandler.hits == ["/redirect"]  # /elsewhere never received the token


def test_default_post_reads_at_most_the_response_bound(local_server):
    status, body = demo_drift.default_post(local_server + "/large", b"{}", {}, 5)
    assert status == 200
    assert len(body) == demo_drift.MAX_RESPONSE_BYTES


def test_an_unapplied_event_stops_the_demo(reference, capsys):
    class PendingWorker(FakeWorker):
        def __call__(self, url, body, headers, timeout):
            status, text = super().__call__(url, body, headers, timeout)
            if url.endswith("/records"):
                result = json.loads(text)
                result["acknowledgements"][0]["disposition"] = "pending"
                text = json.dumps(result)
            return status, text

    code, worker = run_demo(reference, worker=PendingWorker())
    assert code == demo_drift.EXIT_FAILED
    assert len(worker.calls) == 3
    assert "did not apply every step event" in capsys.readouterr().err


def test_the_plan_is_deterministic(reference):
    loaded = demo_drift.load_reference(reference)
    first = demo_drift.build_plan(loaded, "baseline", 2)
    assert first.runs == demo_drift.build_plan(loaded, "baseline", 2).runs
    assert all(math.isfinite(step.cpu_seconds) for run in first.runs for step in run)
