"""Run analyses are reused until the data they read changes (`run_analysis_cache`, ADR 0018).

The `AnalysisCache` tests need no database. The API tests need PostgreSQL
(`AGENTWATCH_TEST_DATABASE_URL`); each test gets its own schema, and every run is synthetic.
"""

import threading
from collections import Counter
from concurrent.futures import Future
from uuid import uuid4

import psycopg
import pytest
from agentwatch_worker import run_analysis_cache
from agentwatch_worker.run_analysis_cache import AnalysisCache
from agentwatch_worker.run_analysis_store import RunAnalysisStore
from test_run_analysis_api import (
    PATHS,
    SLOW,
    get,
    queue_counters,
    record_run,
    registration,
)
from test_tenancy_live import RUNS, bearer


class Report:
    def __init__(self, marker, value):
        self.marker = marker
        self.value = value


def test_a_current_marker_reuses_the_entry_and_a_changed_one_recalculates():
    cache = AnalysisCache()
    marker = ["a"]
    calculations = []

    def calculate():
        calculations.append(marker[0])
        return Report(marker[0], len(calculations))

    first = cache.read("key", lambda: marker[0], calculate)
    assert cache.read("key", lambda: marker[0], calculate) is first
    marker[0] = "b"
    second = cache.read("key", lambda: marker[0], calculate)
    assert (first.value, second.value, calculations) == (1, 2, ["a", "b"])


def test_entries_are_bounded_and_the_least_recently_used_is_dropped():
    cache = AnalysisCache(max_entries=2)
    calculations = Counter()

    def read(key):
        def calculate():
            calculations[key] += 1
            return Report("m", key)

        return cache.read(key, lambda: "m", calculate)

    read("a"), read("b"), read("a"), read("c")
    assert len(cache) == 2
    read("a")
    read("b")
    # "b" was the least recently used when "c" arrived, so only it was calculated again.
    assert calculations == {"a": 1, "b": 2, "c": 1}
    with pytest.raises(ValueError):
        AnalysisCache(max_entries=0)


def test_a_failed_calculation_or_marker_read_is_not_stored_or_served_stale():
    cache = AnalysisCache()

    def fail():
        raise RuntimeError("database down")

    with pytest.raises(RuntimeError):
        cache.read("key", lambda: "m", fail)
    assert len(cache) == 0
    stored = cache.read("key", lambda: "m", lambda: Report("m", 1))
    with pytest.raises(RuntimeError):
        cache.read("key", fail, lambda: Report("m", 2))
    with pytest.raises(RuntimeError):
        cache.read("key", lambda: "changed", fail)
    assert cache.read("key", lambda: "m", fail) is stored


def test_identical_misses_at_the_same_time_share_one_calculation():
    cache = AnalysisCache()
    cache.read("key", lambda: "old", lambda: Report("old", 0))
    started, waiter_checked, release = threading.Event(), threading.Event(), threading.Event()
    calculations = []

    def calculate():
        calculations.append(1)
        started.set()
        assert release.wait(10)
        return Report("new", len(calculations))

    def waiter_marker():
        waiter_checked.set()
        return "new"

    results = {}
    owner = threading.Thread(
        target=lambda: results.update(owner=cache.read("key", lambda: "new", calculate))
    )
    owner.start()
    assert started.wait(10)
    waiter = threading.Thread(
        target=lambda: results.update(waiter=cache.read("key", waiter_marker, calculate))
    )
    waiter.start()
    assert waiter_checked.wait(10)
    release.set()
    owner.join(10)
    waiter.join(10)
    # The waiter found the old entry stale while the owner was still calculating, so it either
    # waited for that calculation or found its stored result: never a second calculation.
    assert calculations == [1]
    assert results["waiter"] is results["owner"]


def test_a_waiter_recalculates_when_the_scope_changed_after_the_shared_calculation_began(
    monkeypatch,
):
    # The owner's report was read in a snapshot taken before the waiter asked; a run that ended
    # in between makes it stale for the waiter, which must not be served it.
    waiting = threading.Event()

    class SignallingFuture(Future):
        def result(self, timeout=None):
            waiting.set()  # only a waiter asks a pending calculation for its result
            return super().result(timeout)

    monkeypatch.setattr(run_analysis_cache, "Future", SignallingFuture)
    cache = AnalysisCache()
    marker = ["v1"]
    started, release = threading.Event(), threading.Event()
    calculations = []

    def calculate():
        snapshot = marker[0]
        calculations.append(snapshot)
        if len(calculations) == 1:
            started.set()
            assert release.wait(10)
        return Report(snapshot, len(calculations))

    results = {}
    owner = threading.Thread(
        target=lambda: results.update(owner=cache.read("key", lambda: marker[0], calculate))
    )
    owner.start()
    assert started.wait(10)
    marker[0] = "v2"  # a run ends after the owner's snapshot was taken
    waiter = threading.Thread(
        target=lambda: results.update(waiter=cache.read("key", lambda: marker[0], calculate))
    )
    waiter.start()
    assert waiting.wait(10)  # the waiter is blocked on the owner's calculation
    release.set()
    owner.join(10)
    waiter.join(10)
    assert results["owner"].marker == "v1"
    assert results["waiter"].marker == "v2"
    assert calculations == ["v1", "v2"]
    # The newer report replaced the older one.
    assert cache.read("key", lambda: "v2", calculate) is results["waiter"]


def test_a_waiter_receives_the_owner_error_and_nothing_is_stored():
    cache = AnalysisCache()
    cache.read("key", lambda: "old", lambda: Report("old", 0))
    started, waiter_checked, release = threading.Event(), threading.Event(), threading.Event()

    def calculate():
        started.set()
        assert release.wait(10)
        raise RuntimeError("statement timeout")

    errors = []

    def read(marker):
        try:
            cache.read("key", marker, calculate)
        except RuntimeError as error:
            errors.append(str(error))

    def waiter_marker():
        waiter_checked.set()
        return "new"

    owner = threading.Thread(target=read, args=(lambda: "new",))
    owner.start()
    assert started.wait(10)
    waiter = threading.Thread(target=read, args=(waiter_marker,))
    waiter.start()
    assert waiter_checked.wait(10)
    release.set()
    owner.join(10)
    waiter.join(10)
    assert errors == ["statement timeout", "statement timeout"]
    assert cache.read("key", lambda: "new", lambda: Report("new", 1)).value == 1


@pytest.fixture
def calculations(monkeypatch):
    """Count the store's calculations; a reused report is served without one."""
    counts = Counter()
    for name in ("slow_runs", "paths"):
        original = getattr(RunAnalysisStore, name)

        def counted(self, *args, _original=original, _name=name, **kwargs):
            counts[_name] += 1
            return _original(self, *args, **kwargs)

        monkeypatch.setattr(RunAnalysisStore, name, counted)
    return counts


def change_state(client, token, run_id, state, expected_revision):
    change = {
        "change_id": str(uuid4()),
        "state": state,
        "expected_revision": expected_revision,
        "reason": "Fixture failure" if state == "failed" else None,
    }
    response = client.post(f"{RUNS}/{run_id}/state", json=change, headers=bearer(token))
    assert response.status_code == 200, response.text


def post_records(client, token, run_id, records):
    response = client.post(
        f"{RUNS}/{run_id}/records", json={"records": records}, headers=bearer(token)
    )
    assert response.status_code == 200, response.text
    return response.json()


def execute(client, statement, params):
    with client.app.state.store.connect() as conn:
        conn.execute(statement, params)


def test_a_repeat_read_with_no_change_reuses_the_report(auth_client, tenants, calculations):
    token = tenants.first.member_token
    record_run(auth_client, token, "fix-a")
    record_run(auth_client, token, "fix-a", state="failed")

    slow = get(auth_client, SLOW, token)
    paths = get(auth_client, PATHS, token, task="fix-a")
    assert slow["computed_at"] is not None and paths["computed_at"] is not None
    assert get(auth_client, SLOW, token) == slow
    assert get(auth_client, PATHS, token, task="fix-a") == paths
    assert calculations == {"slow_runs": 1, "paths": 1}
    # Other parameters are other reports.
    get(auth_client, PATHS, token, task="fix-a", model_server="vllm")
    get(auth_client, PATHS, token)
    assert calculations["paths"] == 3


def test_a_new_ended_run_recalculates(auth_client, tenants, calculations):
    token = tenants.first.member_token
    record_run(auth_client, token, "fix-a")
    assert get(auth_client, SLOW, token)["analysed_runs"] == 1
    assert get(auth_client, PATHS, token)["tasks"][0]["passed"] == 1

    record_run(auth_client, token, "fix-a")

    assert get(auth_client, SLOW, token)["analysed_runs"] == 2
    assert get(auth_client, PATHS, token)["tasks"][0]["passed"] == 2
    assert calculations == {"slow_runs": 2, "paths": 2}


def test_runs_that_have_not_ended_change_nothing_until_their_state_does(
    auth_client, tenants, calculations
):
    token = tenants.first.member_token
    record_run(auth_client, token, "fix-a")
    before = get(auth_client, SLOW, token)
    response = auth_client.post(RUNS, json=registration("fix-a"), headers=bearer(token))
    run_id = response.json()["run_id"]
    change_state(auth_client, token, run_id, "running", 0)
    post_records(auth_client, token, run_id, queue_counters(1.0, 4.0)(run_id, "fix-a"))
    # Registered, running and recording: the analyses read only ended runs.
    assert get(auth_client, SLOW, token) == before
    assert calculations["slow_runs"] == 1

    change_state(auth_client, token, run_id, "failed", 1)

    after = get(auth_client, SLOW, token)
    assert after["analysed_runs"] == 2
    assert after["computed_at"] >= before["computed_at"]
    assert calculations["slow_runs"] == 2


def test_late_records_for_an_ended_run_recalculate_and_a_retry_does_not(
    auth_client, tenants, calculations
):
    token = tenants.first.member_token
    run_id = record_run(auth_client, token, "fix-a", state="failed")
    get(auth_client, SLOW, token)
    late = queue_counters(1.0, 4.0)(run_id, "fix-a")

    assert post_records(auth_client, token, run_id, late)["added"] == 4
    get(auth_client, SLOW, token)
    assert calculations["slow_runs"] == 2

    # A producer retrying the same batch adds nothing, so the report is reused.
    assert post_records(auth_client, token, run_id, late)["added"] == 0
    get(auth_client, SLOW, token)
    assert calculations["slow_runs"] == 2


def test_a_foreign_key_lock_on_an_ended_run_does_not_recalculate(
    auth_client, tenants, calculations
):
    # A row in another table that references live_runs (such as a per-run total kept at
    # ingestion) makes PostgreSQL take this key-share lock on the run's row. The lock rewrites
    # no row and leaves its xmin alone, so the change marker, and with it the kept report, stays.
    token = tenants.first.member_token
    run_id = record_run(auth_client, token, "fix-a")
    before = get(auth_client, SLOW, token)

    with auth_client.app.state.store.connect() as conn:
        locked = conn.execute(
            "SELECT run_id FROM live_runs WHERE run_id=%s FOR KEY SHARE", (run_id,)
        ).fetchone()
        assert locked is not None
        # Read again while the lock is held, as during an ingesting transaction, and after.
        assert get(auth_client, SLOW, token) == before

    assert get(auth_client, SLOW, token) == before
    assert calculations["slow_runs"] == 1


def test_moving_a_run_to_another_enterprise_recalculates_both(auth_client, tenants, calculations):
    first, second = tenants.first, tenants.second
    run_id = record_run(auth_client, first.member_token, "fix-a")
    admin = tenants.admin_token
    assert get(auth_client, SLOW, first.member_token)["analysed_runs"] == 1
    assert get(auth_client, SLOW, second.member_token)["analysed_runs"] == 0
    assert get(auth_client, SLOW, admin)["analysed_runs"] == 1

    # No API moves a run between enterprises; this is the write a move made by hand in SQL makes.
    execute(
        auth_client,
        "UPDATE live_runs SET enterprise_id=%s WHERE run_id=%s",
        (second.enterprise_id, run_id),
    )

    assert get(auth_client, SLOW, first.member_token)["analysed_runs"] == 0
    assert get(auth_client, SLOW, second.member_token)["analysed_runs"] == 1
    # Every enterprise's runs are the same runs, but the rewritten row is a change too.
    assert get(auth_client, SLOW, admin)["analysed_runs"] == 1
    assert calculations["slow_runs"] == 6


def test_a_policy_link_added_to_an_ended_run_recalculates(auth_client, tenants, calculations):
    token = tenants.first.member_token
    run_id = record_run(auth_client, token, "fix-a")
    before = get(auth_client, SLOW, token)
    assert [group["limit_setting"] for group in before["small_groups"]] == ["No limit set"]

    # `PolicyStore.link_active_runs` can link a run whose end commits at the same time.
    with auth_client.app.state.store.connect() as conn:
        target = conn.execute(
            "SELECT target FROM live_run_policy_links WHERE run_id=%s", (run_id,)
        ).fetchone()["target"]
        conn.execute(
            "INSERT INTO live_run_policy_links(run_id,target,version) VALUES (%s,%s,1)",
            (run_id, target),
        )

    after = get(auth_client, SLOW, token)
    assert [group["limit_setting"] for group in after["small_groups"]] == [
        "Limit changed while the run was open"
    ]
    assert calculations["slow_runs"] == 2


def test_each_resolved_scope_has_its_own_report(auth_client, tenants, calculations):
    first, second, admin = tenants.first, tenants.second, tenants.admin_token
    record_run(auth_client, first.member_token, "fix-a")
    forged = {"enterprise": str(first.enterprise_id)}

    assert get(auth_client, SLOW, first.member_token)["analysed_runs"] == 1
    # Another enterprise never gets the first one's report, whatever `enterprise` says.
    assert get(auth_client, SLOW, second.member_token, **forged)["analysed_runs"] == 0
    assert get(auth_client, SLOW, second.key_token)["analysed_runs"] == 0
    assert get(auth_client, PATHS, second.member_token, **forged)["tasks"] == []
    assert calculations == {"slow_runs": 2, "paths": 1}
    # The same resolved scope is the same report: the first enterprise's key, and an admin
    # choosing that enterprise, read exactly what its member reads.
    assert get(auth_client, SLOW, first.key_token)["analysed_runs"] == 1
    assert get(auth_client, SLOW, admin, **forged)["analysed_runs"] == 1
    assert calculations["slow_runs"] == 2
    assert get(auth_client, SLOW, admin)["analysed_runs"] == 1
    assert get(auth_client, SLOW, admin, enterprise="unassigned")["analysed_runs"] == 0
    assert calculations["slow_runs"] == 4

    # A change in the second enterprise recalculates its report and every enterprise's, and
    # leaves the first's and the unassigned report in place.
    record_run(auth_client, second.member_token, "fix-b")
    assert get(auth_client, SLOW, second.member_token)["analysed_runs"] == 1
    assert get(auth_client, SLOW, admin)["analysed_runs"] == 2
    assert calculations["slow_runs"] == 6
    assert get(auth_client, SLOW, first.member_token)["analysed_runs"] == 1
    assert get(auth_client, SLOW, admin, enterprise="unassigned")["analysed_runs"] == 0
    assert calculations["slow_runs"] == 6


def test_a_failed_calculation_is_not_stored(auth_client, tenants, calculations, monkeypatch):
    token = tenants.first.member_token
    record_run(auth_client, token, "fix-a")
    counted = RunAnalysisStore.slow_runs
    failures = []

    def fails_once(self, scope):
        if not failures:
            failures.append(scope)
            raise psycopg.OperationalError("statement timeout")
        return counted(self, scope)

    monkeypatch.setattr(RunAnalysisStore, "slow_runs", fails_once)
    assert auth_client.get(SLOW, headers=bearer(token)).status_code == 503
    assert len(auth_client.app.state.analysis_cache) == 0
    assert get(auth_client, SLOW, token)["analysed_runs"] == 1
    assert calculations["slow_runs"] == 1


def test_a_failed_marker_read_fails_the_request_instead_of_serving_the_report(
    auth_client, tenants, calculations, monkeypatch
):
    token = tenants.first.member_token
    record_run(auth_client, token, "fix-a")
    get(auth_client, SLOW, token)

    def unavailable(self, scope):
        raise psycopg.OperationalError("connection refused")

    with monkeypatch.context() as patch:
        patch.setattr(RunAnalysisStore, "change_marker", unavailable)
        assert auth_client.get(SLOW, headers=bearer(token)).status_code == 503
    assert get(auth_client, SLOW, token)["analysed_runs"] == 1
    assert calculations["slow_runs"] == 1


def test_the_worker_keeps_a_bounded_number_of_reports(auth_client, tenants, calculations):
    token = tenants.first.member_token
    record_run(auth_client, token, "fix-a")
    auth_client.app.state.analysis_cache = AnalysisCache(max_entries=2)

    get(auth_client, SLOW, token)
    get(auth_client, PATHS, token)
    get(auth_client, PATHS, token, task="fix-a")
    assert len(auth_client.app.state.analysis_cache) == 2
    get(auth_client, PATHS, token, task="fix-a")
    assert calculations == {"slow_runs": 1, "paths": 2}
    # The slow-run report was the least recently used, so it was dropped and is recalculated.
    get(auth_client, SLOW, token)
    assert calculations == {"slow_runs": 2, "paths": 2}
