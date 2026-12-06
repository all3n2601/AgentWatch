"""Backfill the step timings of a journal recorded before agent-runner-v8 from its run evidence.

Since agent-runner-v8 (ADR 0024) each executed model call, test run and retrieval call's
terminal step event carries its timing (`model_call_timing`, `test_run_timing`,
`retrieval_timing`), built by `agentwatch_sdk.evidence_timings` from the evidence record the
runner writes to `agent-evidence.json`. Earlier journals lack them, but their runs wrote the same
evidence records, so this module applies the same mapping to them and puts each object on the
terminal event where agent-runner-v8 would have sent it (ADR 0025). step-features-v5 then reads
backfilled and carried events alike, through one implementation.

The backfill is labelled wherever it is used (the release manifest's `step_timings`, the data
card): a backfilled value is one the live event could have carried, since the mapping uses only
what the runner knows when the step ends, but it was not delivered live.

- A journal in which any step event already carries a timing is used as recorded, never
  overwritten or completed.
- Only the terminal event of an executed step (a start tick) gets a timing, and only of its own
  step type: a model call's from its `model_calls` record, a `run_tests` tool call's or the
  runner verification's from that test run's evidence, and a retrieval call's from its search
  evidence, matched by step_id. A record the mapping finds no timing in adds nothing.
- An evidence record whose step_id repeats, or a filled event the live contract refuses (such as
  a request tick outside the step's execution), makes that step invalid; it is reported, not
  filled with a guess and not silently left unfilled.
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from agentwatch_sdk.evidence_timings import (
    model_call_timing,
    project_test_run_timing,
    retrieval_timing,
)
from agentwatch_sdk.live import TERMINAL_STATES, TIMING_STEP_TYPES, StepEvent
from pydantic import BaseModel, ValidationError

# Recorded in the release manifest of every schema that reads backfilled timings.
BACKFILL_METHOD = "agentwatch_sdk.evidence_timings applied to agent-evidence.json (ADR 0025)"
RUN_TESTS_TOOL = "run_tests"  # agentwatch_agent.tools.RUN_TESTS_TOOL; the agent is not imported


@dataclass(frozen=True)
class Backfill:
    events: tuple[StepEvent, ...]
    # Terminal events given a timing from the evidence; 0 for a journal used as recorded.
    filled_events: int
    # Whether the journal already carried timings (agent-runner-v8 and later).
    carried: bool
    # Steps whose evidence is ambiguous or whose filled event the contract refuses.
    invalid_step_ids: frozenset[str] = frozenset()


def carries_timings(events: Iterable[StepEvent]) -> bool:
    return any(getattr(event, name) is not None for event in events for name in TIMING_STEP_TYPES)


def records(evidence: Mapping, key: str) -> list[Mapping]:
    value = evidence.get(key)
    return [item for item in value if isinstance(item, Mapping)] if isinstance(value, list) else []


def evidence_timings(evidence: Mapping) -> tuple[dict[str, dict[str, BaseModel]], set[str]]:
    """Each step's candidate timings by field, and the steps whose evidence repeats a step_id."""
    found: dict[str, dict[str, BaseModel | None]] = {}
    seen: Counter[str] = Counter()

    def add(step_id: object, field: str, timing: BaseModel | None) -> None:
        if isinstance(step_id, str):
            seen[step_id] += 1
            found.setdefault(step_id, {})[field] = timing

    for call in records(evidence, "model_calls"):
        add(call.get("step_id"), "model_call_timing", model_call_timing(call))
    for call in records(evidence, "tool_calls"):
        details = call.get("evidence") if isinstance(call.get("evidence"), Mapping) else {}
        if call.get("name") == RUN_TESTS_TOOL:
            add(call.get("step_id"), "test_run_timing", project_test_run_timing(details))
        else:
            add(call.get("step_id"), "retrieval_timing", retrieval_timing(details))
    verification = evidence.get("verification")
    if isinstance(verification, Mapping):
        add(verification.get("step_id"), "test_run_timing", project_test_run_timing(verification))
    timings = {
        step_id: {field: timing for field, timing in fields.items() if timing is not None}
        for step_id, fields in found.items()
    }
    return timings, {step_id for step_id, count in seen.items() if count > 1}


def backfill(events: Iterable[StepEvent], evidence: Mapping) -> Backfill:
    """The journal's events with the timings agent-runner-v8 would have sent filled in."""
    events = tuple(events)
    if carries_timings(events):
        return Backfill(events, 0, carried=True)
    timings, repeated = evidence_timings(evidence)
    filled, count, invalid = [], 0, set()
    for event in events:
        fields = timings.get(event.step_id, {})
        timing = {
            field: value.model_dump(mode="json")
            for field, value in fields.items()
            if TIMING_STEP_TYPES[field] == event.step_type
        }
        if event.state not in TERMINAL_STATES or event.started_tick_ns is None or not timing:
            filled.append(event)
            continue
        if event.step_id in repeated:
            invalid.add(event.step_id)
            filled.append(event)
            continue
        try:
            filled.append(StepEvent.model_validate(event.model_dump(mode="json") | timing))
        except ValidationError:
            invalid.add(event.step_id)
            filled.append(event)
            continue
        count += 1
    return Backfill(tuple(filled), count, carried=False, invalid_step_ids=frozenset(invalid))
