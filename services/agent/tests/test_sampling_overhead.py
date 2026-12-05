"""Sampling-overhead protocol with a scripted chat function (a test double, never evidence)."""

import json

import pytest
from agent_test_doubles import FakeGpu
from agentwatch_agent.config import RUNNER_VERSION
from agentwatch_agent.sampling_limits import INTERVAL_FIELDS, LIMITS, judge_sampling
from agentwatch_agent.sampling_overhead import (
    PROTOCOL,
    first_request,
    measure_sampling_overhead,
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
    assert report["runner_version"] == RUNNER_VERSION == "agent-runner-v6"
    # One sampler per sampled request, each with its final round.
    assert report["sampling"]["final_rounds"] == 3
    assert len(report["sampling_coverage"]["samplers"]) == 3
