"""Live runs are isolated per enterprise: a run outside the caller's scope looks nonexistent."""

from uuid import UUID, uuid4

import pytest
from agentwatch_worker.auth import Scope
from agentwatch_worker.live_store import (
    NIL_ENTERPRISE_ID,
    REGISTRATION_LOOKUP_SQL,
    LiveStore,
    MissingRunError,
)
from psycopg.types.json import Jsonb
from test_live_api import event, sample

RUNS = "/v1/live/runs"


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def create(client, token, registration, **changes):
    response = client.post(RUNS, json=registration | changes, headers=bearer(token))
    assert response.status_code in (200, 201), response.text
    return response.json()


def new_run(client, token, registration):
    return create(client, token, registration, request_id=str(uuid4()))["run_id"]


def ingest(client, token, run_id, *records):
    return client.post(
        f"{RUNS}/{run_id}/records", json={"records": list(records)}, headers=bearer(token)
    )


def get_run(client, token, run_id):
    return client.get(f"{RUNS}/{run_id}", headers=bearer(token))


def list_ids(client, token, **params):
    response = client.get(RUNS, params=params, headers=bearer(token))
    assert response.status_code == 200, response.text
    return {run["run_id"] for run in response.json()["runs"]}


def test_same_request_id_in_two_enterprises_makes_two_runs(auth_client, tenants, registration):
    first = create(auth_client, tenants.first.member_token, registration)
    second = create(auth_client, tenants.second.member_token, registration)

    assert first["created"] is True
    assert second["created"] is True
    assert first["run_id"] != second["run_id"]
    assert list_ids(auth_client, tenants.first.member_token) == {first["run_id"]}
    assert list_ids(auth_client, tenants.second.member_token) == {second["run_id"]}


def test_replay_inside_one_enterprise_is_idempotent_and_conflicts_on_change(
    auth_client, tenants, registration
):
    token = tenants.first.member_token
    first = create(auth_client, token, registration)
    replay = auth_client.post(RUNS, json=registration, headers=bearer(token))

    assert replay.status_code == 200
    assert replay.json() == {"run_id": first["run_id"], "created": False}
    changed = auth_client.post(
        RUNS, json=registration | {"task_id": "other-task"}, headers=bearer(token)
    )
    assert changed.status_code == 409


def test_unassigned_and_enterprise_requests_with_one_request_id_stay_separate(
    auth_client, tenants, registration
):
    service = create(auth_client, tenants.service_token, registration)
    member = create(auth_client, tenants.first.member_token, registration)
    service_replay = create(auth_client, tenants.service_token, registration)

    assert service["created"] is True
    assert member["created"] is True
    assert member["run_id"] != service["run_id"]
    assert service_replay == {"run_id": service["run_id"], "created": False}


def test_other_enterprise_run_looks_missing_everywhere(auth_client, tenants, registration):
    run_id = new_run(auth_client, tenants.first.member_token, registration)
    state = {"change_id": str(uuid4()), "state": "running", "expected_revision": 0, "reason": None}
    wrong_filter = {"enterprise": str(tenants.second.enterprise_id)}

    def reads(target, token, params):
        return [
            auth_client.get(f"{RUNS}/{target}", params=params, headers=bearer(token)),
            auth_client.get(
                f"{RUNS}/{target}", params=params | {"after": 0, "limit": 5}, headers=bearer(token)
            ),
        ]

    def writes(target, token):
        return [
            ingest(auth_client, token, target, event(target)),
            auth_client.post(f"{RUNS}/{target}/state", json=state, headers=bearer(token)),
        ]

    cases = [
        (tenants.second.member_token, {}, True),
        (tenants.second.key_token, {}, True),
        # A platform admin narrowed to the wrong enterprise sees the run as missing too.
        (tenants.admin_token, wrong_filter, False),
    ]
    for token, params, can_write in cases:
        foreign = reads(run_id, token, params)
        absent = reads(str(uuid4()), token, params)
        if can_write:
            foreign += writes(run_id, token)
            absent += writes(str(uuid4()), token)
        for seen, expected in zip(foreign, absent, strict=True):
            assert expected.status_code == 404
            assert seen.status_code == expected.status_code
            assert seen.content == expected.content
    # Nothing was written through the foreign calls.
    own = get_run(auth_client, tenants.first.member_token, run_id).json()
    assert own["records"] == []
    assert own["revision"] == 0


def test_other_enterprise_key_cannot_reach_a_run(auth_client, tenants, registration):
    run_id = new_run(auth_client, tenants.first.member_token, registration)
    key = tenants.second.key_token

    assert get_run(auth_client, key, run_id).status_code == 404
    assert ingest(auth_client, key, run_id, event(run_id)).status_code == 404


def test_list_runs_only_shows_own_runs(auth_client, tenants, registration):
    own = new_run(auth_client, tenants.first.member_token, registration)
    foreign = new_run(auth_client, tenants.second.member_token, registration)

    assert list_ids(auth_client, tenants.first.member_token) == {own}
    assert list_ids(auth_client, tenants.second.member_token) == {foreign}


def test_member_cannot_widen_scope_with_the_enterprise_filter(auth_client, tenants, registration):
    own = new_run(auth_client, tenants.first.member_token, registration)
    foreign = new_run(auth_client, tenants.second.member_token, registration)

    token = tenants.first.member_token
    assert list_ids(auth_client, token, enterprise=str(tenants.second.enterprise_id)) == {own}
    assert list_ids(auth_client, token, enterprise="unassigned") == {own}
    assert foreign not in list_ids(auth_client, token, enterprise="anything")
    other = get_run(auth_client, token, foreign)
    assert other.status_code == 404


def test_list_pagination_never_crosses_enterprises_or_skips_own_runs(
    auth_client, tenants, registration
):
    owned = {tenants.first.member_token: [], tenants.second.member_token: []}
    for _ in range(4):
        for token, runs in owned.items():
            runs.append(new_run(auth_client, token, registration))

    for token, expected in owned.items():
        seen = []
        cursor = None
        for _ in range(10):
            params = {"limit": 2} | ({"before": cursor} if cursor else {})
            page = auth_client.get(RUNS, params=params, headers=bearer(token)).json()
            seen.extend(run["run_id"] for run in page["runs"])
            cursor = page["next_cursor"]
            if cursor is None:
                break
        assert cursor is None
        assert seen == list(reversed(expected))


def test_sdk_key_records_under_its_enterprise_and_member_sees_it(
    auth_client, tenants, registration
):
    run_id = new_run(auth_client, tenants.first.key_token, registration)
    assert ingest(auth_client, tenants.first.key_token, run_id, event(run_id)).status_code == 200

    seen = get_run(auth_client, tenants.first.member_token, run_id)
    assert seen.status_code == 200
    assert len(seen.json()["records"]) == 1
    assert run_id in list_ids(auth_client, tenants.first.member_token)
    assert get_run(auth_client, tenants.second.member_token, run_id).status_code == 404


def test_platform_admin_lists_all_and_filters_by_enterprise_and_unassigned(
    auth_client, tenants, registration
):
    first = new_run(auth_client, tenants.first.member_token, registration)
    second = new_run(auth_client, tenants.second.key_token, registration)
    unassigned = new_run(auth_client, tenants.service_token, registration)
    admin = tenants.admin_token

    assert list_ids(auth_client, admin) == {first, second, unassigned}
    assert list_ids(auth_client, admin, enterprise=str(tenants.first.enterprise_id)) == {first}
    assert list_ids(auth_client, admin, enterprise=str(tenants.second.enterprise_id)) == {second}
    assert list_ids(auth_client, admin, enterprise="unassigned") == {unassigned}
    for run_id in (first, second, unassigned):
        assert get_run(auth_client, admin, run_id).status_code == 200


def test_platform_enterprise_filter_scopes_get_too(auth_client, tenants, registration):
    first = new_run(auth_client, tenants.first.member_token, registration)
    admin = tenants.admin_token

    wrong = auth_client.get(
        f"{RUNS}/{first}",
        params={"enterprise": str(tenants.second.enterprise_id)},
        headers=bearer(admin),
    )
    right = auth_client.get(
        f"{RUNS}/{first}",
        params={"enterprise": str(tenants.first.enterprise_id)},
        headers=bearer(admin),
    )

    assert wrong.status_code == 404
    assert right.status_code == 200


@pytest.mark.parametrize(
    "value",
    [
        "all",
        "not-a-uuid",
        "11111111111111111111111111111111",
        "Unassigned",
    ],
)
def test_bad_enterprise_filter_is_422_for_platform_reads(auth_client, tenants, value):
    for path in (RUNS, f"{RUNS}/{uuid4()}"):
        response = auth_client.get(
            path, params={"enterprise": value}, headers=bearer(tenants.admin_token)
        )
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid enterprise filter"}


def test_overlong_enterprise_filter_is_422(auth_client, tenants):
    # The bound rejects braces/urn forms before they reach the scope parser.
    value = "{11111111-1111-1111-1111-111111111111}"
    response = auth_client.get(
        RUNS, params={"enterprise": value}, headers=bearer(tenants.admin_token)
    )
    assert response.status_code == 422


def test_service_registered_runs_are_unassigned_and_hidden_from_enterprises(
    auth_client, tenants, registration
):
    run_id = new_run(auth_client, tenants.service_token, registration)

    for tenant in (tenants.first, tenants.second):
        assert run_id not in list_ids(auth_client, tenant.member_token)
        assert get_run(auth_client, tenant.member_token, run_id).status_code == 404
        assert get_run(auth_client, tenant.key_token, run_id).status_code == 404
        assert ingest(auth_client, tenant.key_token, run_id, event(run_id)).status_code == 404
    assert get_run(auth_client, tenants.service_token, run_id).status_code == 200
    assert list_ids(auth_client, tenants.service_token, enterprise="unassigned") == {run_id}


def test_service_principal_can_write_to_any_run(auth_client, tenants, registration):
    run_id = new_run(auth_client, tenants.first.member_token, registration)

    assert ingest(auth_client, tenants.service_token, run_id, event(run_id)).status_code == 200
    assert len(get_run(auth_client, tenants.first.member_token, run_id).json()["records"]) == 1


def test_suspension_blocks_in_flight_run_without_altering_evidence(
    auth_client, tenants, registration
):
    token = tenants.first.key_token
    run_id = new_run(auth_client, token, registration)
    assert ingest(auth_client, token, run_id, event(run_id)).status_code == 200
    before = get_run(auth_client, tenants.admin_token, run_id).json()

    tenants.identity.set_enterprise_status(
        tenants.admin_id, tenants.first.enterprise_id, "suspended"
    )
    blocked = ingest(auth_client, token, run_id, event(run_id, sequence=1, state="running"))
    assert blocked.status_code == 403
    assert get_run(auth_client, tenants.first.member_token, run_id).status_code == 403
    assert get_run(auth_client, tenants.admin_token, run_id).json() == before

    tenants.identity.set_enterprise_status(tenants.admin_id, tenants.first.enterprise_id, "active")
    resumed = ingest(auth_client, token, run_id, event(run_id, sequence=1, state="running"))
    assert resumed.status_code == 200
    after = get_run(auth_client, tenants.admin_token, run_id).json()
    assert len(before["records"]) == 1
    assert len(after["records"]) == 2
    assert [s["event"]["state"] for s in after["steps"]] == ["running"]


def test_suspended_enterprise_credentials_that_were_revoked_stay_401(
    auth_client, tenants, registration
):
    tenant = tenants.first
    tenants.identity.revoke_key(tenants.admin_id, tenant.key_id, None)
    tenants.identity.logout(tenant.member_token)
    tenants.identity.set_enterprise_status(tenants.admin_id, tenant.enterprise_id, "suspended")

    for token in (tenant.key_token, tenant.member_token):
        response = auth_client.get(RUNS, headers=bearer(token))
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"


def test_unauthenticated_live_calls_are_401_in_required_mode(auth_client, tenants, registration):
    run_id = new_run(auth_client, tenants.first.member_token, registration)
    calls = [
        auth_client.post(RUNS, json=registration),
        auth_client.get(RUNS),
        auth_client.get(f"{RUNS}/{run_id}"),
        auth_client.get(f"{RUNS}/{run_id}/policy"),
        auth_client.post(f"{RUNS}/{run_id}/records", json={"records": [event(run_id)]}),
        auth_client.post(
            f"{RUNS}/{run_id}/state",
            json={
                "change_id": str(uuid4()),
                "state": "running",
                "expected_revision": 0,
                "reason": None,
            },
        ),
    ]

    assert [call.status_code for call in calls] == [401] * 6


def test_bad_token_is_401_in_open_mode(client, registration):
    run = client.post(RUNS, json=registration).json()["run_id"]
    headers = bearer("not-a-real-token")

    assert client.get(RUNS, headers=headers).status_code == 401
    assert client.get(f"{RUNS}/{run}", headers=headers).status_code == 401
    assert client.post(RUNS, json=registration, headers=headers).status_code == 401
    # Open mode still serves a request that presents no credential at all.
    assert client.get(RUNS).status_code == 200


def test_open_mode_runs_are_unassigned_service_runs(client, registration):
    run = client.post(RUNS, json=registration).json()["run_id"]
    with client.app.state.store.connect() as conn:
        row = conn.execute("SELECT enterprise_id FROM live_runs WHERE run_id=%s", (run,)).fetchone()

    assert row["enterprise_id"] is None


def test_samples_ingest_through_a_scoped_key(auth_client, tenants, registration):
    run_id = new_run(auth_client, tenants.second.key_token, registration)

    response = ingest(auth_client, tenants.second.key_token, run_id, sample(run_id))
    assert response.status_code == 200
    assert response.json()["added"] == 1


def test_require_in_scope_treats_foreign_and_absent_runs_alike(auth_client, tenants, registration):
    run_id = new_run(auth_client, tenants.first.member_token, registration)
    live = LiveStore(auth_client.app.state.store)
    own = Scope("enterprise", tenants.first.enterprise_id)
    foreign = Scope("enterprise", tenants.second.enterprise_id)

    live.require_in_scope(UUID(run_id), own)
    live.require_in_scope(UUID(run_id), Scope("all"))
    with pytest.raises(MissingRunError) as absent:
        live.require_in_scope(uuid4(), own)
    with pytest.raises(MissingRunError) as outside:
        live.require_in_scope(UUID(run_id), foreign)
    with pytest.raises(MissingRunError):
        live.require_in_scope(UUID(run_id), Scope("unassigned"))
    assert str(outside.value) == str(absent.value) == "Live run not found"


def test_two_enterprises_can_replay_the_same_record_and_change_ids(
    auth_client, tenants, registration
):
    shared_event = str(uuid4())
    shared_sample = str(uuid4())
    shared_change = str(uuid4())
    runs = {}
    for tenant in (tenants.first, tenants.second):
        run_id = new_run(auth_client, tenant.member_token, registration)
        runs[run_id] = tenant
        response = ingest(
            auth_client,
            tenant.member_token,
            run_id,
            event(run_id, event_id=shared_event),
            sample(run_id, sample_id=shared_sample),
        )
        assert response.status_code == 200, response.text
        assert response.json()["added"] == 2
        changed = auth_client.post(
            f"{RUNS}/{run_id}/state",
            json={
                "change_id": shared_change,
                "state": "running",
                "expected_revision": 0,
                "reason": None,
            },
            headers=bearer(tenant.member_token),
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["changed"] is True

    for run_id, tenant in runs.items():
        snapshot = get_run(auth_client, tenant.member_token, run_id).json()
        assert {r["record_id"] for r in snapshot["records"]} == {shared_event, shared_sample}
        assert all(r["payload"]["run_id"] == run_id for r in snapshot["records"])
        assert [c["revision"] for c in snapshot["changes"]] == [1]


def test_record_and_change_ids_stay_strict_inside_one_run(auth_client, tenants, registration):
    token = tenants.first.member_token
    run_id = new_run(auth_client, token, registration)
    original = event(run_id)
    assert ingest(auth_client, token, run_id, original).status_code == 200

    resend = ingest(auth_client, token, run_id, original)
    assert resend.status_code == 200
    assert resend.json()["added"] == 0
    reused = ingest(auth_client, token, run_id, original | {"observed_at": "2026-10-14T00:00:01Z"})
    assert reused.status_code == 409
    assert reused.json() == {"detail": "Record UUID reused with different evidence"}

    change = {"change_id": str(uuid4()), "state": "running", "expected_revision": 0, "reason": None}
    path = f"{RUNS}/{run_id}/state"
    assert auth_client.post(path, json=change, headers=bearer(token)).status_code == 200
    again = auth_client.post(path, json=change, headers=bearer(token))
    assert again.status_code == 200
    assert again.json()["changed"] is False
    other = change | {"state": "failed", "reason": "different content"}
    conflict = auth_client.post(path, json=other, headers=bearer(token))
    assert conflict.status_code == 409
    assert conflict.json() == {"detail": "Run change UUID reused with different content"}


def test_registration_lookup_can_use_the_per_enterprise_index(auth_client, tenants, registration):
    for _ in range(5):
        new_run(auth_client, tenants.first.member_token, registration)
        new_run(auth_client, tenants.service_token, registration)
    params = (
        Jsonb({}),
        NIL_ENTERPRISE_ID,
        tenants.first.enterprise_id,
        NIL_ENTERPRISE_ID,
        str(uuid4()),
    )

    with auth_client.app.state.store.connect() as conn:
        # Forbidding sequential scans proves the planner has an index it can use; the
        # expression must therefore match live_runs_request_per_enterprise.
        conn.execute("SET LOCAL enable_seqscan = off")
        plan = "\n".join(
            row["QUERY PLAN"]
            for row in conn.execute("EXPLAIN " + REGISTRATION_LOOKUP_SQL, params).fetchall()
        )

    assert "live_runs_request_per_enterprise" in plan
