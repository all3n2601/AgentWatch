"""Step completion to visible attribution latency on real agent runs, through the live API.

The workload is real: an operator-given agent command (the instrumented coding agent,
`agentwatch_agent run ...`) is started once per declared task and round, one run at a time,
with `--task <task> --api-url <proxy>` appended. The agent reports its steps to the live API
through a recording proxy in this process. The proxy forwards every request and response
unchanged and reads this process's `time.monotonic()` clock just before it forwards the request
that carries a step's first terminal event. A poller in the same process reads each registered
run's attributions at a fixed rate, as the dashboard does (`LIVE_POLL_INTERVAL_MS`), so the
poll phase is independent of when steps finish; a step is visible when the first poll response
holding its row arrives. Client latency is the difference of the two readings of that one clock.
The server-side figure (`committed_at - step_terminal_received_at`, database clock) is reported
separately and never compared with the client clock.

The report is `attribution-latency-v1` with `synthetic_workload: false` and carries every field
the `attribution_latency` promotion gate reads (`agentwatch_model.evidence_gates`): the served
model status, whose identity names the pair, and the contract's limit source. Before any agent
runs, the pair folders are loaded with the worker's own loader and their identity must equal the
identity the worker serves; a different pair, an unreadable status or an unloadable pair is
refused before measuring and writes no report.

Failures are kept, never replaced: an agent run that exits with a code other than 0 (task
passed) or 1 (task failed or cancelled), registers no run, outlives its timeout, or exits
without the proxy having seen its run closed and every terminal event acknowledged `applied`
stops the session, and so do a malformed attributions page and SIGTERM or SIGHUP to this
process; the report is then written with `status: "failed"` and every step seen before the
stop. A poll that fails on the network is retried at the next tick and counted. A step whose row does not appear within
the visible timeout is counted, never dropped, and makes the result inconclusive. Nothing here
changes a promotion state.
"""

import argparse
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Protocol
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import UUID

from agentwatch_attribution.served_model import ServedModelError, load_served_model
from agentwatch_sdk.attribution import AttributionItem, ModelStatusView
from agentwatch_sdk.live import TERMINAL_STATES, BatchResult, CreateResult

from agentwatch_worker.attribution_latency import (
    DEFAULT_CONTRACT,
    MAX_RESPONSE_BYTES,
    REPORT_VERSION,
    REQUEST_TIMEOUT_SECONDS,
    HttpTransport,
    LatencyLimit,
    MeasurementAborted,
    Transport,
    check_base_url,
    code_revision,
    error_summary,
    iter_new_pages,
    load_latency_limit,
    machine,
    p95_within_limit,
    server_side_seconds,
    summarize,
    write_report,
)
from agentwatch_worker.live_limits import MAX_BODY_BYTES

WORKLOAD_KIND = "real-agent-runs"
MODEL_STATUS_PATH = "/v1/live/attribution/model"
RUNS_ROUTE = "/v1/live/runs"
RECORDS_ROUTE = re.compile(r"/v1/live/runs/([0-9A-Fa-f-]{36})/records")
STATE_ROUTE = re.compile(r"/v1/live/runs/([0-9A-Fa-f-]{36})/state")
JSON_CONTENT_TYPE = "application/json"
# The served states the attribution_latency gate accepts.
READY_STATES = frozenset({"ready_promoted", "ready_not_promoted"})
# The served identity fields that name the pair: the gate checks the first four; the two other
# file hashes make the pre-flight refuse a pair whose preprocessing or calibration file differs.
PAIR_IDENTITY_FIELDS = (
    "training_version",
    "calibration_version",
    "classifier_sha256",
    "regressor_sha256",
    "preprocessing_sha256",
    "calibration_sha256",
)
TASK_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
MAX_RUNS_PER_TASK = 50
# `agentwatch_agent run` exit codes of a run that ended normally: 0 the task passed, 1 the run
# failed or was cancelled. Both are real runs and are measured once the proxy confirms delivery
# (`Session.undelivered`); any other code stops the session.
DELIVERED_EXIT_CODES = frozenset({0, 1})
APPLIED = "applied"
# Signals that end the session as failed, so the current agent is stopped and the report kept.
STOP_SIGNALS = ("SIGTERM", "SIGHUP")
# SIGTERM makes the agent cancel its run cleanly; it is killed if still running after this.
STOP_GRACE_SECONDS = 30.0
MAX_REPORTED_POLL_ERRORS = 20
NOTE = (
    "Real agent runs through the real live API, timed through a recording proxy on one machine. "
    "This report is one input to the attribution-latency gate and does not change any promotion "
    "state; model_status is copied as the worker reported it."
)
FAILED_NOTE = (
    "This measurement session stopped on a failure and is recorded as failed, not replaced. It "
    "decides nothing about the attribution-latency gate (p95_within_limit is null) and does not "
    "change any promotion state."
)

type StepKey = tuple[str, str]  # (run_id, step_id)


class NotStarted(ValueError):
    """Refused before any agent ran: nothing was measured and no report is written."""


class AgentRunFailed(Exception):
    """An agent run whose evidence may be incomplete; the session stops and is reported failed."""


class SessionInterrupted(Exception):
    """A stop signal reached the measurement; the session stops and is reported failed."""


class StopSignals:
    """The stop signals `stop_signals_raise` handles, and a way to ignore any further ones."""

    def __init__(self) -> None:
        self.numbers: list[int] = []
        self.held = False

    def hold(self) -> None:
        """Ignore further stop signals until the context exits. A stop often arrives twice (the
        terminal's SIGHUP to the process group and the wrapper's forwarded signal); a second one
        must not cut short stopping the agent or writing the report."""
        self.held = True
        for number in self.numbers:
            signal.signal(number, signal.SIG_IGN)


@contextmanager
def stop_signals_raise() -> Iterator[StopSignals]:
    """While inside, the first SIGTERM or SIGHUP raises SessionInterrupted in the main thread,
    so the current agent is stopped by `Session.run_agent` and the failed report is written;
    later ones are ignored until the context exits."""
    controls = StopSignals()

    def interrupt(signum: int, _frame: object) -> None:
        if controls.held:
            return
        controls.hold()
        raise SessionInterrupted(f"Stopped by {signal.Signals(signum).name}")

    previous = {}
    for name in STOP_SIGNALS:
        number = getattr(signal, name, None)
        if number is not None:
            previous[number] = signal.signal(number, interrupt)
    controls.numbers = list(previous)
    try:
        yield controls
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


@dataclass(frozen=True)
class Settings:
    base_url: str
    tasks: tuple[str, ...]
    runs_per_task: int
    poll_interval_seconds: float
    visible_timeout_seconds: float
    agent_timeout_seconds: float
    agent_command: tuple[str, ...]

    def validate(self) -> None:
        check_base_url(self.base_url)
        if not self.tasks or not all(TASK_NAME.fullmatch(task) for task in self.tasks):
            raise ValueError("tasks must be one or more agent task names (lowercase, digits, -)")
        if len(set(self.tasks)) != len(self.tasks):
            raise ValueError("each task is named once; runs_per_task sets the repetitions")
        if type(self.runs_per_task) is not int or not 1 <= self.runs_per_task <= MAX_RUNS_PER_TASK:
            raise ValueError(f"runs_per_task must be an integer from 1 to {MAX_RUNS_PER_TASK}")
        for name, value in (
            ("poll_interval_seconds", self.poll_interval_seconds),
            ("visible_timeout_seconds", self.visible_timeout_seconds),
            ("agent_timeout_seconds", self.agent_timeout_seconds),
        ):
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        if not self.agent_command or not self.agent_command[0]:
            raise ValueError("an agent command is required after --")

    def run_order(self) -> list[str]:
        """Every task once per round, in the given order, for `runs_per_task` rounds."""
        return [task for _ in range(self.runs_per_task) for task in self.tasks]

    def workload(self) -> dict[str, object]:
        return {
            "kind": WORKLOAD_KIND,
            "description": (
                "real agent runs: the instrumented coding agent with a real model server, one "
                "run at a time, reporting live steps through a recording proxy"
            ),
            "tasks": list(self.tasks),
            "runs_per_task": self.runs_per_task,
            "run_order": self.run_order(),
            "agent_command": list(self.agent_command),
            "agent_arguments_appended": ["--task", "<task>", "--api-url", "<proxy url>"],
            "agent_runs_in_sequence": True,
            "poll_schedule": (
                "fixed rate on one clock for the whole session; each tick drains the "
                "attributions of every run the current agent registered"
            ),
            "poll_interval_seconds": self.poll_interval_seconds,
            "visible_timeout_seconds": self.visible_timeout_seconds,
            "agent_timeout_seconds": self.agent_timeout_seconds,
        }


def pair_identity(candidates_dir: Path, calibration_dir: Path) -> dict[str, str]:
    """The pair's identity fields, from the worker's own loader and load checks."""
    try:
        identity = load_served_model(candidates_dir, calibration_dir).identity
    except ServedModelError as error:
        raise NotStarted(f"The model pair cannot be loaded ({error.check}): {error}") from error
    return {name: getattr(identity, name) for name in PAIR_IDENTITY_FIELDS}


def read_served_status(api: Transport) -> ModelStatusView:
    try:
        return ModelStatusView.model_validate_json(api("GET", MODEL_STATUS_PATH, None))
    except (OSError, HTTPException, ValueError) as error:
        raise NotStarted(
            f"The live API's model status cannot be read ({type(error).__name__})"
        ) from error


def check_served_pair(status: ModelStatusView, expected: dict[str, str]) -> None:
    """Refuse unless the worker serves the pair whose identity is `expected`."""
    if status.state not in READY_STATES or status.identity is None:
        raise NotStarted(
            f"The worker serves no model pair (state {status.state}, reason {status.reason}); "
            "start it with this pair's folders and AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1"
        )
    served = status.identity.model_dump()
    differ = sorted(name for name, value in expected.items() if served.get(name) != value)
    if differ:
        raise NotStarted(
            f"The worker serves another pair: {', '.join(differ)} differ from the pair folders"
        )


@dataclass(frozen=True)
class Forwarded:
    status: int
    content_type: str
    body: bytes


class Forwarder(Protocol):
    """Send one request to the live API; return its status and body, a refusal included."""

    def __call__(self, method: str, path: str, body: bytes | None) -> Forwarded: ...


class Readable(Protocol):
    def read(self, size: int = -1, /) -> bytes: ...


def bounded_body(response: Readable) -> bytes:
    body = response.read(MAX_RESPONSE_BYTES + 1)
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError("Live API response exceeds the measurement's size limit")
    return body


class HttpForwarder:
    """The standard library HTTP client, bounded by a socket inactivity timeout per request."""

    def __init__(self, base_url: str, timeout_seconds: float = REQUEST_TIMEOUT_SECONDS) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def __call__(self, method: str, path: str, body: bytes | None) -> Forwarded:
        headers = {} if body is None else {"Content-Type": JSON_CONTENT_TYPE}
        request = Request(self.base_url + path, data=body, headers=headers, method=method)
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                content_type = response.headers.get("Content-Type", JSON_CONTENT_TYPE)
                return Forwarded(response.status, content_type, bounded_body(response))
        except HTTPError as error:
            # A refusal is the API's answer: the agent gets its status and body unchanged.
            try:
                content_type = (error.headers or {}).get("Content-Type", JSON_CONTENT_TYPE)
                return Forwarded(error.code, content_type, bounded_body(error))
            finally:
                error.close()


@dataclass
class TerminalSend:
    """A step's first terminal event: `sent_at` was read just before the request was forwarded.
    `disposition` is the API's latest acknowledgement of that event, None until one arrives."""

    run_id: str
    step_id: str
    state: str
    event_id: str | None
    sent_at: float
    disposition: str | None = None


def terminal_events(body: bytes | None) -> list[tuple[str, str, str | None]] | None:
    """(step_id, state, event_id) of each terminal step event in a records batch, or None when
    the body is not a records batch. Validating records is the API's job, not the proxy's.
    Raises TypeError for a record field of an unhashable type."""
    try:
        payload = json.loads(body or b"")
    except ValueError:
        return None
    records = payload.get("records") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        return None
    events = []
    for record in records:
        if (
            isinstance(record, dict)
            and record.get("record_type") == "step_event"
            and record.get("state") in TERMINAL_STATES
            and isinstance(record.get("step_id"), str)
        ):
            event_id = record.get("event_id")
            events.append(
                (
                    record["step_id"],
                    record["state"],
                    event_id if isinstance(event_id, str) else None,
                )
            )
    return events


class RecordingProxy:
    """Forwards each request to the live API unchanged, noting on `clock` when each step's first
    terminal event is forwarded and which runs were registered. Safe to call from many threads."""

    def __init__(self, forward: Forwarder, clock: Callable[[], float]) -> None:
        self.forward = forward
        self.clock = clock
        self.lock = threading.Lock()
        self.terminals: dict[StepKey, TerminalSend] = {}
        self.registered: list[str] = []
        self.closed: dict[str, str] = {}  # run_id -> terminal state the API accepted
        self.unparsed_bodies = 0
        self.upstream_errors = 0

    def handle(self, method: str, path: str, body: bytes | None) -> Forwarded:
        route = urlsplit(path).path
        records = RECORDS_ROUTE.fullmatch(route) if method == "POST" else None
        state = STATE_ROUTE.fullmatch(route) if method == "POST" else None
        sends = self.note_terminals(records.group(1), body) if records else []
        try:
            forwarded = self.forward(method, path, body)
        except (OSError, HTTPException, ValueError) as error:
            # The agent retries a 502 like any unreachable API; the count says it happened.
            with self.lock:
                self.upstream_errors += 1
            detail = f"The latency proxy could not reach the live API ({type(error).__name__})"
            return Forwarded(502, JSON_CONTENT_TYPE, json.dumps({"detail": detail}).encode())
        if 200 <= forwarded.status < 300:
            if records:
                self.note_dispositions(sends, forwarded.body)
            elif state:
                self.note_closure(state.group(1), body)
            elif method == "POST" and route == RUNS_ROUTE:
                self.note_registration(forwarded.body)
        return forwarded

    def note_terminals(self, run_id: str, body: bytes | None) -> list[TerminalSend]:
        """The batch's terminal events, each noted at its first forwarding: a retry of the same
        step keeps the first time, so a delivery retry counts against the latency."""
        try:
            events = terminal_events(body)
            run = str(UUID(run_id))
        except (TypeError, ValueError):
            events = None
        if events is None:
            # Still forwarded: the API answers it, and the agent sees that answer.
            with self.lock:
                self.unparsed_bodies += 1
            return []
        sent_at = self.clock()
        with self.lock:
            for step_id, state, event_id in events:
                self.terminals.setdefault(
                    (run, step_id), TerminalSend(run, step_id, state, event_id, sent_at)
                )
            return [self.terminals[(run, step_id)] for step_id, _, _ in events]

    def note_dispositions(self, sends: list[TerminalSend], body: bytes) -> None:
        try:
            result = BatchResult.model_validate_json(body)
        except ValueError:
            with self.lock:
                self.unparsed_bodies += 1
            return
        acknowledged = {str(ack.record_id): ack.disposition for ack in result.acknowledgements}
        with self.lock:
            for send in sends:
                if send.event_id in acknowledged:
                    send.disposition = acknowledged[send.event_id]

    def note_closure(self, run_id: str, body: bytes | None) -> None:
        """Note a run change the API accepted that closed the run (a terminal state)."""
        try:
            change = json.loads(body or b"")
            state = change.get("state") if isinstance(change, dict) else None
            closing = isinstance(state, str) and state in TERMINAL_STATES
            run = str(UUID(run_id))
        except ValueError:
            closing = False
        if not closing:
            return
        with self.lock:
            self.closed.setdefault(run, state)

    def note_registration(self, body: bytes) -> None:
        try:
            run_id = str(CreateResult.model_validate_json(body).run_id)
        except ValueError:
            with self.lock:
                self.unparsed_bodies += 1
            return
        with self.lock:
            if run_id not in self.registered:
                self.registered.append(run_id)

    def registered_runs(self) -> list[str]:
        with self.lock:
            return list(self.registered)

    def terminal_sends(self) -> dict[StepKey, TerminalSend]:
        with self.lock:
            return dict(self.terminals)

    def closed_runs(self) -> dict[str, str]:
        with self.lock:
            return dict(self.closed)


class ProxyHandler(BaseHTTPRequestHandler):
    """Relays every request to `proxy`; `serve_proxy` binds the proxy on a subclass."""

    proxy: RecordingProxy

    def relay(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY_BYTES:
            detail = f"Request bodies must declare a length of at most {MAX_BODY_BYTES} bytes"
            self.reply(Forwarded(413, JSON_CONTENT_TYPE, json.dumps({"detail": detail}).encode()))
            return
        body = self.rfile.read(length) if length else None
        self.reply(self.proxy.handle(self.command, self.path, body))

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = relay

    def reply(self, forwarded: Forwarded) -> None:
        self.send_response(forwarded.status)
        self.send_header("Content-Type", forwarded.content_type)
        self.send_header("Content-Length", str(len(forwarded.body)))
        self.end_headers()
        self.wfile.write(forwarded.body)

    def log_message(self, format: str, *args: object) -> None:
        """Not logged: the agent journals every request it sends."""


@contextmanager
def serve_proxy(proxy: RecordingProxy) -> Iterator[str]:
    """Serve `proxy` on a free loopback port for the block; yield its base URL."""
    handler = type("BoundProxyHandler", (ProxyHandler,), {"proxy": proxy})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(
        target=server.serve_forever, name="attribution-latency-proxy", daemon=True
    )
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class AgentProcess(Protocol):
    log_name: str | None

    def poll(self) -> int | None: ...

    def stop(self) -> int: ...


class AgentLauncher(Protocol):
    def __call__(self, index: int, task: str, api_url: str) -> AgentProcess: ...


def signal_group(process: subprocess.Popen, signum: int) -> None:
    try:
        os.killpg(process.pid, signum)
    except ProcessLookupError:
        pass  # The whole group already exited.


class SubprocessAgent:
    def __init__(self, process: subprocess.Popen, log_name: str) -> None:
        self.process = process
        self.log_name: str | None = log_name

    def poll(self) -> int | None:
        return self.process.poll()

    def stop(self) -> int:
        """SIGTERM to the agent's process group, then SIGKILL after the grace period."""
        signal_group(self.process, signal.SIGTERM)
        try:
            return self.process.wait(STOP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            signal_group(self.process, signal.SIGKILL)
            return self.process.wait()


class SubprocessAgents:
    """Starts `command --task <task> --api-url <proxy>` per run in its own process group (POSIX),
    with its output in one new log file per run."""

    def __init__(self, command: Sequence[str], log_dir: Path) -> None:
        self.command = tuple(command)
        self.log_dir = log_dir

    def __call__(self, index: int, task: str, api_url: str) -> AgentProcess:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        log_path = self.log_dir / f"agent-run-{index:03d}-{task}.log"
        with log_path.open("xb") as log:
            process = subprocess.Popen(
                [*self.command, "--task", task, "--api-url", api_url],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=os.environ | {"AGENTWATCH_API_URL": api_url},
                start_new_session=True,
            )
        return SubprocessAgent(process, log_path.name)


@dataclass
class AgentRunRecord:
    index: int
    task: str
    log: str | None
    run_ids: list[str] = field(default_factory=list)
    exit_code: int | None = None
    timed_out: bool = False
    wall_seconds: float | None = None


class Session:
    """Agent runs one at a time; the current agent's runs are polled at a fixed rate."""

    def __init__(
        self,
        settings: Settings,
        api: Transport,
        proxy: RecordingProxy,
        clock: Callable[[], float],
        sleep: Callable[[float], None],
    ) -> None:
        self.settings = settings
        self.api = api
        self.proxy = proxy
        self.clock = clock
        self.sleep = sleep
        self.cursors: dict[str, int] = {}
        self.seen: dict[StepKey, AttributionItem] = {}
        self.visible_at: dict[StepKey, float] = {}
        self.model_states_seen: set[str] = set()
        self.serving_keys_seen: set[str] = set()
        self.feature_versions_seen: set[str] = set()
        self.poll_spacings: list[float] = []
        self.last_poll: float | None = None
        self.failed_polls: list[dict[str, object]] = []
        self.agent_runs: list[AgentRunRecord] = []
        self.next_poll = clock() + settings.poll_interval_seconds

    def run_agent(self, index: int, task: str, start: Callable[[], AgentProcess]) -> None:
        """Start the agent, then poll until it exits and each of its terminal steps is visible
        or timed out."""
        # Counted before the start, so a run registered at once still belongs to this agent.
        earlier_runs = len(self.proxy.registered_runs())
        started = self.clock()
        process = start()
        record = AgentRunRecord(index, task, process.log_name)
        self.agent_runs.append(record)
        try:
            while True:
                self.wait_for_tick()
                record.run_ids = self.proxy.registered_runs()[earlier_runs:]
                self.poll(record.run_ids)
                if record.exit_code is None:
                    record.exit_code = process.poll()
                timeout = self.settings.agent_timeout_seconds
                if record.exit_code is None and self.clock() - started >= timeout:
                    record.timed_out = True
                    record.exit_code = process.stop()
                if record.exit_code is None:
                    continue
                if record.timed_out:
                    raise AgentRunFailed(
                        f"Agent run {index} ({task}) outlived its {timeout:g} s timeout and was "
                        f"stopped (exit code {record.exit_code})"
                    )
                if record.exit_code not in DELIVERED_EXIT_CODES:
                    raise AgentRunFailed(
                        f"Agent run {index} ({task}) exited with code {record.exit_code}"
                    )
                # Read again: the agent may have registered after this tick's poll began.
                record.run_ids = self.proxy.registered_runs()[earlier_runs:]
                if not record.run_ids:
                    raise AgentRunFailed(f"Agent run {index} ({task}) registered no live run")
                undelivered = self.undelivered(record.run_ids)
                if undelivered:
                    raise AgentRunFailed(
                        f"Agent run {index} ({task}) exited with code {record.exit_code} but "
                        f"{undelivered}"
                    )
                if self.resolved(record.run_ids):
                    return
        finally:
            if record.exit_code is None:
                record.exit_code = process.stop()
            record.wall_seconds = self.clock() - started

    def undelivered(self, run_ids: list[str]) -> str | None:
        """Why the proxy cannot confirm the runs' evidence was delivered, or None: each run must
        have been closed by a run change the API accepted, and each terminal event acknowledged
        `applied`. An exit code alone does not prove delivery."""
        closed = self.proxy.closed_runs()
        unclosed = [run_id for run_id in run_ids if run_id not in closed]
        if unclosed:
            return f"the proxy saw no accepted close of run(s) {', '.join(unclosed)}"
        unapplied = sorted(
            f"{send.run_id}/{send.step_id}"
            for send in self.proxy.terminal_sends().values()
            if send.run_id in run_ids and send.disposition != APPLIED
        )
        if unapplied:
            return f"terminal events were not acknowledged applied: {', '.join(unapplied)}"
        return None

    def wait_for_tick(self) -> None:
        self.sleep(max(0.0, self.next_poll - self.clock()))
        # A tick that overran its slot is followed at once, never by a burst of catch-up polls.
        self.next_poll = max(self.next_poll + self.settings.poll_interval_seconds, self.clock())

    def poll(self, run_ids: list[str]) -> None:
        """Drain every new attributions page of each run, noting when each row first arrived."""
        if not run_ids:
            self.last_poll = None
            return
        tick = self.clock()
        if self.last_poll is not None:
            self.poll_spacings.append(tick - self.last_poll)
        self.last_poll = tick
        for run_id in run_ids:
            try:
                self.drain(run_id)
            except (OSError, HTTPException) as error:
                # A dashboard retries at its next tick, so the steps' latency includes the miss.
                # A malformed page (ValueError) is not retried: it stops the session.
                self.failed_polls.append(error_summary(error))

    def drain(self, run_id: str) -> None:
        """Note each new row as its page arrives, so a later page's failure keeps earlier ones."""
        pages = iter_new_pages(self.api, UUID(run_id), self.cursors.get(run_id, 0), self.clock)
        for received, page, cursor in pages:
            self.cursors[run_id] = cursor
            self.model_states_seen.add(page.model.state)
            self.serving_keys_seen.add(page.model.serving_key)
            for item in page.attributions:
                key = (run_id, item.record.step_id)
                if key not in self.seen:
                    self.seen[key] = item
                    self.visible_at[key] = received
                    self.feature_versions_seen.add(item.record.feature_version)

    def resolved(self, run_ids: list[str]) -> bool:
        now = self.clock()
        return all(
            key in self.visible_at or now - send.sent_at >= self.settings.visible_timeout_seconds
            for key, send in self.proxy.terminal_sends().items()
            if send.run_id in run_ids
        )

    def latency(self, key: StepKey, send: TerminalSend) -> float | None:
        """Client latency, or None when the row was not visible within the visible timeout."""
        visible_at = self.visible_at.get(key)
        if visible_at is None:
            return None
        elapsed = visible_at - send.sent_at
        return elapsed if elapsed <= self.settings.visible_timeout_seconds else None

    def step_results(self) -> list["StepResult"]:
        """Every step whose terminal event was forwarded, in the order they were forwarded."""
        tasks = {run_id: run.task for run in self.agent_runs for run_id in run.run_ids}
        results = []
        sends = sorted(self.proxy.terminal_sends().items(), key=lambda pair: pair[1].sent_at)
        for key, send in sends:
            latency = self.latency(key, send)
            item = self.seen.get(key) if latency is not None else None
            results.append(
                StepResult(
                    run_id=send.run_id,
                    step_id=send.step_id,
                    task=tasks.get(send.run_id),
                    terminal_state=send.state,
                    terminal_disposition=send.disposition,
                    client_latency_seconds=latency,
                    server_side_seconds=None if item is None else server_side_seconds(item),
                    model_outcome=None if item is None else item.record.model.outcome,
                    feature_version=None if item is None else item.record.feature_version,
                    row_seen=key in self.seen,
                )
            )
        return results


@dataclass(frozen=True)
class StepResult:
    """One step's outcome: latencies are None unless its row was visible within the timeout.
    `row_seen` is also true for a row that arrived only after the timeout."""

    run_id: str
    step_id: str
    task: str | None
    terminal_state: str
    terminal_disposition: str | None
    client_latency_seconds: float | None
    server_side_seconds: float | None
    model_outcome: str | None
    feature_version: str | None
    row_seen: bool

    @property
    def name(self) -> str:
        return f"{self.run_id}/{self.step_id}"

    @property
    def visible(self) -> bool:
        return self.client_latency_seconds is not None

    def as_report(self) -> dict[str, object]:
        return asdict(self) | {"visible": self.visible}


def measure_agent_runs(
    settings: Settings,
    pair: dict[str, object],
    expected_identity: dict[str, str],
    *,
    api: Transport,
    forward: Forwarder,
    launch: AgentLauncher,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    revision: Callable[[], dict[str, object]] = code_revision,
    serve: Callable[[RecordingProxy], AbstractContextManager[str]] = serve_proxy,
    limit: LatencyLimit | None = None,
    hold_stop_signals: Callable[[], None] = lambda: None,
) -> dict[str, object]:
    """Run the declared agent runs and report each terminal step's visible latency.

    `limit` is the contract the report names; None reads the live contract. `hold_stop_signals`
    is called as soon as the runs end or fail, before the report is built (which runs git), so a
    stop signal then cannot lose the report. Raises NotStarted before any agent runs, or
    MeasurementAborted carrying a failed report.
    """
    settings.validate()
    limit = load_latency_limit() if limit is None else limit
    status = read_served_status(api)
    check_served_pair(status, expected_identity)
    proxy = RecordingProxy(forward, clock)
    session = Session(settings, api, proxy, clock, sleep)
    started_at = datetime.now(UTC)

    def header(report_status: str, steps: list[StepResult]) -> dict[str, object]:
        """The declared parameters and context every report carries, completed or failed."""
        return {
            "report_version": REPORT_VERSION,
            "status": report_status,
            "synthetic_workload": False,
            "workload": settings.workload(),
            "steps": len(steps),
            "poll_interval_seconds": settings.poll_interval_seconds,
            "visible_timeout_seconds": settings.visible_timeout_seconds,
            "base_url": settings.base_url,
            "pair": pair | {"identity": expected_identity, "served_identity_matches": True},
            "model_status": status.model_dump(mode="json"),
            "model_states_seen": sorted(session.model_states_seen),
            "feature_versions_seen": sorted(session.feature_versions_seen),
            "machine": machine(),
            "code_revision": revision(),
            "started_at": started_at.isoformat(),
            "limit_p95_seconds": limit.p95_seconds,
            "limit_source": limit.source,
            "agent_runs": [asdict(run) for run in session.agent_runs],
            "proxy": {
                "unparsed_bodies": proxy.unparsed_bodies,
                "upstream_errors": proxy.upstream_errors,
            },
            "failed_polls": {
                "count": len(session.failed_polls),
                "first": session.failed_polls[:MAX_REPORTED_POLL_ERRORS],
            },
        }

    try:
        with serve(proxy) as proxy_url:
            for index, task in enumerate(settings.run_order()):
                session.run_agent(
                    index, task, lambda index=index, task=task: launch(index, task, proxy_url)
                )
        hold_stop_signals()
    except (
        OSError,
        HTTPException,
        ValueError,
        AgentRunFailed,
        SessionInterrupted,
        KeyboardInterrupt,
    ) as error:
        hold_stop_signals()
        steps = session.step_results()
        raise MeasurementAborted(
            header("failed", steps)
            | {
                "failed_at": datetime.now(UTC).isoformat(),
                "error": error_summary(error),
                "steps_completed": sum(1 for step in steps if step.visible),
                "p95_within_limit": None,
                "per_step": [step.as_report() for step in steps],
                "note": FAILED_NOTE,
            }
        ) from error
    finished_at = datetime.now(UTC)

    steps = session.step_results()
    never_visible = [step.name for step in steps if not step.visible]
    client = summarize(
        [step.client_latency_seconds for step in steps if step.client_latency_seconds is not None]
    )
    server = summarize(
        [step.server_side_seconds for step in steps if step.server_side_seconds is not None]
    )
    sent = proxy.terminal_sends()
    rows_without_terminal_sent = sorted(
        f"{run_id}/{step_id}" for run_id, step_id in session.seen if (run_id, step_id) not in sent
    )
    # A row whose terminal event the proxy never saw forwarded, or a body it could not parse,
    # means a step may be missing from the statistic: inconclusive, like a never-visible step.
    unmeasured = len(never_visible) + len(rows_without_terminal_sent) + proxy.unparsed_bodies
    return header("completed", steps) | {
        "serving_key_changed": session.serving_keys_seen - {status.serving_key} != set(),
        "finished_at": finished_at.isoformat(),
        "clock": (
            "client time.monotonic(): from just before the proxy forwards the request carrying "
            "a step's first terminal event to the arrival of the first fixed-rate poll response "
            "holding its attribution"
        ),
        "statistic": "nearest-rank p95 of client_latency_seconds",
        "p95_within_limit": p95_within_limit(client, unmeasured, limit_seconds=limit.p95_seconds),
        "client_latency_seconds": client,
        "server_side_seconds": server,
        "server_side_clock": (
            "database clock: committed_at - step_terminal_received_at; never compared with the "
            "client clock"
        ),
        "poll_spacing_seconds": summarize(session.poll_spacings),
        "steps_never_visible": {"count": len(never_visible), "step_ids": never_visible},
        "steps_visible_after_timeout": [
            step.name for step in steps if not step.visible and step.row_seen
        ],
        "rows_without_terminal_sent": rows_without_terminal_sent,
        "terminal_states": dict(sorted(Counter(step.terminal_state for step in steps).items())),
        "model_outcomes": dict(
            sorted(Counter(str(step.model_outcome) for step in steps if step.visible).items())
        ),
        "per_step": [step.as_report() for step in steps],
        "note": NOTE,
    }


def split_agent_command(argv: Sequence[str]) -> tuple[list[str], list[str]]:
    """The tool's own arguments, and the agent command after the first `--`."""
    if "--" not in argv:
        return list(argv), []
    split = list(argv).index("--")
    return list(argv[:split]), list(argv[split + 1 :])


def parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Measure step completion to visible attribution latency on real agent runs "
        "through a running worker that serves the given model pair.",
        epilog="Everything after -- is the agent command; --task <task> --api-url <proxy> is "
        "appended to it for each run. POSIX only: agents run in their own process groups.",
    )
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--candidates-dir", type=Path, required=True)
    parser.add_argument("--calibration-dir", type=Path, required=True)
    parser.add_argument("--task", action="append", required=True, dest="tasks")
    parser.add_argument("--runs-per-task", type=int, required=True)
    parser.add_argument("--poll-interval-seconds", type=float, required=True)
    parser.add_argument("--visible-timeout-seconds", type=float, required=True)
    parser.add_argument("--agent-timeout-seconds", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--agent-log-dir", type=Path, required=True)
    parser.add_argument(
        "--contract",
        type=Path,
        default=DEFAULT_CONTRACT,
        help="Evaluation contract whose latency limit the report names (default: the live one); "
        "pass the contract the pair was calibrated under",
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="Check the served pair, print its identity as JSON and run no agent",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """0 for a completed session (or a passed pre-flight); 1 for a failed session (its report
    written) or an unwritable report; 2 when refused before any agent ran (no report)."""
    own, command = split_agent_command(sys.argv[1:] if argv is None else argv)
    arguments = parse_arguments(own)
    settings = Settings(
        base_url=arguments.base_url,
        tasks=tuple(arguments.tasks),
        runs_per_task=arguments.runs_per_task,
        poll_interval_seconds=arguments.poll_interval_seconds,
        visible_timeout_seconds=arguments.visible_timeout_seconds,
        agent_timeout_seconds=arguments.agent_timeout_seconds,
        agent_command=tuple(command),
    )
    pair: dict[str, object] = {
        "candidates_dir": str(arguments.candidates_dir),
        "calibration_dir": str(arguments.calibration_dir),
    }
    api = HttpTransport(settings.base_url)
    try:
        settings.validate()
        limit = load_latency_limit(arguments.contract)
        if shutil.which(settings.agent_command[0]) is None:
            raise NotStarted(f"The agent command {settings.agent_command[0]!r} was not found")
        if not arguments.preflight_only and arguments.output.exists():
            raise NotStarted(f"Refusing to overwrite {arguments.output}")
        expected = pair_identity(arguments.candidates_dir, arguments.calibration_dir)
        if arguments.preflight_only:
            status = read_served_status(api)
            check_served_pair(status, expected)
            print(json.dumps(pair | {"identity": expected, "served_state": status.state}, indent=2))
            return 0
        with stop_signals_raise() as stop_signals:
            try:
                report = measure_agent_runs(
                    settings,
                    pair,
                    expected,
                    api=api,
                    forward=HttpForwarder(settings.base_url),
                    launch=SubprocessAgents(settings.agent_command, arguments.agent_log_dir),
                    limit=limit,
                    hold_stop_signals=stop_signals.hold,
                )
            except MeasurementAborted as aborted:
                print(f"Latency measurement failed: {aborted}", file=sys.stderr)
                if write_report(arguments.output, aborted.report):
                    print(f"{arguments.output}: failed session recorded", file=sys.stderr)
                return 1
            if not write_report(arguments.output, report):
                return 1
    except ValueError as error:
        print(f"Latency measurement not started: {error}", file=sys.stderr)
        return 2
    print(
        f"{arguments.output}: client latency {report['client_latency_seconds']}, server-side "
        f"{report['server_side_seconds']}, never visible {report['steps_never_visible']}, "
        f"p95_within_limit={report['p95_within_limit']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
