import os
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

import psycopg
import pytest
from agentwatch_worker.app import app
from agentwatch_worker.identity_store import IdentityStore
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo


@pytest.fixture
def evidence():
    run_id = str(uuid4())

    def step(name, offset):
        submitted = 1_700_000_000_000_000_000 + offset
        return {
            "step_id": name,
            "submitted_ns": submitted,
            "started_ns": submitted + 1_000_000,
            "finished_ns": submitted + 1_000_000_000,
            "duration_seconds": 1,
            "queue_seconds": 0.001,
            "execution_seconds": 0.999,
            "cpu_seconds": 0.9,
            "queue_fraction": 0.001,
            "resource": "none",
            "checksum": "fixed",
            "evidence": "worker timestamps",
            "rule_version": "cpu-queue-v1",
            "threshold_seconds": 0.01,
        }

    clean = step("clean", 4_000_000_000)
    span = {
        "name": "sandbox.run_tests",
        "context": {"trace_id": "0x" + "a" * 32, "span_id": "0x" + "b" * 16},
        "start_time": datetime.fromtimestamp(clean["submitted_ns"] / 1e9, UTC).isoformat(),
        "end_time": datetime.fromtimestamp(clean["finished_ns"] / 1e9, UTC).isoformat(),
        "attributes": {
            "agentwatch.run_id": run_id,
            "agentwatch.step_id": "clean",
            "agentwatch.resource_class": "cpu_sandbox",
        },
    }
    return {
        "kind": "coding",
        "result": {
            "run_id": run_id,
            "experiment": {
                "worker_capacity": 1,
                "iterations": 1000,
                "baseline_repeats": 3,
                "workload": "tests",
                "tests_per_step": 3,
            },
            "baseline": {
                "execution_cv": 0.02,
                "queue_threshold_seconds": 0.01,
                "steps": [step(f"baseline-{i}", i * 1_000_000_000) for i in range(3)],
            },
            "clean": clean,
            "contended": step("contended", 5_000_000_000),
            "checks": {"passed": True, "stable_baseline": True},
            "limitations": [],
        },
        "spans": [span],
        "samples": [
            {
                "timestamp_ns": clean["submitted_ns"],
                "cpu_pressure": None,
                "cgroup_cpu_stat": None,
                "unavailable": ["unsupported"],
            }
        ],
    }


@pytest.fixture
def agent_placement_evidence():
    """LLM demo agent evidence carrying each model_placement state the demo can record."""
    measured = {
        "source": "ollama /api/ps",
        "status": "measured",
        "size_bytes": 1_702_593_821,
        "size_vram_bytes": 1_702_593_821,
        "gpu_memory_fraction": 1.0,
        "digest": None,
        "quantization_level": "Q4_K_M",
        "context_length": 4096,
        "observed_at": "2026-10-13T23:01:58.123456+00:00",
        "read_seconds": 0.004,
    }
    unavailable = {
        "source": "ollama /api/ps",
        "status": "unavailable",
        "reason": "placement request failed: connection refused",
        "observed_at": "2026-10-13T23:02:00.000001+00:00",
        "read_seconds": 0.0,
    }
    return {
        "model": "qwen3:1.7b",
        "status": "passed",
        "inference": [
            {"request_index": 0, "wall_seconds": 0.36, "metrics": {}, "model_placement": measured},
            {
                "request_index": 1,
                "wall_seconds": 1.17,
                "metrics": {},
                "model_placement": unavailable,
            },
        ],
        "model_placement": measured,
    }


def isolated_client(monkeypatch):
    """Yield a TestClient on its own PostgreSQL schema; callers set the auth environment first."""
    dsn = os.environ.get("AGENTWATCH_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set AGENTWATCH_TEST_DATABASE_URL for isolated PostgreSQL API tests")
    schema = "aw_test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    monkeypatch.setenv("DATABASE_URL", make_conninfo(dsn, options=f"-csearch_path={schema}"))
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def client(monkeypatch):
    # Open mode keeps every pre-identity test unauthenticated and unchanged.
    monkeypatch.setenv("AGENTWATCH_AUTH_MODE", "open")
    monkeypatch.delenv("AGENTWATCH_SERVICE_TOKEN", raising=False)
    yield from isolated_client(monkeypatch)


@pytest.fixture
def auth_client(monkeypatch):
    """A client whose worker requires credentials; `service_token` is generated per test."""
    service_token = secrets.token_urlsafe(24)
    monkeypatch.setenv("AGENTWATCH_AUTH_MODE", "required")
    monkeypatch.setenv("AGENTWATCH_SERVICE_TOKEN", service_token)
    for test_client in isolated_client(monkeypatch):
        test_client.service_token = service_token
        yield test_client


@dataclass(frozen=True)
class TenantFixture:
    enterprise_id: UUID
    user_id: UUID
    key_id: UUID
    member_token: str
    key_token: str


@dataclass(frozen=True)
class Tenants:
    identity: IdentityStore
    admin_id: UUID
    admin_token: str
    service_token: str
    first: TenantFixture
    second: TenantFixture


def build_tenant(identity: IdentityStore, admin_id: UUID, name: str) -> TenantFixture:
    enterprise = identity.create_enterprise(admin_id, name.title(), name)
    email = f"member@{name}.example.com"
    password = secrets.token_urlsafe(18)
    invite = identity.create_invite(
        admin_id, email, "enterprise_member", enterprise["enterprise_id"]
    )
    user = identity.accept_invite(invite["token"], password)["user"]
    session = identity.login(email, password)
    key = identity.create_key(admin_id, enterprise["enterprise_id"], f"{name} sdk")
    return TenantFixture(
        enterprise_id=enterprise["enterprise_id"],
        user_id=user["user_id"],
        key_id=key["key_id"],
        member_token=session["session_token"],
        key_token=key["token"],
    )


@pytest.fixture
def tenants(auth_client):
    """Two active enterprises with a member session and an SDK key each, plus a platform admin."""
    identity = IdentityStore(auth_client.app.state.store)
    password = secrets.token_urlsafe(18)
    admin = identity.create_platform_admin("root@platform.example.com", password)
    admin_token = identity.login("root@platform.example.com", password)["session_token"]
    return Tenants(
        identity=identity,
        admin_id=admin["user_id"],
        admin_token=admin_token,
        service_token=auth_client.service_token,
        first=build_tenant(identity, admin["user_id"], "acme"),
        second=build_tenant(identity, admin["user_id"], "globex"),
    )


@pytest.fixture
def registration():
    return {
        "contract_version": "live-contracts-v1",
        "request_id": str(uuid4()),
        "task_id": "synthetic-tool-v1",
        "configuration_digest": "a" * 64,
        "clock_ids": ["fixture-clock"],
        "resources": [
            {
                "resource_id": "fixture-worker",
                "service_id": "fixture-service",
                "resource_class": "cpu_sandbox",
            }
        ],
    }


@pytest.fixture
def live(client, registration):
    response = client.post("/v1/live/runs", json=registration)
    assert response.status_code == 201
    return response.json()["run_id"]
