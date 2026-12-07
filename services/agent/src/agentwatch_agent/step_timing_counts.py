"""Count the terminal step events that carry agent-runner-v8's step timings (ADR 0024).

The overhead tools' step-timing protocols (`agent-overhead-v3`, `resource-sampling-overhead-v7`
and `-v8`) pass every step event they record through a `StepTimingCounter`, and report its
counts. Instrumentation overhead acceptance protocol v8 counts an attempt only when these show
that each instrumented step's terminal event carried its timing object, so an attempt that did
not measure the timings is not mistaken for one that did. That condition is checked by the
operator from these counts, as the protocol v8 record does
(docs/instrumentation-overhead/2026-12-06-protocol-v8); `overhead_verdict` does not read
them or the measurement protocol version, so it would also judge a file without them.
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

    def __call__(self, event: StepEvent) -> None:
        # Counted only once the event was accepted, so a refused event is never counted.
        self._emit(event)
        if event.state not in TERMINAL_STATES:
            return
        self.terminal_events += 1
        for name in TIMING_STEP_TYPES:
            timing = getattr(event, name)
            if timing is None:
                continue
            self.with_timing[name] += 1
            reported = self.reported_values[name]
            for key, value in timing.model_dump().items():
                reported[key] = reported.get(key, 0) + (value is not None)

    def counts(self) -> dict:
        return {
            "terminal_events": self.terminal_events,
            "with_timing": dict(self.with_timing),
            "reported_values": {name: dict(keys) for name, keys in self.reported_values.items()},
        }
