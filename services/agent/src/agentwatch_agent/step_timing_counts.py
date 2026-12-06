"""Count the terminal step events that carry agent-runner-v8's step timings (ADR 0024).

The overhead tools' step-timing protocols (`agent-overhead-v3`, `resource-sampling-overhead-v7`
and `-v8`) pass every step event they record through a `StepTimingCounter`, and report its
counts. Instrumentation overhead acceptance protocol v8 counts an attempt only when these show
that each instrumented step's terminal event carried its timing object, so an attempt that did
not measure the timings is never mistaken for one that did.
"""

from collections.abc import Callable

from agentwatch_sdk.live import TERMINAL_STATES, TIMING_STEP_TYPES, StepEvent


class StepTimingCounter:
    """Forward step events to `emit` and count, per timing field, the terminal events that
    carried it and how many of its values were reported (not null)."""

    def __init__(self, emit: Callable[[StepEvent], None]):
        self._emit = emit
        self.terminal_events = 0
        self.with_timing = dict.fromkeys(TIMING_STEP_TYPES, 0)
        self.reported_values: dict[str, dict[str, int]] = {name: {} for name in TIMING_STEP_TYPES}
        self._finished_ticks: dict[str, int] = {}

    def __call__(self, event: StepEvent) -> None:
        # Counted only once the event was accepted, so a refused event is never counted.
        self._emit(event)
        if event.state not in TERMINAL_STATES:
            return
        self.terminal_events += 1
        if event.finished_tick_ns is not None:
            self._finished_ticks[event.step_id] = event.finished_tick_ns
        for name in TIMING_STEP_TYPES:
            timing = getattr(event, name)
            if timing is None:
                continue
            self.with_timing[name] += 1
            reported = self.reported_values[name]
            for key, value in timing.model_dump().items():
                reported[key] = reported.get(key, 0) + (value is not None)

    def finished_tick_ns(self, step_id: str) -> int | None:
        """The finish tick of the step's terminal event, or None before it ended."""
        return self._finished_ticks.get(step_id)

    def counts(self) -> dict:
        return {
            "terminal_events": self.terminal_events,
            "with_timing": dict(self.with_timing),
            "reported_values": {name: dict(keys) for name, keys in self.reported_values.items()},
        }
