"""`GET /v1/live/runs/counts`: all-time run state counts in exactly the list's read scope."""

from datetime import datetime
from uuid import uuid4

from agentwatch_sdk.live import RunStateCounts
from test_tenancy_live import RUNS, bearer, list_ids, new_run

COUNTS = f"{RUNS}/counts"
EMPTY = {
    "total": 0,
    "queued": 0,
    "running": 0,
    "completed": 0,
    "failed": 0,
    "cancelled": 0,
    "first_created_at": None,
    "last_created_at": None,
}


def counts(client, token, **params) -> dict:
    response = client.get(COUNTS, params=params, headers=bearer(token))
    assert response.status_code == 200, response.text
    return response.json()


def move(client, token, run_id, *states):
    """Walk a run through `states` with the run change API, as a producer would."""
    for revision, state in enumerate(states):
        payload = {
            "change_id": str(uuid4()),
            "state": state,
            "expected_revision": revision,
            "reason": "Fixture closure" if state in {"failed", "cancelled"} else None,
        }
        response = client.post(f"{RUNS}/{run_id}/state", json=payload, headers=bearer(token))
        assert response.status_code == 200, response.text


def run_in(client, token, registration, *states) -> str:
    run_id = new_run(client, token, registration)
    move(client, token, run_id, *states)
    return run_id


def test_counts_every_state_and_the_first_and_last_registration(auth_client, tenants, registration):
    token = tenants.first.member_token
    run_in(auth_client, token, registration)
    run_in(auth_client, token, registration, "running")
    run_in(auth_client, token, registration, "running", "completed")
    run_in(auth_client, token, registration, "running", "completed")
    run_in(auth_client, token, registration, "running", "failed")
    run_in(auth_client, token, registration, "cancelled")

    body = counts(auth_client, token)

    assert {key: value for key, value in body.items() if not key.endswith("_at")} == {
        "total": 6,
        "queued": 1,
        "running": 1,
        "completed": 2,
        "failed": 1,
        "cancelled": 1,
    }
    with auth_client.app.state.store.connect() as conn:
        first, last = (
            conn.execute(
                "SELECT min(created_at),max(created_at) FROM live_runs WHERE enterprise_id=%s",
                (tenants.first.enterprise_id,),
            )
            .fetchone()
            .values()
        )
    assert datetime.fromisoformat(body["first_created_at"]) == first
    assert datetime.fromisoformat(body["last_created_at"]) == last
    assert RunStateCounts.model_validate(body).total == 6


def test_counts_are_not_limited_to_one_list_page(auth_client, tenants, registration):
    token = tenants.first.member_token
    for _ in range(3):
        run_in(auth_client, token, registration, "running", "completed")

    page = auth_client.get(RUNS, params={"limit": 1}, headers=bearer(token)).json()

    assert len(page["runs"]) == 1
    assert page["next_cursor"] is not None
    assert counts(auth_client, token)["total"] == 3


def test_an_empty_scope_is_measured_zero_with_no_dates(auth_client, tenants):
    assert counts(auth_client, tenants.first.member_token) == EMPTY
    assert counts(auth_client, tenants.admin_token, enterprise="unassigned") == EMPTY


def test_members_and_keys_count_only_their_own_enterprise(auth_client, tenants, registration):
    run_in(auth_client, tenants.first.member_token, registration, "running", "failed")
    run_in(auth_client, tenants.second.key_token, registration, "running", "completed")
    run_in(auth_client, tenants.second.key_token, registration, "running", "completed")
    new_run(auth_client, tenants.service_token, registration)

    first = counts(auth_client, tenants.first.member_token)
    assert (first["total"], first["failed"], first["completed"]) == (1, 1, 0)
    second = counts(auth_client, tenants.second.key_token)
    assert (second["total"], second["completed"]) == (2, 2)
    # The filter cannot widen a member's scope, exactly as on the list.
    for value in (str(tenants.second.enterprise_id), "unassigned", "anything"):
        assert counts(auth_client, tenants.first.member_token, enterprise=value) == first


def test_platform_principals_count_all_one_enterprise_or_unassigned(
    auth_client, tenants, registration
):
    run_in(auth_client, tenants.first.member_token, registration, "running", "completed")
    run_in(auth_client, tenants.second.member_token, registration, "cancelled")
    unassigned = run_in(auth_client, tenants.service_token, registration, "running", "failed")

    for token in (tenants.admin_token, tenants.service_token):
        assert counts(auth_client, token)["total"] == 3
        first = counts(auth_client, token, enterprise=str(tenants.first.enterprise_id))
        assert (first["total"], first["completed"]) == (1, 1)
        second = counts(auth_client, token, enterprise=str(tenants.second.enterprise_id))
        assert (second["total"], second["cancelled"]) == (1, 1)
        alone = counts(auth_client, token, enterprise="unassigned")
        assert (alone["total"], alone["failed"]) == (1, 1)
    # The counts' scope is the list's scope.
    assert list_ids(auth_client, tenants.admin_token, enterprise="unassigned") == {unassigned}


def test_bad_enterprise_filter_and_missing_credentials_are_refused(auth_client, tenants):
    for value in ("all", "not-a-uuid", "Unassigned"):
        response = auth_client.get(
            COUNTS, params={"enterprise": value}, headers=bearer(tenants.admin_token)
        )
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid enterprise filter"}
    assert auth_client.get(COUNTS).status_code == 401
    assert auth_client.get(COUNTS, headers=bearer("aw_live_unknown")).status_code == 401


def test_counts_route_is_not_taken_for_a_run_id(client):
    # `/counts` is registered before `/{run_id}`; a run UUID path still reads one run.
    assert client.get(COUNTS).json() == EMPTY
    assert client.get(f"{RUNS}/{uuid4()}").status_code == 404
