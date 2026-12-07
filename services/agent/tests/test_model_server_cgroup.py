"""The model server cgroup reader, its client and the runner's model-call readings (ADR 0022).

Every cgroup here is a fake directory under tmp_path and every `docker inspect` reply a
synthetic copy of Docker's shape; the one HTTP server is the reader itself, started in-process
on a loopback port. Nothing reads a real container or talks to a model.
"""

import json
import os
import socketserver
import subprocess
import threading
from http.server import ThreadingHTTPServer
from uuid import UUID

import pytest
from agent_test_doubles import SOLVE_MEAN, ScriptedModel, chat_response
from agentwatch_agent import cli
from agentwatch_agent.cgroup_reader_server import (
    MAX_PRESSURE_BYTES,
    ReadError,
    handler_class,
    read_container_pressure,
)
from agentwatch_agent.clock import MonotonicClock
from agentwatch_agent.config import RunLimits
from agentwatch_agent.coverage import coverage_report
from agentwatch_agent.delivery import RetryPolicy
from agentwatch_agent.model_server_cgroup import (
    FULL_METRIC,
    MODEL_CALL_METRIC_NAMES,
    READ_SECONDS_METRIC,
    READ_TIMEOUT_SECONDS,
    SOME_METRIC,
    ModelServerCgroupSettings,
    ModelServerCpuProbe,
    PressureReading,
    ReadingUnavailable,
    fetch_pressure,
    parse_reply,
    resolve_container,
    stall_fraction,
)
from agentwatch_agent.runner import AgentRunner
from agentwatch_sdk.live import ResourceRegistration

CONTAINER_ID = "0123456789abcdef" * 4
PRESSURE = (
    "some avg10=1.50 avg60=0.80 avg300=0.20 total=123456\n"
    "full avg10=0.50 avg60=0.10 avg300=0.00 total=45678\n"
)
SETTINGS = ModelServerCgroupSettings("http://127.0.0.1:18090", "agentwatch-ollama-1")
ENDPOINT = "http://127.0.0.1:11435"
RESOURCE = ResourceRegistration(
    resource_id="model-server-fixture", service_id="ollama", resource_class="inference"
)
NO_SLEEP = RetryPolicy(attempts=2, initial_backoff_seconds=0, max_backoff_seconds=0)


def cgroup(root, pressure=PRESSURE, layout="docker/{container_id}"):
    directory = root / layout.format(container_id=CONTAINER_ID)
    directory.mkdir(parents=True)
    if pressure is not None:
        (directory / "cpu.pressure").write_bytes(
            pressure if isinstance(pressure, bytes) else pressure.encode()
        )
    return directory


# The reader (cgroup_reader_server) ---------------------------------------------------------


@pytest.mark.parametrize(
    "layout", ["docker/{container_id}", "system.slice/docker-{container_id}.scope"]
)
def test_the_reader_returns_the_file_and_cgroup_id_of_either_docker_layout(tmp_path, layout):
    directory = cgroup(tmp_path, layout=layout)
    reply = read_container_pressure(str(tmp_path), CONTAINER_ID)
    assert reply == {
        "container_id": CONTAINER_ID,
        "cgroup_path": layout.format(container_id=CONTAINER_ID),
        "cgroup_id": os.stat(directory).st_ino,
        "cpu_pressure": PRESSURE,
    }


@pytest.mark.parametrize(
    ("container_id", "status", "error"),
    [
        ("../../etc", 400, "invalid_request"),
        (CONTAINER_ID.upper(), 400, "invalid_request"),
        (CONTAINER_ID[:-1], 400, "invalid_request"),
        ("f" * 64, 404, "not_found"),
    ],
)
def test_the_reader_refuses_other_ids_and_reports_missing_cgroups(
    tmp_path, container_id, status, error
):
    cgroup(tmp_path)
    with pytest.raises(ReadError) as raised:
        read_container_pressure(str(tmp_path), container_id)
    assert (raised.value.status, raised.value.error) == (status, error)


@pytest.mark.parametrize(
    ("pressure", "status", "error"),
    [
        (None, 404, "psi_unsupported"),
        (b"x" * (MAX_PRESSURE_BYTES + 1), 503, "read_failed"),
        (b"some total=1\n" + bytes([0xFF]), 503, "read_failed"),
    ],
)
def test_the_reader_reports_a_missing_oversized_or_binary_file(tmp_path, pressure, status, error):
    cgroup(tmp_path, pressure)
    with pytest.raises(ReadError) as raised:
        read_container_pressure(str(tmp_path), CONTAINER_ID)
    assert (raised.value.status, raised.value.error) == (status, error)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads files regardless of their mode")
def test_the_reader_reports_a_permission_error(tmp_path):
    directory = cgroup(tmp_path)
    (directory / "cpu.pressure").chmod(0)
    try:
        with pytest.raises(ReadError) as raised:
            read_container_pressure(str(tmp_path), CONTAINER_ID)
    finally:
        (directory / "cpu.pressure").chmod(0o644)
    assert (raised.value.status, raised.value.error) == (503, "read_failed")
    assert "PermissionError" in raised.value.detail


@pytest.fixture
def reader(tmp_path):
    """The reader serving tmp_path as its cgroup root on an ephemeral loopback port."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_class(str(tmp_path)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(5)


def test_the_client_reads_the_reader_over_http(tmp_path, reader):
    directory = cgroup(tmp_path)
    reading = fetch_pressure(reader, CONTAINER_ID, READ_TIMEOUT_SECONDS)
    assert reading == PressureReading(os.stat(directory).st_ino, 123456.0, 45678.0)


@pytest.mark.parametrize(
    ("pressure", "availability", "reason"),
    [
        (None, "unsupported", "PSI is not enabled"),
        (PRESSURE, "unavailable", "no cgroup exists"),  # the container is gone
    ],
)
def test_reader_errors_keep_their_availability(tmp_path, reader, pressure, availability, reason):
    if pressure is None:
        cgroup(tmp_path, None)
    with pytest.raises(ReadingUnavailable) as raised:
        fetch_pressure(reader, CONTAINER_ID, READ_TIMEOUT_SECONDS)
    assert raised.value.availability == availability
    assert "HTTP 404" in raised.value.reason and reason in raised.value.reason


class RawReply(socketserver.BaseRequestHandler):
    """Answers any request with the server's fixed bytes, then closes the connection."""

    def handle(self):
        self.request.recv(4096)
        self.request.sendall(self.server.reply)


@pytest.mark.parametrize("status", [404, 200])
def test_a_truncated_chunked_reply_is_unavailable_not_a_runner_error(status):
    # The chunk announces 0x40 bytes but the connection closes after 14: IncompleteRead.
    reply = (
        f"HTTP/1.1 {status} X\r\nContent-Type: application/json\r\n"
        'Transfer-Encoding: chunked\r\n\r\n40\r\n{"error": "not'
    ).encode()
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), RawReply) as server:
        server.daemon_threads = True
        server.reply = reply
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}"
            with pytest.raises(ReadingUnavailable) as raised:
                fetch_pressure(url, CONTAINER_ID, READ_TIMEOUT_SECONDS)
        finally:
            server.shutdown()
            thread.join(5)
    assert raised.value.availability == "unavailable"
    if status == 404:
        assert raised.value.reason == "cgroup reader answered HTTP 404"


def test_an_unreachable_reader_is_unavailable_not_zero():
    with ThreadingHTTPServer(("127.0.0.1", 0), handler_class("/nonexistent")) as closed:
        port = closed.server_address[1]  # bound, then closed: nothing listens here
    with pytest.raises(ReadingUnavailable) as raised:
        fetch_pressure(f"http://127.0.0.1:{port}", CONTAINER_ID, READ_TIMEOUT_SECONDS)
    assert raised.value.availability == "unavailable"
    assert "did not answer" in raised.value.reason


# Parsing a reply ---------------------------------------------------------------------------


def reply(text=PRESSURE, **changes):
    body = {"container_id": CONTAINER_ID, "cgroup_id": 42, "cpu_pressure": text} | changes
    return json.dumps(body).encode()


def test_a_file_without_a_full_line_leaves_full_none():
    reading = parse_reply(reply("some avg10=0.00 avg60=0.00 avg300=0.00 total=7\n"), CONTAINER_ID)
    assert reading == PressureReading(42, 7.0, None)


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        reply(container_id="f" * 64),
        reply(cgroup_id="42"),
        reply(cgroup_id=-1),
        reply(cpu_pressure=None),
        reply("full avg10=0.00 total=5\n"),  # no some line
        reply("some avg10=0.00 avg60=0.00\n"),  # no total
        reply("some total=nan\n"),
        reply("some total=-5\n"),
        reply("some total=1.5\n"),
        reply("some total\n"),
        reply("some total=1\n\n"),
        b" " * 9000,
    ],
)
def test_malformed_replies_are_malformed_readings(body):
    with pytest.raises(ReadingUnavailable) as raised:
        parse_reply(body, CONTAINER_ID)
    assert raised.value.availability == "malformed"


def test_settings_refuse_a_reader_url_with_a_path_or_another_scheme():
    for url in ("https://127.0.0.1:18090", "http://127.0.0.1:18090/v1", "127.0.0.1:18090"):
        with pytest.raises(ValueError):
            ModelServerCgroupSettings(url, "agentwatch-ollama-1")
    with pytest.raises(ValueError):
        ModelServerCgroupSettings("http://127.0.0.1:18090", " ")


# Resolving the container -------------------------------------------------------------------


def docker_runner(*, container_id=CONTAINER_ID, running=True, port="11435", stdout=None):
    """A fake `subprocess.run` for `docker inspect` and the commands it received."""
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        document = [
            {
                "Id": container_id,
                "State": {"Running": running, "StartedAt": "2026-12-05T12:00:00.000000000Z"},
                "NetworkSettings": {
                    "Ports": {"11434/tcp": [{"HostIp": "127.0.0.1", "HostPort": port}]}
                },
            }
        ]
        text = stdout if stdout is not None else json.dumps(document)
        return subprocess.CompletedProcess(command, 0, stdout=text, stderr="")

    return run, calls


def test_a_running_container_serving_the_endpoint_is_resolved():
    run, calls = docker_runner()
    identity = resolve_container(SETTINGS, ENDPOINT, run)
    assert identity["status"] == "resolved" and identity["reason"] is None
    assert identity["container_id"] == CONTAINER_ID
    assert identity["started_at"] == "2026-12-05T12:00:00.000000000Z"
    assert identity["serves_endpoint"] is True and identity["endpoint_port"] == 11435
    ((command, kwargs),) = calls
    assert command == ["docker", "inspect", "--type", "container", "--", "agentwatch-ollama-1"]
    assert identity["endpoint_host"] == "127.0.0.1"
    assert kwargs.get("shell", False) is False and kwargs["timeout"] > 0


@pytest.mark.parametrize(
    ("runner", "reason"),
    [
        (docker_runner(running=False)[0], "not running"),
        (docker_runner(port="11434")[0], "does not publish the model endpoint's port"),
        (docker_runner(container_id="abc")[0], "did not return one container's identity"),
        (docker_runner(container_id=CONTAINER_ID.upper())[0], "one container's identity"),
        (docker_runner(container_id=CONTAINER_ID[:-1] + "g")[0], "one container's identity"),
        (docker_runner(stdout="[]")[0], "did not return one container's identity"),
    ],
)
def test_a_container_that_cannot_be_tied_to_the_endpoint_is_unavailable(runner, reason):
    identity = resolve_container(SETTINGS, ENDPOINT, runner)
    assert identity["status"] == "unavailable" and reason in identity["reason"]


@pytest.mark.parametrize(
    "endpoint", ["http://192.168.1.20:11435", "http://gpu-box.example:11435", "http://[::]:11435"]
)
def test_a_remote_endpoint_is_never_tied_to_a_local_container(endpoint):
    # A local container publishing the same port number is not the server the run calls.
    run, calls = docker_runner()
    identity = resolve_container(SETTINGS, endpoint, run)
    assert identity["status"] == "unavailable" and "not loopback" in identity["reason"]
    assert identity["endpoint_host"] and calls == []


@pytest.mark.parametrize("endpoint", ["http://localhost:11435", "http://[::1]:11435"])
def test_every_loopback_endpoint_is_resolved(endpoint):
    identity = resolve_container(SETTINGS, endpoint, docker_runner()[0])
    assert identity["status"] == "resolved"


def test_a_container_name_that_looks_like_an_option_is_refused():
    for name in ("-H", "--host=tcp://x", " ", ""):
        with pytest.raises(ValueError):
            ModelServerCgroupSettings("http://127.0.0.1:18090", name)


def test_missing_docker_is_unavailable_with_every_reason():
    def missing(command, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", command[0])

    identity = resolve_container(SETTINGS, ENDPOINT, missing)
    assert identity["status"] == "unavailable"
    assert "docker:" in identity["reason"] and "docker.exe:" in identity["reason"]


# The probe ---------------------------------------------------------------------------------


class FakeReader:
    """Returns scripted readings (or raises), recording each request."""

    def __init__(self, *readings):
        self.readings = list(readings)
        self.requests = []

    def __call__(self, url, container_id, timeout):
        self.requests.append((url, container_id, timeout))
        reading = self.readings.pop(0) if len(self.readings) > 1 else self.readings[0]
        if isinstance(reading, BaseException):
            raise reading
        return reading


class SteppingClock(MonotonicClock):
    """Ticks 0, 1 ms, 2 ms, ...: synthetic, so midpoints and read durations are exact."""

    def __init__(self):
        super().__init__("clock-fixture")
        self.next_tick = 0

    def tick(self) -> int:
        tick, self.next_tick = self.next_tick, self.next_tick + 1_000_000
        return tick


def probe(fetch, identity=None):
    emitted = []
    resolved = {"status": "resolved", "container_id": CONTAINER_ID, "reason": None}
    instance = ModelServerCpuProbe(
        resource=RESOURCE,
        settings=SETTINGS,
        identity=identity or resolved,
        emit=emitted.append,
        run_id=UUID("00000000-0000-4000-8000-000000000001"),
        task_id="fixture-task",
        clock=SteppingClock(),
        fetch=fetch,
    )
    return instance, emitted


def by_metric(samples):
    return {(s.metric, s.tick_ns): (s.value, s.availability, s.reason) for s in samples}


def test_each_edge_emits_its_totals_and_read_time_at_the_reads_midpoint():
    reader = FakeReader(PressureReading(7, 100.0, 40.0), PressureReading(7, 900.0, 140.0))
    instance, emitted = probe(reader)
    start = instance.start()
    end = instance.end(start)
    assert [s.metric for s in emitted] == list(MODEL_CALL_METRIC_NAMES) * 2
    assert {s.resource_id for s in emitted} == {"model-server-fixture"}
    assert {s.resource_class for s in emitted} == {"inference"}
    # Ticks before and after each read are 0 and 1 ms, then 2 and 3 ms: midpoints 0.5 and 2.5.
    assert (start.tick_ns, end.tick_ns) == (500_000, 2_500_000)
    assert (start.read_seconds, end.read_seconds) == (0.001, 0.001)
    assert [s.tick_ns for s in emitted] == [500_000] * 3 + [2_500_000] * 3
    assert [s.value for s in emitted] == [100.0, 40.0, 0.001, 900.0, 140.0, 0.001]
    assert [s.unit for s in emitted[:3]] == ["microseconds", "microseconds", "seconds"]
    assert reader.requests == [("http://127.0.0.1:18090", CONTAINER_ID, READ_TIMEOUT_SECONDS)] * 2
    summary = instance.summary()
    assert summary["readings"] == 2 and summary["identity"]["container_id"] == CONTAINER_ID
    assert summary["availability_counts"] == {
        SOME_METRIC[0]: {"measured": 2},
        FULL_METRIC[0]: {"measured": 2},
        READ_SECONDS_METRIC[0]: {"measured": 2},
    }
    assert summary["read_latency"] == {
        "reads": 2,
        "timeouts": 0,
        "median_seconds": 0.001,
        "p95_seconds": 0.001,
        "max_seconds": 0.001,
    }
    assert summary["read_cost"]["wall_max_seconds"] >= summary["read_cost"]["wall_median_seconds"]


def test_timed_out_reads_are_counted_with_their_duration():
    reader = FakeReader(
        ReadingUnavailable("unavailable", "cgroup reader did not answer", timed_out=True)
    )
    instance, emitted = probe(reader)
    instance.end(instance.start())
    latency = instance.summary()["read_latency"]
    assert (latency["reads"], latency["timeouts"]) == (2, 2)
    # The read happened and took time, though it measured nothing.
    assert [(s.metric, s.availability) for s in emitted[:3]] == [
        (SOME_METRIC[0], "unavailable"),
        (FULL_METRIC[0], "unavailable"),
        (READ_SECONDS_METRIC[0], "measured"),
    ]


def test_an_unresolved_container_never_calls_the_reader_and_says_why():
    reader = FakeReader(PressureReading(7, 1.0, 1.0))
    unresolved = {"status": "unavailable", "reason": "the container is not running"}
    instance, emitted = probe(reader, unresolved)
    edge = instance.start()
    assert reader.requests == []
    assert edge.availability == "unavailable" and "not running" in edge.reason
    assert edge.read_seconds is None and len(emitted) == 3
    assert {(s.value, s.availability) for s in emitted} == {(None, "unavailable")}
    assert instance.summary()["read_latency"]["reads"] == 0


def test_a_failed_read_is_emitted_with_its_availability_and_reason():
    reader = FakeReader(ReadingUnavailable("malformed", "cpu.pressure has no some line"))
    instance, emitted = probe(reader)
    edge = instance.start()
    assert (edge.availability, edge.reason, edge.cgroup_id) == (
        "malformed",
        "cpu.pressure has no some line",
        None,
    )
    assert [(s.value, s.availability) for s in emitted] == [
        (None, "malformed"),
        (None, "malformed"),
        (0.001, "measured"),
    ]


def test_a_missing_full_line_is_unsupported_while_some_is_measured():
    instance, emitted = probe(FakeReader(PressureReading(7, 5.0, None)))
    instance.start()
    assert [(s.value, s.availability) for s in emitted] == [
        (5.0, "measured"),
        (None, "unsupported"),
        (0.001, "measured"),
    ]


def test_a_cgroup_that_changed_during_the_call_makes_the_end_reading_unavailable():
    # A container restart keeps its ID but gets a new cgroup, whose counters start again.
    reader = FakeReader(PressureReading(7, 9_000.0, 900.0), PressureReading(8, 9_500.0, 950.0))
    instance, emitted = probe(reader)
    end = instance.end(instance.start())
    assert end.availability == "unavailable" and "cgroup changed" in end.reason
    assert end.cgroup_id == 8
    assert [s.availability for s in emitted[3:]] == ["unavailable", "unavailable", "measured"]


def test_a_counter_reset_with_the_same_cgroup_is_left_to_the_feature_rules():
    # The probe reports what it read; a decrease voids the bracket in step-features-v3.
    reader = FakeReader(PressureReading(7, 9_000.0, 900.0), PressureReading(7, 10.0, 1.0))
    instance, emitted = probe(reader)
    instance.end(instance.start())
    assert [s.value for s in emitted] == [9_000.0, 900.0, 0.001, 10.0, 1.0, 0.001]


# The stall fraction rule (coverage-v7; step-features-v3 declares the same bounds) ------------


def test_a_stall_fraction_is_the_gain_over_the_span():
    assert stall_fraction(1_000.0, 251_000.0, 1_000_000_000, (0.001, 0.001)) == (
        0.25,
        250_000.0,
        None,
    )


@pytest.mark.parametrize(
    ("values", "reads", "reason"),
    [
        ((5.0, 4.0), (0.001, 0.001), "decreased"),
        # A 0.5 s call fully stalled, whose end read waited out the 0.2 s timeout.
        ((0.0, 500_000.0), (0.001, 0.2), "more than 10%"),
        ((0.0, 1_300_000.0), (0.001, 0.001), "exceeds 1 + 0.05"),
    ],
)
def test_a_stall_fraction_is_null_with_a_reason(values, reads, reason):
    span_ns = 1_000_000_000 if values[1] > 600_000 else 500_000_000
    fraction, _increase, why = stall_fraction(*values, span_ns, reads)
    assert fraction is None and reason in why


# The runner --------------------------------------------------------------------------------


# Each scripted reply takes this long, so a call's span is long against the fake reader's
# microsecond reads, as a real call's is against real reads (ADR 0022's read-share bound).
MODEL_DELAY_SECONDS = 0.02


class PublishedModel(ScriptedModel):
    """The scripted model at the endpoint the fake container publishes (test double)."""

    endpoint = ENDPOINT

    def chat(self, payload, *, trace_context=None, on_event=None):
        threading.Event().wait(MODEL_DELAY_SECONDS)
        return super().chat(payload, trace_context=trace_context, on_event=on_event)


class CountingReader:
    """Thread-safe fake reader whose totals grow by 1,000 us per request."""

    def __init__(self, cgroup_id=7):
        self.cgroup_id = cgroup_id
        self.requests = 0
        self.lock = threading.Lock()

    def __call__(self, url, container_id, timeout):
        with self.lock:
            self.requests += 1
            total = 1_000.0 * self.requests
        return PressureReading(self.cgroup_id, total, total / 4)


def run_with_reader(
    task, server, tmp_path, script=SOLVE_MEAN, *, reader=None, docker=None, **extra
):
    settings = {
        "task": task,
        "model": PublishedModel(script),
        "transport": server,
        "output_dir": tmp_path / "run",
        "limits": RunLimits(run_timeout_seconds=60),
        "sampling_interval_seconds": 0.05,
        "cancel_poll_seconds": 0.05,
        "flush_interval_seconds": 0.05,
        "retry": NO_SLEEP,
        "proc": tmp_path / "no-procfs",
        "model_server_cgroup": SETTINGS,
        "docker_run": docker or docker_runner()[0],
        "fetch_cgroup_pressure": reader or CountingReader(),
    } | extra
    runner = AgentRunner(**settings)
    return runner, runner.run()


def bracket_samples(run):
    return [
        record
        for record in run.records.values()
        if record["record_type"] == "resource_sample"
        and record["metric"] in MODEL_CALL_METRIC_NAMES
    ]


def evidence_of(outcome):
    return json.loads(outcome.evidence_path.read_text())


def test_every_model_call_is_bracketed_by_readings_on_its_own_resource(mean_task, server, tmp_path):
    reader = CountingReader()
    _runner, outcome = run_with_reader(mean_task, server, tmp_path, reader=reader)
    run = server.only_run()
    assert outcome.state == "completed"
    calls = {step_id: e for step_id, e in run.steps.items() if e.step_type == "model_call"}
    samples = bracket_samples(run)
    # Two readings of three records per call, and nothing else: tool steps get no readings.
    assert len(calls) == 5 and len(samples) == 6 * len(calls) == 3 * reader.requests
    saved = evidence_of(outcome)
    for record in saved["model_calls"]:
        event = calls[record["step_id"]]
        start, end = record["model_server_cpu"]["start"], record["model_server_cpu"]["end"]
        assert event.submitted_tick_ns <= start["tick_ns"] <= event.started_tick_ns
        assert event.finished_tick_ns <= end["tick_ns"]
        assert start["availability"] == end["availability"] == "measured"
        for tick in (start["tick_ns"], end["tick_ns"]):
            at_tick = [s for s in samples if s["tick_ns"] == tick]
            assert sorted(s["metric"] for s in at_tick) == sorted(MODEL_CALL_METRIC_NAMES)
            assert {(s["resource_id"], s["service_id"]) for s in at_tick} == {
                (event.resource_id, event.service_id)
            }
    # No reading falls inside a tool or retrieval step's window: they are not bracketed.
    for event in run.steps.values():
        if event.step_type in ("tool", "retrieval") and event.started_tick_ns is not None:
            window = range(event.started_tick_ns, event.finished_tick_ns)
            assert not any(s["tick_ns"] in window for s in samples)
    summary = saved["model_server_cpu"]
    assert summary["status"] == "configured" and summary["readings"] == 2 * len(calls)
    assert summary["read_latency"]["reads"] == 2 * len(calls)
    assert summary["read_latency"]["timeouts"] == 0
    assert summary["identity"]["status"] == "resolved"
    assert any("Model server cgroup PSI" in text for text in saved["limitations"])


def test_the_configuration_declares_the_model_call_metrics(mean_task, server, tmp_path):
    runner, outcome = run_with_reader(mean_task, server, tmp_path)
    configuration = evidence_of(outcome)["configuration"]
    assert configuration["model_call_metrics"] == list(MODEL_CALL_METRIC_NAMES)
    assert configuration["runner_version"] == "agent-runner-v8"
    plain = AgentRunner(
        task=mean_task, model=PublishedModel(SOLVE_MEAN), transport=server, output_dir=tmp_path
    )
    assert plain.configuration_digest() != runner.configuration_digest()


def test_an_unconfigured_run_takes_no_readings(mean_task, server, tmp_path):
    reader = CountingReader()
    _runner, outcome = run_with_reader(
        mean_task, server, tmp_path, reader=reader, model_server_cgroup=None
    )
    assert bracket_samples(server.only_run()) == [] and reader.requests == 0
    saved = evidence_of(outcome)
    assert saved["model_server_cpu"]["status"] == "not_configured"
    assert saved["configuration"]["model_call_metrics"] == []
    assert all("model_server_cpu" not in call for call in saved["model_calls"])


def test_an_unresolved_container_records_unavailable_readings_for_every_call(
    mean_task, server, tmp_path
):
    reader = CountingReader()
    _runner, outcome = run_with_reader(
        mean_task, server, tmp_path, reader=reader, docker=docker_runner(running=False)[0]
    )
    samples = bracket_samples(server.only_run())
    assert reader.requests == 0 and len(samples) == 30
    assert {(s["value"], s["availability"]) for s in samples} == {(None, "unavailable")}
    assert evidence_of(outcome)["model_server_cpu"]["identity"]["status"] == "unavailable"


def test_a_failed_model_call_still_gets_its_end_reading(mean_task, server, tmp_path):
    script = [OSError("connection reset by the model server")]
    _runner, outcome = run_with_reader(mean_task, server, tmp_path, script)
    assert outcome.state == "failed"
    (call,) = evidence_of(outcome)["model_calls"]
    event = server.only_run().steps[call["step_id"]]
    assert event.state == "failed"
    assert call["model_server_cpu"]["end"]["tick_ns"] >= event.finished_tick_ns
    assert len(bracket_samples(server.only_run())) == 6


def test_the_sample_budget_counts_model_call_readings(mean_task, server, tmp_path):
    # 0.05 s sampling of 5 CPU metrics for 799.9 s is 79,990 records: within the budget alone,
    # but not with 8 model calls x 2 readings x 3 records (48 records) on top.
    limits = RunLimits(run_timeout_seconds=799.9)
    with pytest.raises(ValueError, match="sample budget"):
        run_with_reader(mean_task, server, tmp_path, limits=limits)
    plain = {"task": mean_task, "model": PublishedModel(SOLVE_MEAN), "transport": server}
    AgentRunner(**plain, output_dir=tmp_path, limits=limits, sampling_interval_seconds=0.05)


def test_coverage_reports_the_readings_per_model_call_outside_the_cadence(
    mean_task, server, tmp_path
):
    _runner, outcome = run_with_reader(mean_task, server, tmp_path)
    report = coverage_report(outcome.evidence_path.parent)
    assert report["method"] == "coverage-v7" and report["model_call_readings"] == "configured"
    for entry in report["sampling"]:
        assert not set(entry["metrics"]) & set(MODEL_CALL_METRIC_NAMES)
    calls = [step for step in report["steps"] if step["step_type"] == "model_call"]
    assert len(calls) == 5
    for step in calls:
        cpu = step["model_server_cpu"]
        assert cpu["status"] == "present" and cpu["span_seconds"] > 0
        some = cpu["metrics"][SOME_METRIC[0]]
        assert some["increase_usec"] == 1_000.0  # one request between the call's two reads
        assert some["stall_fraction"] == pytest.approx(1_000.0 / (cpu["span_seconds"] * 1e6))
        assert some["stall_fraction_null_reason"] is None
        assert 0 < cpu["read_seconds"]["start"] < MODEL_DELAY_SECONDS
        assert step["own"]["status"] == "empty"  # no sampler targets an Ollama model server
    assert all(
        "model_server_cpu" not in s for s in report["steps"] if s["step_type"] != "model_call"
    )


def test_coverage_of_an_unconfigured_run_says_so(mean_task, server, tmp_path):
    _runner, outcome = run_with_reader(mean_task, server, tmp_path, model_server_cgroup=None)
    report = coverage_report(outcome.evidence_path.parent)
    assert report["model_call_readings"] == "not_configured"
    calls = [step for step in report["steps"] if step["step_type"] == "model_call"]
    assert {step["model_server_cpu"]["status"] for step in calls} == {"not_configured"}


def test_a_failed_reader_leaves_the_coverage_increase_unknown(mean_task, server, tmp_path):
    reader = FakeReader(ReadingUnavailable("unavailable", "cgroup reader did not answer"))
    script = [chat_response("Nothing to change.")]
    _runner, outcome = run_with_reader(mean_task, server, tmp_path, script, reader=reader)
    (call,) = [
        s
        for s in coverage_report(outcome.evidence_path.parent)["steps"]
        if s["step_type"] == "model_call"
    ]
    some = call["model_server_cpu"]["metrics"][SOME_METRIC[0]]
    assert (some["start_availability"], some["increase_usec"]) == ("unavailable", None)
    assert some["stall_fraction_null_reason"] == "an edge reading was not measured"


# The command line ---------------------------------------------------------------------------


def test_the_reader_is_opt_in_and_the_container_follows_the_backend(monkeypatch):
    monkeypatch.delenv("AGENTWATCH_MODEL_SERVER_CGROUP_READER_URL", raising=False)
    monkeypatch.delenv("AGENTWATCH_MODEL_SERVER_CONTAINER", raising=False)
    assert (
        cli.server_evidence(cli.parser().parse_args(["run", "--task", "x"]))["model_server_cgroup"]
        is None
    )
    reader = ["--model-server-cgroup-reader", "http://127.0.0.1:18090"]
    for backend, container in (("ollama", "agentwatch-ollama-1"), ("vllm", "agentwatch-vllm-1")):
        args = cli.parser().parse_args(["run", "--task", "x", "--model-backend", backend, *reader])
        assert cli.server_evidence(args)["model_server_cgroup"] == ModelServerCgroupSettings(
            "http://127.0.0.1:18090", container
        )
    named = cli.parser().parse_args(
        ["batch", "--task", "x", *reader, "--model-server-container", "my-ollama"]
    )
    assert cli.server_evidence(named)["model_server_cgroup"].container == "my-ollama"


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:18090/v1", "https://127.0.0.1:18090", "ftp://host", "http://h:0"]
)
def test_a_reader_url_with_a_path_or_another_scheme_is_refused(url):
    with pytest.raises(SystemExit):
        cli.parser().parse_args(["run", "--task", "x", "--model-server-cgroup-reader", url])


@pytest.mark.parametrize("name", ["-H", "--host=tcp://elsewhere", " "])
def test_a_container_name_read_as_an_option_is_refused(name):
    with pytest.raises(SystemExit):
        cli.parser().parse_args(["run", "--task", "x", f"--model-server-container={name}"])


def test_sampling_overhead_refuses_an_unresolved_container(monkeypatch, capsys, tmp_path):
    # Protocols v3 and v4 measure the reads; without a container there would be none.
    def unresolved(settings, endpoint):
        return {"status": "unavailable", "reason": "the container is not running"}

    def never(*_args, **_kwargs):
        raise AssertionError("no request may be measured")

    monkeypatch.setattr(cli, "resolve_container", unresolved)
    monkeypatch.setattr(cli, "measure_sampling_overhead", never)
    arguments = ["sampling-overhead", "--output-dir", str(tmp_path)]
    arguments += ["--model-server-cgroup-reader", "http://127.0.0.1:18090"]
    assert cli.main(arguments) == cli.EXIT_USAGE
    assert "not resolved" in capsys.readouterr().err
