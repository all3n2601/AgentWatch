"""demo_drift.py: synthetic runs whose step-features-v2 inputs follow, or have timings shifted
above, a training reference. The HTTP calls are injected, so no test touches a network beyond a
127.0.0.1 server; posted payloads are turned into feature rows with agentwatch_features and scored
with the monitor's own code (deploy/model-monitor/run.py's drift request specs,
agentwatch_worker.drift binning, then deploy/model-monitor/decide.py under drift-v1.toml).

ACCEPTANCE CRITERION (declared 2026-12-07 before evaluation; see the script's docstring): 25
baseline runs score `ok`, and those 25 baseline runs plus 25 shifted runs in one window score
`breach`, against the candidate lane's reference with drift-v1.toml unchanged. It is checked here
on a small v2 fixture reference with realistic missing shares, and on the real reference when
AGENTWATCH_DEMO_REFERENCE names the downloaded file (it is not in the repository).
"""

import hashlib
import http.server
import importlib.util
import json
import os
import re
import threading
from bisect import bisect_left
from collections import Counter, defaultdict
from pathlib import Path
from typing import ClassVar
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from agentwatch_features import compute_feature_rows_v2
from agentwatch_sdk.live import ResourceSample, RunCreate, StepEvent
from agentwatch_worker.attribution import model_input_row
from agentwatch_worker.drift import FeatureSpec, bin_counts

DIAGNOSTICS = Path(__file__).resolve().parents[1]
SCRIPT = DIAGNOSTICS / "demo_drift.py"
spec = importlib.util.spec_from_file_location("demo_drift", SCRIPT)
demo_drift = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo_drift)

MONITOR = DIAGNOSTICS.parent / "model-monitor"
# run.py loads its own decide.py; the tests score with the module the monitor job runs.
monitor_run = demo_drift.load_by_path("monitor_run_for_tests", MONITOR / "run.py")
DRIFT_V1 = MONITOR / "drift-v1.toml"
ACCEPTANCE_RUNS = 25

TOKEN_ENV = "AGENTWATCH_DEMO_TOKEN"
TOKEN = "aw_live_demo-secret-0123456789"
CANDIDATE_HOST = "agentwatch-worker-candidate-wpszzd7ura-uc.a.run.app"
CANDIDATE_URL = f"https://{CANDIDATE_HOST}"
PRODUCTION_HOST = "agentwatch-worker-wpszzd7ura-uc.a.run.app"
# The classifier hash the fixture reference records, and the one a worker serving it reports.
FIXTURE_CLASSIFIER_SHA256 = "0" * 64


def numeric(edges, shares, missing_share=0.0):
    return {"kind": "numeric", "edges": edges, "shares": shares, "missing_share": missing_share}


def quintiles(edges, missing_share=0.0):
    share = (1 - missing_share) / 5
    return numeric(edges, [share] * 5, missing_share)


def category(shares):
    return {
        "kind": "category",
        "categories": ["False", "True"],
        "shares": shares,
        "missing_share": 0.0,
    }


# A small step-features-v2 reference in the reference-stats-v1 format, shaped like the candidate
# lane's (deciles there, quintiles here): the same missing shares, and the same inputs never
# measured live.
REFERENCE_FEATURES = {
    "queue_seconds": quintiles([0.0005, 0.0007, 0.001, 0.003]),
    "execution_seconds": quintiles([0.001, 0.08, 0.16, 0.26]),
    "duration_seconds": quintiles([0.002, 0.09, 0.17, 0.27]),
    "cpu_seconds": quintiles([0.035, 0.042, 0.048, 0.055], missing_share=0.80),
    "queue_fraction": quintiles([0.002, 0.005, 0.02, 0.3]),
    "cpu_pressure_max_avg10": quintiles([3.9, 4.96, 8.48, 15.14], missing_share=0.886),
    "cpu_pressure_available": category([0.886, 0.114]),
    "cgroup_throttled_usec_delta": numeric([], [0.004], 0.996),
    "cgroup_available": category([0.996, 0.004]),
    "telemetry_sample_count": numeric([0.0, 1.0], [0.886, 0.110, 0.004]),
    "telemetry_coverage": numeric([1.0], [0.017, 0.0], 0.983),
    "workload_iterations": numeric([], [0.0], 1.0),
    "tests_per_step": numeric([], [0.0], 1.0),
    "worker_capacity": numeric([], [0.0], 1.0),
    "cpu_psi_stall_fraction": quintiles([0.03, 0.04, 0.05, 0.07], missing_share=0.14),
    "cgroup_psi_stall_fraction": quintiles([0.003, 0.008, 0.014, 0.025], missing_share=0.14),
    "cgroup_cpu_usage_rate": quintiles([0.07, 0.12, 0.18, 0.4], missing_share=0.14),
    "cpu_window_seconds": quintiles([0.2499, 0.2501, 0.4999, 0.5063], missing_share=0.14),
}
TIMINGS = ("queue_seconds", "execution_seconds", "duration_seconds")


def reference_document(feature_version="step-features-v2", features=None, **overrides):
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


def model_identity(classifier_sha256=FIXTURE_CLASSIFIER_SHA256):
    return {
        "training_version": "training-fixture",
        "calibration_version": "calibration-fixture",
        "classifier_sha256": classifier_sha256,
        "regressor_sha256": "2" * 64,
        "preprocessing_sha256": "3" * 64,
        "calibration_sha256": "4" * 64,
        "temperature": 1.0,
        "abstention_threshold": 0.5,
        "class_order": ["none", "queue"],
        "blocks_promotion": False,
    }


def model_status(feature_version="step-features-v2", **overrides):
    status = {
        "state": "ready_not_promoted",
        "reason": None,
        "identity": model_identity(),
        "not_promoted": True,
        "serving_key": "rules-v1+model-fixture",
        "feature_version": feature_version,
    }
    return status | overrides


class FakeWorker:
    """The live API's answers to the demo's POSTs, with an optional failure, and to its model
    status GET (`fetch`), which is recorded apart so POSTs keep their call numbers."""

    def __init__(self, fail=None, status=None):
        self.fail = fail  # (call number, status) or (call number, exception)
        self.calls = []
        # (HTTP status, body) or an exception for the model status GET.
        self.status = (200, json.dumps(model_status())) if status is None else status
        self.fetches = []

    def fetch(self, url, headers, timeout):
        self.fetches.append({"url": url, "headers": dict(headers), "timeout": timeout})
        if isinstance(self.status, Exception):
            raise self.status
        return self.status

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
            {"record_id": record.get("event_id") or record["sample_id"], "disposition": "applied"}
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

    def records_by_run(self):
        """Every posted record, per run, in posting order (a run may take several batches)."""
        runs = defaultdict(list)
        for call in self.paths("/records"):
            runs[urlsplit(call["url"]).path.split("/")[4]].extend(call["body"]["records"])
        return list(runs.values())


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
    return demo_drift.main(argv, post=worker, fetch=worker.fetch), worker


def posted_rows(worker):
    """Each posted run's step-features-v2 rows, from its posted events and samples."""
    interval = {body["sampling_interval_seconds"] for body in worker.registrations()}
    assert interval == {demo_drift.SAMPLING_INTERVAL_SECONDS}
    (declared,) = interval
    rows_by_run = []
    for records in worker.records_by_run():
        events = [StepEvent.model_validate(r) for r in records if r["record_type"] == "step_event"]
        samples = [
            ResourceSample.model_validate(r)
            for r in records
            if r["record_type"] == "resource_sample"
        ]
        computed = compute_feature_rows_v2(events, samples, declared)
        assert not computed.invalid_step_ids and not computed.incomplete_step_ids
        assert len(computed.rows) == demo_drift.STEPS_PER_RUN
        rows_by_run.append(computed.rows)
    return rows_by_run


def posted_values(worker):
    values = defaultdict(list)
    for rows in posted_rows(worker):
        for row in rows:
            for name, value in model_input_row(row).items():
                values[name].append(value)
    return values


def monitor_verdict(document, rows_by_run):
    """The monitor's verdict on these rows: run.py's drift request specs, the worker's binning,
    then decide.py."""
    inputs = [model_input_row(row) for rows in rows_by_run for row in rows]
    thresholds = monitor_run.load_thresholds(DRIFT_V1)
    features = {}
    for entry in monitor_run.drift_request(document, thresholds)["features"]:
        spec = FeatureSpec(**entry)
        counts, missing = bin_counts([row[spec.name] for row in inputs], spec)
        features[spec.name] = {"counts": counts, "missing": missing}
    counts = {"steps": len(inputs), "runs": len(rows_by_run), "features": features}
    return monitor_run.decide(document, counts, thresholds)


def bins_of(name, values):
    return [bisect_left(REFERENCE_FEATURES[name]["edges"], value) for value in values]


def check_acceptance(reference_path):
    """The declared criterion: 25 baseline runs `ok`; plus 25 shifted runs, `breach`."""
    document = json.loads(Path(reference_path).read_text())
    # A worker serving the reference's own model, whose classifier hash the demo checks.
    served = model_status(identity=model_identity(document["classifier_sha256"]))

    def serving_worker():
        return FakeWorker(status=(200, json.dumps(served)))

    code, baseline = run_demo(
        reference_path, phase="baseline", runs=ACCEPTANCE_RUNS, worker=serving_worker()
    )
    assert code == 0
    code, shifted = run_demo(
        reference_path, phase="shifted", runs=ACCEPTANCE_RUNS, worker=serving_worker()
    )
    assert code == 0
    baseline_rows, shifted_rows = posted_rows(baseline), posted_rows(shifted)
    alone = monitor_verdict(document, baseline_rows)
    window = monitor_verdict(document, baseline_rows + shifted_rows)
    return alone, window


# Acceptance


def test_acceptance_on_the_fixture_reference(reference):
    alone, window = check_acceptance(reference)
    assert alone.status == "ok", {n: round(f.psi, 3) for n, f in alone.features.items()}
    assert window.status == "breach", {n: round(f.psi, 3) for n, f in window.features.items()}


@pytest.mark.skipif(
    not os.environ.get("AGENTWATCH_DEMO_REFERENCE"),
    reason="set AGENTWATCH_DEMO_REFERENCE to the candidate's downloaded reference-stats.json",
)
def test_acceptance_on_the_real_candidate_reference():
    alone, window = check_acceptance(os.environ["AGENTWATCH_DEMO_REFERENCE"])
    assert alone.status == "ok", {n: round(f.psi, 3) for n, f in alone.features.items()}
    assert window.status == "breach", {n: round(f.psi, 3) for n, f in window.features.items()}


# Host allowlist


@pytest.mark.parametrize(
    "url",
    [
        f"https://{PRODUCTION_HOST}",
        f"https://{PRODUCTION_HOST.upper()}/",
    ],
)
def test_the_production_service_is_refused_before_any_request(reference, capsys, url):
    code, worker = run_demo(reference, url=url)
    assert code == demo_drift.EXIT_USAGE
    assert worker.calls == [] and worker.fetches == []
    assert "refusing the production service agentwatch-worker" in capsys.readouterr().err


@pytest.mark.parametrize(
    "url",
    [
        "https://worker.example.com",
        # A lookalike candidate service (another project's, or another host) must not receive the
        # candidate's platform token: only the one pinned host is accepted.
        "https://agentwatch-worker-candidate-evil-uc.a.run.app",
        "https://agentwatch-worker-candidate-abc.attacker.run.app",
        f"https://{CANDIDATE_HOST}.evil.com",
        f"https://evil.com.{CANDIDATE_HOST}",
        f"https://v-0123456789ab---{CANDIDATE_HOST}",
        "https://agentwatch-worker-candidate-wpszzd7ura-uc.a.run.app.example.com",
        "https://agentwatch-worker-candidate-123456789012.us-central1.run.app",
        "https://evil---agentwatch-worker-candidate-abc.example.com",
        "https://other-service-abc-uc.a.run.app",
        "https://10.0.0.1:8090",
        "https://localhost.example.com",
    ],
)
def test_an_unknown_host_is_refused_before_any_request(reference, capsys, url):
    code, worker = run_demo(reference, url=url)
    assert code == demo_drift.EXIT_USAGE
    assert worker.calls == [] and worker.fetches == []
    assert "refusing host" in capsys.readouterr().err


@pytest.mark.parametrize(
    "url",
    [
        f"http://{CANDIDATE_HOST}",
        f"http://{CANDIDATE_HOST}:443",
    ],
)
def test_plain_http_to_the_candidate_is_refused_before_any_request(reference, capsys, url):
    code, worker = run_demo(reference, url=url)
    assert code == demo_drift.EXIT_USAGE
    assert worker.calls == [] and worker.fetches == []
    assert "must use https for any host other than loopback" in capsys.readouterr().err


@pytest.mark.parametrize("url", ["http://localhost:8090", "http://127.0.0.1:8090", "http://[::1]"])
def test_plain_http_to_loopback_is_accepted(reference, url):
    code, worker = run_demo(reference, url=url, runs=1)
    assert code == 0
    assert len(worker.registrations()) == 1


def test_the_pinned_candidate_host_is_the_registered_service():
    assert demo_drift.CANDIDATE_HOST == CANDIDATE_HOST


def test_a_candidate_name_without_the_pinned_hash_is_refused():
    with pytest.raises(demo_drift.DemoError, match="refusing"):
        demo_drift.check_worker_url("https://agentwatch-worker-candidate.a.run.app")


def test_a_port_on_the_pinned_candidate_host_is_refused():
    with pytest.raises(demo_drift.DemoError, match="refusing"):
        demo_drift.check_worker_url(f"https://{CANDIDATE_HOST}:8443")


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("ftp://127.0.0.1", "http or https"),
        (f"https://user:pass@{CANDIDATE_HOST}", "user information"),
        ("https://user@127.0.0.1", "user information"),
        (f"https://{CANDIDATE_HOST}/v1", "base URL"),
        (f"https://evil.com/{CANDIDATE_HOST}", "base URL"),
        (f"https://{CANDIDATE_HOST}?x=1", "base URL"),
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
        (CANDIDATE_URL + "/", CANDIDATE_URL),
        (f"https://{CANDIDATE_HOST.upper()}/", CANDIDATE_URL),
        ("http://localhost:8090", "http://localhost:8090"),
        ("http://127.0.0.1:8090/", "http://127.0.0.1:8090"),
        ("http://127.1.2.3", "http://127.1.2.3"),
        ("http://[::1]:8090", "http://[::1]:8090"),
    ],
)
def test_candidate_and_loopback_urls_are_accepted(url, base):
    assert demo_drift.check_worker_url(url) == base


def test_the_pinned_candidate_receives_the_runs(reference):
    code, worker = run_demo(reference, url=CANDIDATE_URL, runs=1)
    assert code == 0
    assert all(call["url"].startswith(CANDIDATE_URL + "/v1/live/runs") for call in worker.calls)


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
    completions = [call for call in worker.paths("/state") if call["body"]["state"] == "completed"]
    assert len(completions) == 4
    runs = worker.records_by_run()
    assert len(runs) == 4
    for records in runs:
        events = [r for r in records if r["record_type"] == "step_event"]
        assert len(events) == demo_drift.STEPS_PER_RUN * demo_drift.EVENTS_PER_STEP
        assert {record["task_id"] for record in records} == {"agentwatch-demo-synthetic"}
    for call in worker.paths("/records"):
        assert len(call["body"]["records"]) <= demo_drift.MAX_BATCH_RECORDS
    assert all(call["timeout"] == demo_drift.REQUEST_TIMEOUT_SECONDS for call in worker.calls)


def test_records_split_into_batches_of_whole_steps(reference, monkeypatch):
    monkeypatch.setattr(demo_drift, "MAX_BATCH_RECORDS", 40)
    code, worker = run_demo(reference, runs=2)
    assert code == 0
    batches = [call["body"]["records"] for call in worker.paths("/records")]
    assert len(batches) > 2
    for records in batches:
        assert len(records) <= 40
        # Each batch ends with a completion, and every step it completes started in it: a step
        # never reaches the worker complete before its readings do.
        assert records[-1]["record_type"] == "step_event"
        assert records[-1]["state"] == "completed"
        events = [r for r in records if r["record_type"] == "step_event"]
        assert Counter(r["step_id"] for r in events) == dict.fromkeys(
            {r["step_id"] for r in events}, demo_drift.EVENTS_PER_STEP
        )
    # Within a step, its readings come before its events.
    for records in batches:
        first_event = next(i for i, r in enumerate(records) if r["record_type"] == "step_event")
        step = records[first_event]["step_id"]
        last_event = max(i for i, r in enumerate(records) if r.get("step_id") == step)
        assert all(r["record_type"] == "step_event" for r in records[first_event : last_event + 1])
    rows = posted_rows(worker)
    assert len(rows) == 2


def test_a_step_larger_than_a_batch_is_refused(monkeypatch):
    monkeypatch.setattr(demo_drift, "MAX_BATCH_RECORDS", 2)
    with pytest.raises(demo_drift.DemoError, match="more than a batch holds"):
        demo_drift.batches([[object(), object(), object()]])


def test_a_step_larger_than_a_batch_is_refused_before_the_first_request(
    reference, monkeypatch, capsys
):
    # A step's records are never split, so a plan holding one that exceeds a batch can only fail
    # in post_run, after earlier runs were posted, unless the preflight batches it too.
    monkeypatch.setattr(demo_drift, "MAX_BATCH_RECORDS", 2)
    code, worker = run_demo(reference, runs=3)
    assert code == demo_drift.EXIT_USAGE
    assert worker.calls == [] and worker.fetches == []
    assert "more than a batch holds" in capsys.readouterr().err


def test_the_digest_is_the_sha256_of_the_documented_constant():
    expected = hashlib.sha256(demo_drift.SYNTHETIC_CONFIGURATION.encode()).hexdigest()
    assert demo_drift.SYNTHETIC_CONFIGURATION_DIGEST == expected


def test_baseline_draws_follow_the_training_bins_and_missing_shares(reference):
    runs = 10
    code, worker = run_demo(reference, runs=runs)
    assert code == 0
    steps = runs * demo_drift.STEPS_PER_RUN
    values = posted_values(worker)
    for name in ("queue_seconds", "execution_seconds", "cpu_seconds", "cpu_pressure_max_avg10"):
        entry = REFERENCE_FEATURES[name]
        measured = [value for value in values[name] if value is not None]
        assert abs(values[name].count(None) / steps - entry["missing_share"]) <= 1 / steps, name
        counts = Counter(bins_of(name, measured))
        for index, share in enumerate(entry["shares"]):
            assert abs(counts[index] / steps - share) <= 1 / steps, (name, index)
        # Inside the training range: the outer bins reach one bin width past the edges.
        edges = entry["edges"]
        assert min(measured) >= max(edges[0] - (edges[1] - edges[0]), 0.0), name
        assert max(measured) <= edges[-1] + (edges[-1] - edges[-2]), name
    # The sample-derived booleans follow the readings inside each window.
    available = Counter(str(value) for value in values["cpu_pressure_available"])
    assert available["True"] == steps - values["cpu_pressure_max_avg10"].count(None)
    assert Counter(values["telemetry_sample_count"]) == {0: 177, 1: 22, 2: 1}
    for name in ("workload_iterations", "tests_per_step", "worker_capacity"):
        assert set(values[name]) == {None}


@pytest.mark.parametrize(
    "name",
    [
        "duration_seconds",
        "queue_fraction",
        "cpu_window_seconds",
        "cpu_psi_stall_fraction",
        "cgroup_psi_stall_fraction",
        "cgroup_cpu_usage_rate",
    ],
)
def test_derived_and_counter_inputs_follow_their_bins(reference, name):
    runs = 10
    code, worker = run_demo(reference, runs=runs)
    assert code == 0
    values = posted_values(worker)[name]
    entry = REFERENCE_FEATURES[name]
    counts = Counter(bins_of(name, [value for value in values if value is not None]))
    live = [counts[index] for index in range(len(entry["shares"]))] + [values.count(None)]
    expected = demo_drift.allocate([*entry["shares"], entry["missing_share"]], len(values))
    misses = [abs(got - want) for got, want in zip(live, expected, strict=True)]
    assert max(misses) <= demo_drift.ALLOCATION_TOLERANCE, (name, live, expected)


def test_a_reference_the_baseline_cannot_follow_is_refused_before_any_request(tmp_path, capsys):
    # Durations ten times queue + execution cannot be paired from those marginals.
    features = dict(REFERENCE_FEATURES)
    duration = REFERENCE_FEATURES["duration_seconds"]
    features["duration_seconds"] = duration | {"edges": [edge * 10 for edge in duration["edges"]]}
    path = tmp_path / "reference-stats.json"
    path.write_text(json.dumps(reference_document(features=features)))
    code, worker = run_demo(path, runs=ACCEPTANCE_RUNS)
    assert code == demo_drift.EXIT_USAGE
    assert worker.calls == [] and worker.fetches == []
    err = capsys.readouterr().err
    assert "the baseline cannot follow this reference within 2 readings per bin" in err
    assert re.search(r"duration_seconds \(off by \d+\)", err)
    assert re.search(r"\d+ brackets were lengthened .* \d+ attached steps fell back", err)
    # The shifted phase is drawn from the same baseline and refused the same way.
    code, worker = run_demo(path, phase="shifted", runs=ACCEPTANCE_RUNS)
    assert code == demo_drift.EXIT_USAGE and worker.calls == []


def test_brackets_lengthened_past_the_tolerance_are_counted_and_refused(tmp_path, capsys):
    # Counter windows far shorter than the executions: each bracket must be lengthened to cover
    # its step, which moves cpu_window_seconds out of its bins.
    features = dict(REFERENCE_FEATURES)
    features["cpu_window_seconds"] = quintiles([0.001, 0.002, 0.003, 0.004], missing_share=0.14)
    path = tmp_path / "reference-stats.json"
    path.write_text(json.dumps(reference_document(features=features)))
    plan = demo_drift.build_plan(demo_drift.load_reference(path), "baseline", ACCEPTANCE_RUNS)
    assert plan.window_overrides > demo_drift.ALLOCATION_TOLERANCE
    code, worker = run_demo(path, runs=ACCEPTANCE_RUNS)
    assert code == demo_drift.EXIT_USAGE and worker.calls == []
    err = capsys.readouterr().err
    assert "cpu_window_seconds (off by" in err
    assert f"{plan.window_overrides} brackets were lengthened to cover their step" in err


def test_a_withheld_counter_reading_leaves_all_four_counter_inputs_missing(reference):
    code, worker = run_demo(reference, runs=5)
    assert code == 0
    values = posted_values(worker)
    missing = {i for i, value in enumerate(values["cpu_window_seconds"]) if value is None}
    assert missing
    for name in ("cpu_psi_stall_fraction", "cgroup_psi_stall_fraction", "cgroup_cpu_usage_rate"):
        assert {i for i, value in enumerate(values[name]) if value is None} == missing
    withheld = [
        r
        for records in worker.records_by_run()
        for r in records
        if r["record_type"] == "resource_sample" and r["availability"] != "measured"
    ]
    assert len(withheld) == 3 * len(missing)
    assert {r["availability"] for r in withheld} == {"unavailable"}
    assert all(r["value"] is None and r["reason"] for r in withheld)


def test_shifted_puts_every_timing_in_the_top_bin_and_keeps_the_samples(reference):
    code, baseline = run_demo(reference, phase="baseline", runs=3)
    assert code == 0
    code, shifted = run_demo(reference, phase="shifted", runs=3)
    assert code == 0
    before, after = posted_values(baseline), posted_values(shifted)
    for name in (*TIMINGS, "cpu_seconds"):
        measured = [value for value in after[name] if value is not None]
        edges = REFERENCE_FEATURES[name]["edges"]
        assert set(bins_of(name, measured)) == {len(edges)}, name
        # Beyond every baseline value, which stays within one bin width of the top edge.
        assert min(measured) > edges[-1] + (edges[-1] - edges[-2]), name
    # The same samples: counts, pressures, availability and counter rates are unchanged.
    for name in (
        "telemetry_sample_count",
        "cpu_pressure_max_avg10",
        "cpu_pressure_available",
        "cgroup_available",
        "cgroup_throttled_usec_delta",
    ):
        assert after[name] == before[name], name
    assert [v is None for v in after["cpu_seconds"]] == [v is None for v in before["cpu_seconds"]]
    for name in ("cpu_psi_stall_fraction", "cgroup_psi_stall_fraction", "cgroup_cpu_usage_rate"):
        assert after[name] == pytest.approx(before[name], rel=1e-6), name


def test_cpu_missing_readings_are_posted_with_both_fields_null(reference):
    code, worker = run_demo(reference, runs=5)
    assert code == 0
    completed = [
        r
        for records in worker.records_by_run()
        for r in records
        if r["record_type"] == "step_event" and r["state"] == "completed"
    ]
    assert all((r["cpu_seconds"] is None) == (r["cpu_scope"] is None) for r in completed)
    per_run = [
        sum(r["cpu_seconds"] is None for r in records if r.get("state") == "completed")
        for records in worker.records_by_run()
    ]
    assert sum(1 for count in per_run if count) > 1  # spread over runs, not bunched


def test_the_plan_prints_the_offline_score(reference, capsys):
    code, _ = run_demo(reference, runs=ACCEPTANCE_RUNS)
    assert code == 0
    out = capsys.readouterr().out
    assert "Offline score of these 25 runs alone (drift-v1.toml): ok" in out
    assert "queue_fraction: PSI" in out


# Reference validation


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (reference_document(version="reference-stats-v2"), "unknown reference version"),
        (reference_document("step-features-v4"), "unsupported feature_version 'step-features-v4'"),
        (
            reference_document(features={"not_an_input": REFERENCE_FEATURES["cpu_seconds"]}),
            "not inputs of step-features-v2",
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
                features={
                    **REFERENCE_FEATURES,
                    "cpu_window_seconds": numeric([0.25], [0.5, 0.5]),
                }
            ),
            "exactly one edge cannot be drawn from: cpu_window_seconds",
        ),
        (
            reference_document(
                features={**REFERENCE_FEATURES, "cpu_seconds": category([0.5, 0.5])}
            ),
            "lacks numeric entries for cpu_seconds",
        ),
        (
            reference_document(
                features={
                    name: entry
                    for name, entry in REFERENCE_FEATURES.items()
                    if name != "cpu_window_seconds"
                }
            ),
            "lacks numeric entries for cpu_window_seconds",
        ),
        (
            reference_document(
                features={**REFERENCE_FEATURES, "cgroup_available": {"kind": "category"}}
            ),
            "a category entry needs",
        ),
        (
            reference_document("step-features-v5"),
            "unsupported feature_version 'step-features-v5': this demo generates the step-features-v2",
        ),
        (reference_document("step-features-v3"), "unsupported feature_version 'step-features-v3'"),
    ],
)
def test_an_unusable_reference_is_refused_before_any_request(reference, capsys, document, message):
    reference.write_text(json.dumps(document))
    code, worker = run_demo(reference)
    assert code == demo_drift.EXIT_USAGE
    assert worker.calls == [] and worker.fetches == []
    assert re.search(message, capsys.readouterr().err)


def test_a_missing_reference_file_is_refused(tmp_path, capsys):
    code, worker = run_demo(tmp_path / "absent.json")
    assert code == demo_drift.EXIT_USAGE and worker.calls == [] and worker.fetches == []
    assert "cannot read the reference" in capsys.readouterr().err


# Token handling


def test_a_missing_or_empty_token_variable_fails_clearly(reference, monkeypatch, capsys):
    monkeypatch.delenv(TOKEN_ENV)
    code, worker = run_demo(reference)
    assert code == demo_drift.EXIT_USAGE and worker.calls == [] and worker.fetches == []
    assert f"environment variable {TOKEN_ENV} is unset or empty" in capsys.readouterr().err
    monkeypatch.setenv(TOKEN_ENV, "")
    code, worker = run_demo(reference)
    assert code == demo_drift.EXIT_USAGE and worker.calls == [] and worker.fetches == []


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
    assert demo_drift.main(argv, post=worker, fetch=worker.fetch) == demo_drift.EXIT_USAGE
    captured = capsys.readouterr()
    assert worker.calls == [] and worker.fetches == []
    assert TOKEN not in captured.out + captured.err
    assert "NAME of an environment variable" in captured.err


def test_a_token_with_whitespace_is_refused_without_echoing_it(reference, monkeypatch, capsys):
    monkeypatch.setenv(TOKEN_ENV, TOKEN + "\n")
    code, worker = run_demo(reference)
    captured = capsys.readouterr()
    assert code == demo_drift.EXIT_USAGE and worker.calls == [] and worker.fetches == []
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
    assert TOKEN not in repr(demo_drift.LiveWorker(CANDIDATE_URL, TOKEN, worker, worker.fetch))
    (fetch,) = worker.fetches
    assert fetch["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in fetch["url"]


# Run count bounds


@pytest.mark.parametrize("runs", ["0", "-1", str(demo_drift.MAX_RUNS + 1), "two", "1.5"])
def test_runs_out_of_bounds_are_refused(reference, runs, capsys):
    code, worker = run_demo(reference, runs=runs)
    assert code == demo_drift.EXIT_USAGE and worker.calls == [] and worker.fetches == []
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
    assert code == demo_drift.EXIT_USAGE and worker.calls == [] and worker.fetches == []
    captured = capsys.readouterr()
    assert TOKEN not in captured.out + captured.err
    assert "--phase must be one of baseline, shifted" in captured.err


def test_a_missing_required_option_is_named(capsys):
    with pytest.raises(SystemExit):
        worker = FakeWorker()
        demo_drift.main(["--worker-url", CANDIDATE_URL], post=worker, fetch=worker.fetch)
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


# The served feature version


def test_the_model_status_is_read_once_before_any_post(reference):
    code, worker = run_demo(reference, runs=1)
    assert code == 0
    (fetch,) = worker.fetches
    assert fetch["url"] == CANDIDATE_URL + "/v1/live/attribution/model"
    assert fetch["timeout"] == demo_drift.REQUEST_TIMEOUT_SECONDS


@pytest.mark.parametrize(
    "status",
    [
        model_status(feature_version=None),  # a worker from before step-features-v3
        {key: value for key, value in model_status().items() if key != "feature_version"},
        model_status(state="ready_promoted", not_promoted=False),
    ],
)
def test_a_worker_computing_v2_rows_receives_the_runs(reference, status):
    code, worker = run_demo(reference, runs=1, worker=FakeWorker(status=(200, json.dumps(status))))
    assert code == 0
    assert len(worker.registrations()) == 1


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (
            model_status(state="not_configured", identity=None, not_promoted=None),
            "serves no model (state not_configured)",
        ),
        (
            model_status(state="load_failed", reason="unreadable", identity=None),
            "serves no model (state load_failed)",
        ),
        (
            model_status(state="not_promoted_refused", not_promoted=True),
            "serves no model (state not_promoted_refused)",
        ),
        (
            model_status(identity=model_identity("f" * 64)),
            "serves a different model: its classifier_sha256 is ffffffffffff",
        ),
        (
            model_status(identity=None),
            "reports no model identity",
        ),
    ],
)
def test_a_worker_not_serving_the_reference_model_is_refused_before_any_post(
    reference, capsys, status, message
):
    code, worker = run_demo(reference, runs=1, worker=FakeWorker(status=(200, json.dumps(status))))
    assert code == demo_drift.EXIT_FAILED
    assert worker.calls == []
    captured = capsys.readouterr()
    assert message in captured.err
    assert "nothing was posted" in captured.err
    assert TOKEN not in captured.out + captured.err


@pytest.mark.parametrize("version", ["step-features-v3", "step-features-v5"])
def test_a_worker_computing_other_rows_is_refused_before_any_post(reference, capsys, version):
    status = (200, json.dumps(model_status(feature_version=version)))
    code, worker = run_demo(reference, runs=1, worker=FakeWorker(status=status))
    assert code == demo_drift.EXIT_FAILED
    assert worker.calls == []
    err = capsys.readouterr().err
    assert f"the worker computes {version} rows" in err
    assert "not the reference's step-features-v2; nothing was posted" in err


@pytest.mark.parametrize(
    ("status", "message"),
    [
        ((401, "{}"), "GET /v1/live/attribution/model returned HTTP 401: the worker rejected"),
        ((403, "{}"), "returned HTTP 403"),
        ((302, ""), "redirects are refused"),
        ((200, json.dumps({"state": "ready"})), "an unexpected response body"),
        ((200, "not json"), "an unexpected response body"),
        (OSError(f"reset while sending Bearer {TOKEN}"), "failed: OSError"),
    ],
)
def test_an_unreadable_model_status_is_refused_before_any_post(reference, capsys, status, message):
    code, worker = run_demo(reference, runs=1, worker=FakeWorker(status=status))
    assert code == demo_drift.EXIT_FAILED
    assert worker.calls == []
    captured = capsys.readouterr()
    assert message in captured.err
    assert TOKEN not in captured.out + captured.err


# default_post and default_fetch against a local server (127.0.0.1 only)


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

    def do_GET(self):
        LocalHandler.hits.append(self.path)
        self.send_response(302)
        self.send_header("Location", "/elsewhere")
        self.send_header("Content-Length", "0")
        self.end_headers()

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


def test_default_fetch_refuses_a_redirect(local_server):
    status, _ = demo_drift.default_fetch(
        local_server + "/v1/live/attribution/model", {"Authorization": f"Bearer {TOKEN}"}, 5
    )
    assert status == 302
    assert LocalHandler.hits == ["/v1/live/attribution/model"]


@pytest.fixture
def listening_proxy(monkeypatch):
    """A local server standing in for a proxy named by the environment; it records its hits."""
    hits = []

    class ProxyHandler(http.server.BaseHTTPRequestHandler):
        def handle_any(self):
            hits.append((self.command, self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST = handle_any

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ProxyHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    proxy = f"http://127.0.0.1:{server.server_address[1]}"
    for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, proxy)
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    try:
        yield hits
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_default_post_never_uses_a_proxy_from_the_environment(local_server, listening_proxy):
    status, _ = demo_drift.default_post(
        local_server + "/redirect", b"{}", {"Authorization": f"Bearer {TOKEN}"}, 5
    )
    assert status == 302  # the local server answered, not the proxy
    assert LocalHandler.hits == ["/redirect"]
    assert listening_proxy == []  # the bearer never reached the proxy


def test_default_fetch_never_uses_a_proxy_from_the_environment(local_server, listening_proxy):
    status, _ = demo_drift.default_fetch(
        local_server + "/v1/live/attribution/model", {"Authorization": f"Bearer {TOKEN}"}, 5
    )
    assert status == 302
    assert LocalHandler.hits == ["/v1/live/attribution/model"]
    assert listening_proxy == []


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
    assert "did not apply every record" in capsys.readouterr().err


def test_the_plan_is_deterministic(reference):
    loaded = demo_drift.load_reference(reference)
    for phase in ("baseline", "shifted"):
        first = demo_drift.build_plan(loaded, phase, 2)
        assert first == demo_drift.build_plan(loaded, phase, 2)
