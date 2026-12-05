"""Versioned concurrency policy storage against isolated PostgreSQL schemas."""

import threading
from importlib.resources import files
from uuid import UUID, uuid4

import psycopg
import pytest
from agentwatch_sdk.live import RunChange, RunCreate
from agentwatch_sdk.policy import RUNNER_SERVICE_ID, PolicyChange
from agentwatch_worker.auth import Scope
from agentwatch_worker.live_store import LiveStore, MissingRunError
from agentwatch_worker.policy_store import (
    InvalidRestoreError,
    PolicyStore,
    UnsupportedTargetError,
)
from agentwatch_worker.store import ConflictError, RunStore
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

TARGET = "coding-agent"


def change(expected_version, action="set", **fields):
    payload = {
        "request_id": str(uuid4()),
        "expected_version": expected_version,
        "action": action,
        "operator": "fixture-operator",
        "reason": "fixture policy change",
    } | fields
    return PolicyChange.model_validate(payload)


def run_registration(service_id):
    return {
        "contract_version": "live-contracts-v1",
        "request_id": str(uuid4()),
        "task_id": "policy-fixture",
        "configuration_digest": "a" * 64,
        "clock_ids": ["fixture-clock"],
        "resources": [
            {
                "resource_id": "fixture-resource",
                "service_id": service_id,
                "resource_class": "cpu_sandbox",
            }
        ],
    }


def create_run(client, service_id=RUNNER_SERVICE_ID):
    response = client.post("/v1/live/runs", json=run_registration(service_id))
    assert response.status_code == 201
    return UUID(response.json()["run_id"])


def link_count(client):
    with client.app.state.store.connect() as conn:
        return conn.execute("SELECT count(*) AS n FROM live_run_policy_links").fetchone()["n"]


@pytest.fixture
def policies(client):
    return PolicyStore(client.app.state.store)


def test_active_defaults_to_baseline(policies):
    active = policies.active(TARGET)
    assert active["version"] == 0
    assert active["limits"] == {}
    assert active["action"] == "baseline"
    assert active["operator"] is None and active["request_id"] is None
    assert active["controlled_services"]["test_jobs"]["service_id"] == RUNNER_SERVICE_ID
    assert active["enforcement_scope"] == "runner_process"


def test_set_creates_next_version(policies):
    result = policies.change(TARGET, change(0, limits={"inference_requests": 2}))
    assert result["created"] is True
    assert result["policy"]["version"] == 1
    assert result["policy"]["limits"] == {"inference_requests": 2}
    assert result["policy"]["operator"] == "fixture-operator"
    assert result["policy"]["created_at"] is not None
    assert policies.active(TARGET) == result["policy"]


def test_stale_expected_version_conflicts(policies):
    policies.change(TARGET, change(0, limits={"test_jobs": 1}))
    with pytest.raises(ConflictError):
        policies.change(TARGET, change(0, limits={"test_jobs": 2}))
    page = policies.history(TARGET, None, 50)
    assert [v["version"] for v in page["versions"]] == [1, 0]
    assert page["next_before"] is None


def test_retry_is_idempotent(policies):
    first = change(0, limits={"test_jobs": 3})
    created = policies.change(TARGET, first)
    # A later version must not turn a faithful retry of an older request into a conflict.
    policies.change(TARGET, change(1, action="disable"))
    retried = policies.change(TARGET, first)
    assert retried == {"created": False, "policy": created["policy"]}
    altered = first.model_copy(update={"reason": "different reason"})
    with pytest.raises(ConflictError):
        policies.change(TARGET, altered)
    assert [v["version"] for v in policies.history(TARGET, None, 50)["versions"]] == [2, 1, 0]


def test_disable_and_restore(policies):
    policies.change(TARGET, change(0, limits={"test_jobs": 1}))
    disabled = policies.change(TARGET, change(1, action="disable"))["policy"]
    assert disabled["limits"] == {} and disabled["action"] == "disable"
    restored = policies.change(TARGET, change(2, action="restore", restored_from=1))["policy"]
    assert restored["limits"] == {"test_jobs": 1}
    assert restored["restored_from"] == 1
    baseline = policies.change(TARGET, change(3, action="restore", restored_from=0))["policy"]
    assert baseline["limits"] == {} and baseline["restored_from"] == 0
    assert baseline["version"] == 4


def inference_service(policy):
    return policy["controlled_services"]["inference_requests"]["service_id"]


def test_each_version_records_the_inference_service_it_limits(policies):
    assert inference_service(policies.active(TARGET)) == "ollama"  # the baseline's default
    vllm = change(0, limits={"inference_requests": 1}, inference_service="vllm")
    assert inference_service(policies.change(TARGET, vllm)["policy"]) == "vllm"
    # A set that names no service keeps the active one, so a test-job change made by an older
    # client never moves the inference limit to another server.
    kept = policies.change(TARGET, change(1, limits={"inference_requests": 2, "test_jobs": 1}))
    assert inference_service(kept["policy"]) == "vllm"
    assert inference_service(policies.change(TARGET, change(2, action="disable"))["policy"]) == (
        "vllm"
    )
    ollama = change(3, limits={"inference_requests": 4}, inference_service="ollama")
    assert inference_service(policies.change(TARGET, ollama)["policy"]) == "ollama"
    # Restore applies the restored limits to the service they were set for.
    restored = policies.change(TARGET, change(4, action="restore", restored_from=1))["policy"]
    assert restored["limits"] == {"inference_requests": 1}
    assert inference_service(restored) == "vllm"
    baseline = policies.change(TARGET, change(5, action="restore", restored_from=0))["policy"]
    assert inference_service(baseline) == "ollama"
    # Only the inference service varies; the test-job control always names the runner.
    for version in policies.history(TARGET, None, 50)["versions"]:
        assert version["controlled_services"]["test_jobs"]["service_id"] == RUNNER_SERVICE_ID
        assert version["controlled_services"]["inference_requests"]["resource_class"] == (
            "inference"
        )


def test_retry_matches_on_the_inference_service(policies):
    first = change(0, limits={"inference_requests": 1}, inference_service="vllm")
    created = policies.change(TARGET, first)
    assert policies.change(TARGET, first) == {"created": False, "policy": created["policy"]}
    with pytest.raises(ConflictError):
        policies.change(TARGET, first.model_copy(update={"inference_service": "ollama"}))


def test_a_request_stored_before_the_service_field_still_retries(client, policies):
    # Requests recorded before this field existed have no inference_service key. A faithful
    # retry from such a client sends the same body, which must still match.
    old = change(0, limits={"test_jobs": 3})
    created = policies.change(TARGET, old)
    with client.app.state.store.connect() as conn:
        stored = conn.execute(
            "SELECT request FROM concurrency_policy_versions WHERE request_id=%s",
            (old.request_id,),
        ).fetchone()["request"]
    assert "inference_service" not in stored
    assert policies.change(TARGET, old) == {"created": False, "policy": created["policy"]}


def test_restore_missing_version_rejected(policies):
    policies.change(TARGET, change(0, limits={"test_jobs": 1}))
    with pytest.raises(InvalidRestoreError):
        policies.change(TARGET, change(1, action="restore", restored_from=7))
    assert policies.active(TARGET)["version"] == 1
    assert len(policies.history(TARGET, None, 50)["versions"]) == 2


def test_unsupported_target(policies):
    with pytest.raises(UnsupportedTargetError):
        policies.active("cpu-demo")
    with pytest.raises(UnsupportedTargetError):
        policies.change("cpu-demo", change(0, limits={"test_jobs": 1}))
    with pytest.raises(UnsupportedTargetError):
        policies.history("cpu-demo", None, 50)


def test_history_pages_newest_first_with_baseline_last(policies):
    for version in range(3):
        policies.change(TARGET, change(version, limits={"test_jobs": version + 1}))
    first = policies.history(TARGET, None, 2)
    assert [v["version"] for v in first["versions"]] == [3, 2]
    assert first["next_before"] == 2
    second = policies.history(TARGET, first["next_before"], 2)
    assert [v["version"] for v in second["versions"]] == [1, 0]
    assert second["versions"][-1]["action"] == "baseline"
    assert second["next_before"] is None
    assert policies.history(TARGET, 0, 2) == {"versions": [], "next_before": None}


def test_concurrent_writers_one_wins(policies):
    barrier = threading.Barrier(2)
    outcomes = []

    def write(limit):
        barrier.wait()
        try:
            outcomes.append(
                policies.change(TARGET, change(0, limits={"test_jobs": limit}))["created"]
            )
        except ConflictError:
            outcomes.append("conflict")

    threads = [threading.Thread(target=write, args=(limit,)) for limit in (1, 2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes, key=str) == [True, "conflict"]
    assert [v["version"] for v in policies.history(TARGET, None, 50)["versions"]] == [1, 0]


def test_new_version_links_only_active_agent_runs(client, policies):
    agent = create_run(client)
    other = create_run(client, service_id="fixture-service")
    finished = create_run(client)
    with client.app.state.store.connect() as conn:
        conn.execute("UPDATE live_runs SET state='completed' WHERE run_id=%s", (finished,))
    policies.change(TARGET, change(0, limits={"inference_requests": 1}))

    agent_policy = policies.run_policy(agent, Scope("all"))
    assert agent_policy["applicable"] is True
    assert agent_policy["target"] == TARGET
    assert [v["version"] for v in agent_policy["versions"]] == [0, 1]
    assert agent_policy["versions"][1]["limits"] == {"inference_requests": 1}
    assert policies.run_policy(other, Scope("all")) == {
        "run_id": str(other),
        "target": TARGET,
        "applicable": False,
        "versions": [],
    }
    assert [v["version"] for v in policies.run_policy(finished, Scope("all"))["versions"]] == [0]
    with pytest.raises(MissingRunError):
        policies.run_policy(uuid4(), Scope("all"))


def test_link_new_run_records_active_version(client, policies):
    agent = create_run(client)
    other = create_run(client, service_id="fixture-service")
    store = client.app.state.store
    with store.connect() as conn:
        PolicyStore.link_new_run(conn, agent, run_registration(RUNNER_SERVICE_ID))
        PolicyStore.link_new_run(conn, other, run_registration("fixture-service"))
    baseline = policies.run_policy(agent, Scope("all"))["versions"]
    assert [v["version"] for v in baseline] == [0]
    assert baseline[0]["action"] == "baseline"
    assert policies.run_policy(other, Scope("all"))["versions"] == []
    policies.change(TARGET, change(0, limits={"test_jobs": 2}))
    assert [v["version"] for v in policies.run_policy(agent, Scope("all"))["versions"]] == [0, 1]


def test_runs_record_version_active_at_registration(client, policies):
    run_a = create_run(client)
    policies.change(TARGET, change(0, limits={"test_jobs": 1}))
    run_b = create_run(client)
    assert [v["version"] for v in policies.run_policy(run_a, Scope("all"))["versions"]] == [0, 1]
    assert [v["version"] for v in policies.run_policy(run_b, Scope("all"))["versions"]] == [1]


def test_terminal_runs_not_linked_to_later_versions(client, policies):
    run_id = create_run(client)
    live = LiveStore(client.app.state.store)
    for revision, state in enumerate(("running", "completed")):
        live.change(
            run_id,
            RunChange.model_validate(
                {
                    "change_id": str(uuid4()),
                    "expected_revision": revision,
                    "state": state,
                    "reason": None,
                }
            ),
            Scope("all"),
        )
    policies.change(TARGET, change(0, limits={"test_jobs": 1}))
    assert [v["version"] for v in policies.run_policy(run_id, Scope("all"))["versions"]] == [0]


def test_non_agent_runs_not_applicable(client, policies):
    other = create_run(client, service_id="fixture-service")
    policies.change(TARGET, change(0, limits={"test_jobs": 1}))
    assert policies.run_policy(other, Scope("all")) == {
        "run_id": str(other),
        "target": TARGET,
        "applicable": False,
        "versions": [],
    }
    assert link_count(client) == 0


def test_retried_registration_does_not_duplicate_links(client):
    registration = run_registration(RUNNER_SERVICE_ID)
    first = client.post("/v1/live/runs", json=registration)
    second = client.post("/v1/live/runs", json=registration)
    assert first.status_code == 201
    assert second.json()["run_id"] == first.json()["run_id"]
    assert link_count(client) == 1


def test_run_policy_unknown_run(policies):
    with pytest.raises(MissingRunError):
        policies.run_policy(uuid4(), Scope("all"))


def test_run_policy_missing_stored_version_is_integrity_error(client, policies):
    run_id = create_run(client)
    with client.app.state.store.connect() as conn:
        conn.execute("INSERT INTO live_run_policy_links VALUES (%s,%s,%s)", (run_id, TARGET, 7))
    with pytest.raises(RuntimeError, match="missing policy version"):
        policies.run_policy(run_id, Scope("all"))


def test_failed_change_rolls_back(client, policies, monkeypatch):
    create_run(client)
    links_before = link_count(client)
    original = PolicyStore.link_active_runs

    def link_then_fail(conn, target, version):
        original(conn, target, version)
        raise RuntimeError("injected failure after version insert")

    monkeypatch.setattr(PolicyStore, "link_active_runs", staticmethod(link_then_fail))
    with pytest.raises(RuntimeError):
        policies.change(TARGET, change(0, limits={"test_jobs": 1}))
    assert policies.active(TARGET)["version"] == 0
    assert link_count(client) == links_before


@pytest.mark.parametrize(
    ("action", "restored_from"), [("restore", None), ("set", 0), ("disable", 0)]
)
def test_restored_from_required_exactly_for_restore(client, action, restored_from):
    store = client.app.state.store
    with pytest.raises(psycopg.errors.CheckViolation), store.connect() as conn:
        conn.execute(
            "INSERT INTO concurrency_policy_versions(target,version,action,limits,"
            "restored_from,operator,reason,request_id,request,controlled_services,"
            "enforcement_scope) VALUES (%s,1,%s,'{}',%s,'op','reason',%s,'{}','{}',"
            "'runner_process')",
            (TARGET, action, restored_from, uuid4()),
        )


def test_migration_upgrades_populated_0003_schema(client):
    schema = "aw_upgrade_" + uuid4().hex
    dsn = client.app.state.store.dsn
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    upgraded = RunStore(make_conninfo(dsn, options=f"-csearch_path={schema}"))
    legacy = [
        "0001_run_history.sql",
        "0002_live_lifecycle.sql",
        "0003_remove_duplicate_live_step_index.sql",
    ]
    try:
        with upgraded.connect() as conn:
            conn.execute("CREATE TABLE schema_migrations(version TEXT PRIMARY KEY)")
            for name in legacy:
                conn.execute(
                    files("agentwatch_worker").joinpath("migrations", name).read_text(),
                    prepare=False,
                )
                conn.execute("INSERT INTO schema_migrations VALUES (%s)", (name,))
            # Seed a pre-policy run directly: LiveStore.create now needs the policy tables.
            registration = RunCreate.model_validate(run_registration(RUNNER_SERVICE_ID))
            legacy_run_id = uuid4()
            conn.execute(
                "INSERT INTO live_runs(run_id,request_id,registration) VALUES (%s,%s,%s)",
                (
                    legacy_run_id,
                    registration.request_id,
                    Jsonb(registration.model_dump(mode="json")),
                ),
            )
        run = {"run_id": str(legacy_run_id)}
        upgraded.migrate()
        assert LiveStore(upgraded).get(UUID(run["run_id"]), scope=Scope("all"))["state"] == "queued"
        upgraded_policies = PolicyStore(upgraded)
        assert upgraded_policies.active(TARGET)["version"] == 0
        legacy_policy = upgraded_policies.run_policy(legacy_run_id, Scope("all"))
        assert legacy_policy["applicable"] is True
        assert legacy_policy["versions"] == []
        # The still-queued legacy run is linked to later changes like any open agent run.
        upgraded_policies.change(TARGET, change(0, limits={"test_jobs": 1}))
        linked = upgraded_policies.run_policy(legacy_run_id, Scope("all"))["versions"]
        assert [version["version"] for version in linked] == [1]
    finally:
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
