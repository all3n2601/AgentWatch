"""Sampling-overhead protocol with a scripted chat function (a test double, never evidence)."""

import json
import threading

import pytest
from agent_test_doubles import FakeGpu
from agentwatch_agent.config import RUNNER_VERSION
from agentwatch_agent.model_server_cgroup import ModelServerCgroupSettings, PressureReading
from agentwatch_agent.sampling_limits import INTERVAL_FIELDS, LIMITS, judge_sampling
from agentwatch_agent.sampling_overhead import (
    PROTOCOL,
    first_request,
    measure_sampling_overhead,
    protocol_for,
    reply_digest,
)
from agentwatch_agent.service_probes import vllm_probe
from agentwatch_agent.tools import tool_definitions

# Illustrative Ollama durations in nanoseconds.
RESPONSE = {
    "message": {"role": "assistant", "content": "", "tool_calls": []},
    "total_duration": 20_000_000,
    "prompt_eval_duration": 5_000_000,
    "eval_duration": 10_000_000,
    "prompt_eval_count": 300,
    "eval_count": 20,
}


def measure(mean_task, tmp_path, chat, **settings):
    options = {
        "repetitions": 3,
        "warmup": 1,
        "sampling_interval_seconds": 0.01,
        "open_gpu": FakeGpu,
        "proc": tmp_path / "no-procfs",
    } | settings
    return measure_sampling_overhead(mean_task, "test-model", chat, tmp_path / "out", **options)


def test_workload_is_the_runners_first_request(mean_task):
    payload = first_request(mean_task, "test-model")
    assert [m["role"] for m in payload["messages"]] == ["system", "user"]
    assert payload["tools"] == list(tool_definitions(mean_task))
    assert (payload["stream"], payload["think"]) == (False, False)


def test_conditions_alternate_and_sampling_is_journaled(mean_task, tmp_path):
    seen = []

    def chat(payload):
        seen.append(payload)
        return RESPONSE

    report = measure(mean_task, tmp_path, chat)
    assert report["status"] == "completed"
    assert report["protocol"] == PROTOCOL
    assert len(seen) == 1 + 2 * 3
    assert [m["condition"] for m in report["measurements"]] == ["unsampled", "sampled"] * 3
    for condition in ("unsampled", "sampled"):
        summary = report["conditions"][condition]
        assert summary["wall_seconds"]["count"] == 3
        assert summary["total_duration_seconds"]["median"] == pytest.approx(0.02)
        assert summary["eval_counts"] == [20]
    sampling = report["sampling"]
    assert sampling["rounds"] >= 3
    assert sampling["availability_counts"]["gpu.nvml.utilization.gpu.v1"] == {
        "measured": sampling["rounds"]
    }
    journal = (tmp_path / "out/sampling-journal.jsonl").read_text().splitlines()
    assert len(journal) == 10 * sampling["rounds"]
    assert {json.loads(line)["kind"] for line in journal} == {"record"}


def test_failed_measurement_keeps_what_was_measured(mean_task, tmp_path):
    calls = []

    def chat(_payload):
        calls.append(1)
        if len(calls) == 4:
            raise OSError("connection reset")
        return RESPONSE

    report = measure(mean_task, tmp_path, chat)
    assert report["status"] == "failed"
    assert report["error"] == "OSError: connection reset"
    # One warm-up, then unsampled and sampled requests before the failing one.
    assert len(report["measurements"]) == 2
    assert report["conditions"]["unsampled"]["wall_seconds"]["count"] == 1
    assert report["median_wall_difference_seconds"] is not None


def test_failure_before_both_conditions_has_no_difference(mean_task, tmp_path):
    def chat(_payload):
        raise OSError("refused")

    report = measure(mean_task, tmp_path, chat)
    assert report["status"] == "failed"
    assert report["conditions"] == {"unsampled": None, "sampled": None}
    assert report["median_wall_difference_fraction"] is None


def tool_reply(call_ids, query="mean() contract"):
    calls = [
        {
            "id": call_id,
            "function": {"index": 0, "name": "search_docs", "arguments": {"query": query}},
        }
        for call_id in call_ids
    ]
    return {"message": {"role": "assistant", "content": "", "tool_calls": calls}}


def test_reply_digest_ignores_ollamas_random_tool_call_ids():
    # Ollama 0.35.1 returned the same call with ids call_jq4oxp6v and call_bvno9r3v.
    assert reply_digest(tool_reply(["call_jq4oxp6v"])) == reply_digest(
        tool_reply(["call_bvno9r3v"])
    )
    assert reply_digest(tool_reply(["call_a"])) != reply_digest(tool_reply(["call_a"], "median"))
    assert reply_digest({"message": {"content": "done"}}) != reply_digest(tool_reply(["call_a"]))


def test_service_probes_run_as_protocol_v2_on_their_own_sampler(mean_task, tmp_path):
    # vLLM's usage reports the generated tokens; its /metrics is unreachable here.
    reply = {
        "message": {"role": "assistant", "content": "x"},
        "vllm": {"usage": {"completion_tokens": 9}},
    }
    report = measure(
        mean_task,
        tmp_path,
        lambda _payload: reply,
        service_probes=lambda server: [vllm_probe(server, "http://127.0.0.1:1", "m@1")],
    )
    assert report["status"] == "completed"
    assert report["protocol"]["version"] == "resource-sampling-overhead-v2"
    assert report["conditions"]["sampled"]["eval_counts"] == [9]
    sources = {entry.get("source") for entry in report["sampling"]["resources"]}
    assert "vLLM" in sources and len(report["sampling"]["resources"]) == 3
    # A refused scrape is recorded as unavailable, never as a reading.
    counts = report["sampling"]["availability_counts"]["inference.vllm.requests_waiting.v1"]
    assert set(counts) == {"unavailable"}
    assert any("combine the host and service" in text for text in report["limitations"])


def test_without_service_probes_the_v1_protocol_is_unchanged(mean_task, tmp_path):
    report = measure(mean_task, tmp_path, lambda _payload: RESPONSE)
    assert report["protocol"] == PROTOCOL
    assert not any("combine the host and service" in text for text in report["limitations"])


def test_each_samplers_intervals_and_the_coverage_verdict_are_saved(mean_task, tmp_path):
    report = measure(mean_task, tmp_path, lambda _payload: RESPONSE)
    sampling = report["sampling_coverage"]
    # One sampler per sampled request, saved so the verdict can be recomputed.
    assert len(sampling["samplers"]) == 3
    assert set(sampling["samplers"][0]) == set(INTERVAL_FIELDS)
    assert sampling["limits"] == judge_sampling(sampling["samplers"], 0.01)
    assert sampling["limits"]["limits_version"] == LIMITS["version"]


def test_service_samplers_are_saved_alongside_host_samplers(mean_task, tmp_path):
    report = measure(
        mean_task,
        tmp_path,
        lambda _payload: RESPONSE,
        service_probes=lambda server: [vllm_probe(server, "http://127.0.0.1:1", "m@1")],
    )
    assert len(report["sampling_coverage"]["samplers"]) == 2 * 3
    assert report["sampling_coverage"]["limits"]["samplers"] == 6


def test_report_records_the_runner_version_and_each_samplers_final_round(mean_task, tmp_path):
    report = measure(mean_task, tmp_path, lambda payload: RESPONSE)
    # The protocol string is unchanged, so only the runner version tells attempts recorded
    # before and after the final round apart.
    assert report["protocol"] == PROTOCOL
    assert report["runner_version"] == RUNNER_VERSION == "agent-runner-v8"
    # One sampler per sampled request, each with its final round.
    assert report["sampling"]["final_rounds"] == 3
    assert len(report["sampling_coverage"]["samplers"]) == 3


# Model server cgroup edge readings (resource-sampling-overhead-v3 and -v4, ADR 0022) ----------

CGROUP = ModelServerCgroupSettings("http://127.0.0.1:18090", "agentwatch-ollama-1")
RESOLVED = {"status": "resolved", "container_id": "0123456789abcdef" * 4, "reason": None}


class GrowingReader:
    """Synthetic reader: totals grow by 1,000 us per read; records when each read happened."""

    def __init__(self, events):
        self.events = events
        self.total = 0.0

    def __call__(self, url, container_id, timeout):
        self.events.append("read")
        self.total += 1_000.0
        return PressureReading(7, self.total, self.total / 2)


def test_edge_readings_bracket_only_sampled_requests_as_protocol_v3(mean_task, tmp_path):
    events = []

    def chat(_payload):
        events.append("request")
        return RESPONSE

    report = measure(
        mean_task,
        tmp_path,
        chat,
        model_server_cgroup=CGROUP,
        model_server_identity=RESOLVED,
        fetch_cgroup_pressure=GrowingReader(events),
    )
    assert report["status"] == "completed"
    assert report["protocol"]["version"] == "resource-sampling-overhead-v3"
    assert report["protocol"]["warmup_requests"] == PROTOCOL["warmup_requests"]
    # Warm-up and unsampled requests take no reading; each sampled one is bracketed by two.
    assert events == ["request"] + ["request", "read", "request", "read"] * 3
    sampled = [m for m in report["measurements"] if m["condition"] == "sampled"]
    unsampled = [m for m in report["measurements"] if m["condition"] == "unsampled"]
    assert all("edge_readings" not in m for m in unsampled)
    for measurement in sampled:
        edges = measurement["edge_readings"]
        assert edges["start"]["tick_ns"] < edges["end"]["tick_ns"]
        assert edges["start"]["availability"] == edges["end"]["availability"] == "measured"
    cpu = report["model_server_cpu"]
    assert cpu["identity"] == RESOLVED and cpu["read_latency"]["reads"] == 2 * 3
    assert report["runner_version"] == "agent-runner-v8"
    journal = [
        json.loads(line)["payload"]
        for line in (tmp_path / "out/sampling-journal.jsonl").read_text().splitlines()
    ]
    edge_records = [r for r in journal if r["metric"].startswith("inference.server_cgroup.")]
    assert len(edge_records) == 3 * 2 * 3  # three records per reading, two per sampled request
    assert any("two model server cgroup reads" in text for text in report["limitations"])


def test_edge_readings_with_service_probes_are_protocol_v4(mean_task, tmp_path):
    report = measure(
        mean_task,
        tmp_path,
        lambda _payload: RESPONSE,
        service_probes=lambda server: [vllm_probe(server, "http://127.0.0.1:1", "m@1")],
        model_server_cgroup=CGROUP,
        model_server_identity=RESOLVED,
        fetch_cgroup_pressure=GrowingReader([]),
    )
    assert report["protocol"]["version"] == "resource-sampling-overhead-v4"
    assert "cgroup cpu.pressure read just before" in report["protocol"]["sampled"]


def test_the_protocol_follows_the_probe_set():
    assert protocol_for(services=False, edge_readings=False) == PROTOCOL
    versions = [
        protocol_for(services=services, edge_readings=edges)["version"]
        for services, edges in ((True, False), (False, True), (True, True))
    ]
    assert versions == [
        "resource-sampling-overhead-v2",
        "resource-sampling-overhead-v3",
        "resource-sampling-overhead-v4",
    ]


def test_without_a_reader_no_edge_reading_is_taken(mean_task, tmp_path):
    report = measure(mean_task, tmp_path, lambda _payload: RESPONSE)
    assert report["model_server_cpu"] is None
    assert all("edge_readings" not in m for m in report["measurements"])


def test_settings_without_an_identity_are_refused(mean_task, tmp_path):
    with pytest.raises(ValueError, match="go together"):
        measure(mean_task, tmp_path, lambda _payload: RESPONSE, model_server_cgroup=CGROUP)


# resource-sampling-overhead-v7 and -v8: agent-runner-v8's model call step timing (ADR 0024) ---


class StreamingChat:
    """A scripted streaming chat (a test double): reports a response, two chunks and one output
    chunk to the callback, records the thread each request ran on, and returns `reply`."""

    def __init__(self, events, reply=RESPONSE):
        self.events = events
        self.reply = reply
        self.threads = []

    def __call__(self, _payload, on_event):
        self.threads.append(threading.current_thread().name)
        self.events.append("request")
        for event in ("response", "chunk", "output", "chunk"):
            on_event(event)
        return self.reply


def measure_v7(mean_task, tmp_path, streaming, timing=None, **settings):
    from agentwatch_agent.model import OllamaChatModel

    return measure(
        mean_task,
        tmp_path,
        lambda _payload: pytest.fail("v7 sends every request through the streaming chat"),
        model_server_cgroup=CGROUP,
        model_server_identity=RESOLVED,
        fetch_cgroup_pressure=GrowingReader(streaming.events),
        step_timings=True,
        stream_chat=streaming,
        request_timing=timing or OllamaChatModel("http://127.0.0.1:1", "m").request_timing,
        **settings,
    )


def journaled_steps(tmp_path):
    entries = [
        json.loads(line)["payload"]
        for line in (tmp_path / "out/sampling-journal.jsonl").read_text().splitlines()
    ]
    return [e for e in entries if e.get("record_type") == "step_event"]


def test_v7_runs_each_sampled_request_as_a_model_call_step_with_its_timing(mean_task, tmp_path):
    streaming = StreamingChat([])
    report = measure_v7(mean_task, tmp_path, streaming)
    assert report["status"] == "completed", report["error"]
    assert report["protocol"]["version"] == "resource-sampling-overhead-v7"
    assert "streamed on a request thread" in report["protocol"]["workload"]
    assert report["runner_version"] == "agent-runner-v8"
    # Every request, warm-up and unsampled included, is streamed on a request thread.
    assert len(streaming.threads) == 1 + 2 * 3
    assert set(streaming.threads) == {"interruptible-request"}
    # Edge readings still bracket only the sampled requests.
    assert streaming.events == ["request"] + ["request", "read", "request", "read"] * 3
    steps = journaled_steps(tmp_path)
    terminal = [e for e in steps if e["state"] == "completed"]
    # Three events per sampled request (queued, running, completed); none for unsampled ones.
    assert len(steps) == 3 * 3 and len(terminal) == 3
    for event in terminal:
        assert event["step_type"] == "model_call"
        timing = event["model_call_timing"]
        assert timing["prompt_tokens"] == 300 and timing["output_tokens"] == 20
        assert timing["server_total_seconds"] == pytest.approx(0.02)
        assert timing["client_wall_seconds"] > 0
        assert event["started_tick_ns"] <= timing["request_tick_ns"] <= event["finished_tick_ns"]
        assert timing["time_to_first_output_seconds"] is not None
    counts = report["step_timings"]
    assert counts["steps"] == counts["terminal_events"] == 3
    assert counts["with_timing"] == {
        "model_call_timing": 3,
        "test_run_timing": 0,
        "retrieval_timing": 0,
    }
    assert counts["reported_values"]["model_call_timing"]["prompt_tokens"] == 3
    assert counts["reported_values"]["model_call_timing"]["request_tick_ns"] == 3
    assert any("stream timer" in text for text in report["limitations"])
    json.dumps(report)


def test_v8_is_v7_with_service_probes_and_carries_vllm_client_timings(mean_task, tmp_path):
    from agentwatch_agent.model import VllmChatModel

    reply = {
        "message": {"role": "assistant", "content": "x"},
        "vllm": {"id": "cmpl-1", "usage": {"completion_tokens": 9}},
    }
    streaming = StreamingChat([], reply)
    report = measure_v7(
        mean_task,
        tmp_path,
        streaming,
        VllmChatModel("http://127.0.0.1:1", "m@1").request_timing,
        service_probes=lambda server: [vllm_probe(server, "http://127.0.0.1:1", "m@1")],
    )
    assert report["status"] == "completed", report["error"]
    assert report["protocol"]["version"] == "resource-sampling-overhead-v8"
    reported = report["step_timings"]["reported_values"]["model_call_timing"]
    # vLLM reports no server values while the step is open; the client values are measured.
    assert reported["prompt_tokens"] == reported["server_total_seconds"] == 0
    assert reported["client_wall_seconds"] == reported["request_tick_ns"] == 3
    assert report["step_timings"]["with_timing"]["model_call_timing"] == 3


def test_a_failed_v7_request_ends_its_step_failed_with_what_was_measured(mean_task, tmp_path):
    streaming = StreamingChat([])
    calls = []

    def failing(payload, on_event):
        calls.append(1)
        if len(calls) == 3:  # the first sampled request (after one warm-up and one unsampled)
            on_event("response")
            raise OSError("connection reset")
        return streaming(payload, on_event)

    report = measure(
        mean_task,
        tmp_path,
        lambda _payload: pytest.fail("not called"),
        model_server_cgroup=CGROUP,
        model_server_identity=RESOLVED,
        fetch_cgroup_pressure=GrowingReader([]),
        step_timings=True,
        stream_chat=failing,
        request_timing=lambda metrics, wall: {},
    )
    assert report["status"] == "failed" and report["error"] == "OSError: connection reset"
    (failed,) = [e for e in journaled_steps(tmp_path) if e["state"] == "failed"]
    assert failed["model_call_timing"]["client_wall_seconds"] > 0
    assert report["step_timings"]["with_timing"]["model_call_timing"] == 1
    # `steps` counts measured sampled requests; the failed one was not measured.
    assert report["step_timings"]["steps"] == 0


def test_a_v7_step_is_ended_when_its_edge_reading_fails_before_the_request(mean_task, tmp_path):
    """A failure between the step's submission and its request (here the model server cgroup
    read that opens the sampled request's bracket) cancels the step instead of leaving it
    queued, so every journaled step has a terminal event."""

    def unreadable(*_args, **_kwargs):
        raise OSError("cgroup gone")

    report = measure(
        mean_task,
        tmp_path,
        lambda _payload: pytest.fail("not called"),
        model_server_cgroup=CGROUP,
        model_server_identity=RESOLVED,
        fetch_cgroup_pressure=unreadable,
        step_timings=True,
        stream_chat=StreamingChat([]),
        request_timing=lambda metrics, wall: {},
    )
    assert report["status"] == "failed" and "cgroup gone" in report["error"]
    steps = journaled_steps(tmp_path)
    assert [e["state"] for e in steps] == ["queued", "cancelled"]
    assert steps[-1].get("model_call_timing") is None


@pytest.mark.parametrize(
    "settings",
    [
        {"step_timings": True},
        {
            "step_timings": True,
            "model_server_cgroup": CGROUP,
            "model_server_identity": RESOLVED,
        },
    ],
)
def test_step_timings_need_the_edge_readings_and_the_streaming_model(mean_task, tmp_path, settings):
    with pytest.raises(ValueError, match="step timings"):
        measure(mean_task, tmp_path, lambda _payload: RESPONSE, **settings)


def test_the_protocol_with_step_timings_follows_the_probe_set():
    assert protocol_for(services=False, edge_readings=True, step_timings=True)["version"] == (
        "resource-sampling-overhead-v7"
    )
    assert protocol_for(services=True, edge_readings=True, step_timings=True)["version"] == (
        "resource-sampling-overhead-v8"
    )
    with pytest.raises(ValueError, match="edge readings"):
        protocol_for(services=False, edge_readings=False, step_timings=True)


def test_without_step_timings_no_step_is_recorded(mean_task, tmp_path):
    report = measure(mean_task, tmp_path, lambda _payload: RESPONSE)
    assert report["step_timings"] is None
    assert journaled_steps(tmp_path) == []
