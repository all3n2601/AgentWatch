"""Synthetic overhead verdicts, overhead declarations and attribution-latency reports.

Every value here is made up to exercise the evidence gates; none is a measurement, and the host
labels and model hashes name no real host or model.
"""

import hashlib
import json
from pathlib import Path

from agentwatch_data.overhead_verdict import METHOD, PROTOCOL

HOST = "synthetic-host"
SAMPLING = "resource-sampling-overhead-v2"
OPT_CONTRACT = ("opt-contract-synthetic", "0123abcd")
LATENCY_STEPS = 30  # agentwatch_model.evidence_gates.MIN_LATENCY_STEPS


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verdict_document(
    verdict: str = "within_budget",
    *,
    host: str = HOST,
    protocol: str = SAMPLING,
    budget: float = 0.05,
    contract: tuple[str, str] = OPT_CONTRACT,
    method: str = METHOD,
    deviated: object = None,
) -> dict:
    attempt = {
        "attempt": 1,
        "status": "completed",
        "pairs": 30,
        "relative_increase": 0.01,
        "interval": [0.0, 0.02],
        "verdict": verdict,
    }
    group = {
        "settings": {"protocol": protocol, "host_label": host},
        "budget": budget,
        "attempts": [attempt, attempt | {"attempt": 2}],
        "verdict": verdict,
    }
    if deviated is not None:
        group["deviated"] = deviated
    return {
        "protocol": PROTOCOL,
        "method": method,
        "contract": {"version": contract[0], "status": "accepted", "sha256": contract[1]},
        "budget": {"max_median_instrumentation_overhead": budget},
        "groups": [group],
    }


def write_json(path: Path, document: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return path


def declaration_text(
    entries: list[dict],
    *,
    evaluation_contract: str,
    version: str = "overhead-evidence-v1",
    acceptance_protocol: str = PROTOCOL,
    required: list[tuple[str, str]] | None = None,
) -> str:
    """A declaration accepting `entries`; by default it requires exactly their measurements."""
    if required is None:
        required = list(
            dict.fromkeys((entry["protocol"], entry["host_label"]) for entry in entries)
        )
    needs = ", ".join(
        f"{{protocol = {json.dumps(protocol)}, host_label = {json.dumps(host)}}}"
        for protocol, host in required
    )
    lines = [
        f'version = "{version}"',
        f'evaluation_contract = "{evaluation_contract}"',
        f'acceptance_protocol = "{acceptance_protocol}"',
        f"required = [{needs}]",
    ]
    if not entries:
        lines.append("accepted = []")
    for entry in entries:
        lines.append("[[accepted]]")
        lines.extend(f"{key} = {json.dumps(value)}" for key, value in entry.items())
    return "\n".join(lines) + "\n"


def entry_for(
    verdict_path: Path,
    *,
    sha256: str | None = None,
    host: str = HOST,
    protocol: str = SAMPLING,
    contract: tuple[str, str] = OPT_CONTRACT,
) -> dict:
    return {
        "sha256": sha256 or sha256_of(verdict_path),
        "host_label": host,
        "protocol": protocol,
        "contract_version": contract[0],
        "contract_sha256": contract[1],
        "reason": "synthetic test verdict",
    }


def write_declaration(
    path: Path, entries: list[dict], *, evaluation_contract: str, **options
) -> Path:
    path.write_text(
        declaration_text(entries, evaluation_contract=evaluation_contract, **options),
        encoding="utf-8",
    )
    return path


def nearest_rank_p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(-(-95 * len(ordered) // 100), 1) - 1]


def latency_report(
    identity: dict,
    contract_version: str,
    *,
    latencies: list[float] | None = None,
    limit: float = 15.0,
    never_visible: int = 0,
    status: str | None = "completed",
    state: str = "ready_not_promoted",
    serving_key_changed: bool = False,
    synthetic_workload: bool | None = False,
    rows_without_terminal_sent: list[str] | None = None,
    unparsed_bodies: int = 0,
) -> dict:
    """An attribution-latency-v1 report with the fields the latency gate reads.

    Its default `synthetic_workload` is false, as a report of real agent runs records; the
    synthetic-workload tool (agentwatch_worker.attribution_latency) always writes true.
    """
    values = latencies or [2.0 + index * 0.001 for index in range(LATENCY_STEPS)]
    report = {
        "report_version": "attribution-latency-v1",
        "synthetic_workload": synthetic_workload,
        "steps": len(values),
        "poll_interval_seconds": 2.0,
        "model_status": {"state": state, "identity": identity},
        "model_states_seen": [state],
        "serving_key_changed": serving_key_changed,
        "machine": {"platform": "synthetic", "machine": "synthetic"},
        "code_revision": {"git_sha": "0" * 40, "dirty": False},
        "started_at": "2026-12-04T00:00:00+00:00",
        "limit_p95_seconds": limit,
        "limit_source": (
            f"pipelines/model/evaluation-contract.toml ({contract_version}) "
            "[overhead] max_attribution_latency_p95_seconds"
        ),
        "client_latency_seconds": {
            "count": len(values),
            "p50": None,
            "p95": nearest_rank_p95(values),
            "max": max(values),
        },
        "steps_never_visible": {"count": never_visible, "step_ids": []},
        "rows_without_terminal_sent": rows_without_terminal_sent or [],
        "proxy": {"unparsed_bodies": unparsed_bodies, "upstream_errors": 0},
        "per_step": [
            {"step_id": f"synthetic-{index}", "client_latency_seconds": value}
            for index, value in enumerate(values)
        ],
    }
    if status is not None:
        report["status"] = status
    return report
