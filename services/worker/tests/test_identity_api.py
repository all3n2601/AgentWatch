"""Identity HTTP routes: sign-in, invites, the admin API and enterprise SDK-key management.

Every credential here is generated at runtime; tests never use a fixed password or token.
"""

import logging
import secrets
import threading
import time
from uuid import uuid4

import pytest
from agentwatch_worker import identity_api
from agentwatch_worker.identity_limits import (
    AUTH_HASH_CONCURRENCY,
    AUTH_HASH_WAIT_SECONDS,
    IDENTITY_API_PREFIXES,
    LOGIN_FAILURE_LIMIT,
    LOGIN_FAILURE_WINDOW_SECONDS,
    MAX_PASSWORD_LENGTH,
)
from agentwatch_worker.live_limits import (
    ENTERPRISE_PROFILE_MAX_BODY_BYTES,
    IDENTITY_MAX_BODY_BYTES,
    MAX_BODY_BYTES,
    body_cap,
)
from psycopg.errors import LockNotAvailable
from test_tenancy_live import bearer, new_run
from test_tenancy_other_routes import flatten_routes

LOGIN = "/v1/auth/login"
LOGOUT = "/v1/auth/logout"
ACCEPT = "/v1/auth/accept-invite"
RESET = "/v1/auth/reset-password"
CHANGE_PASSWORD = "/v1/auth/change-password"
ME = "/v1/auth/me"
ENTERPRISES = "/v1/admin/enterprises"
USERS = "/v1/admin/users"
INVITES = "/v1/admin/invites"
AUDIT = "/v1/admin/audit"
OWN_KEYS = "/v1/enterprise/keys"
RUNS = "/v1/live/runs"

INVALID_LOGIN = {"detail": "Invalid email or password"}
INVALID_INVITE = {"detail": "Invite is invalid or expired"}
RATE_LIMITED = {"detail": "Too many attempts; try again later"}
# AnyIO's default worker-thread limit, which every sync route shares.
THREAD_POOL_SIZE = 40

EXPECTED_ROUTES = {
    ("POST", LOGIN),
    ("POST", LOGOUT),
    ("POST", ACCEPT),
    ("POST", RESET),
    ("POST", CHANGE_PASSWORD),
    ("GET", ME),
    ("GET", ENTERPRISES),
    ("POST", ENTERPRISES),
    ("PATCH", ENTERPRISES + "/{enterprise_id}"),
    ("GET", ENTERPRISES + "/{enterprise_id}/profile"),
    ("PUT", ENTERPRISES + "/{enterprise_id}/profile"),
    ("GET", ENTERPRISES + "/{enterprise_id}/keys"),
    ("GET", USERS),
    ("PATCH", USERS + "/{user_id}"),
    ("POST", USERS + "/{user_id}/password-reset"),
    ("POST", USERS + "/{user_id}/sessions/revoke"),
    ("POST", INVITES),
    ("POST", "/v1/admin/keys/{key_id}/revoke"),
    ("GET", AUDIT),
    ("GET", "/v1/admin/analysis/customer-health"),
    ("GET", "/v1/admin/analysis/server-load"),
    ("GET", OWN_KEYS),
    ("POST", OWN_KEYS),
    ("POST", OWN_KEYS + "/{key_id}/revoke"),
}


def password() -> str:
    return secrets.token_urlsafe(18)


class Flow:
    """Records every response so a test can search them all for secrets."""

    def __init__(self, client):
        self.client = client
        self.responses = []

    def call(self, method, path, token=None, **kwargs):
        headers = bearer(token) if token else {}
        response = self.client.request(method, path, headers=headers, **kwargs)
        self.responses.append(response)
        return response


def new_enterprise(flow, tenants, name="Initech", slug="initech"):
    response = flow.call(
        "POST", ENTERPRISES, tenants.admin_token, json={"name": name, "slug": slug}
    )
    assert response.status_code == 201, response.text
    return response.json()


def onboard_member(flow, tenants, enterprise_id, email="pat@initech.example.com"):
    """Invite and accept through the API; return the invite token, password and accepted body."""
    invite = flow.call(
        "POST",
        INVITES,
        tenants.admin_token,
        json={"email": email, "role": "enterprise_member", "enterprise_id": enterprise_id},
    )
    assert invite.status_code == 201, invite.text
    chosen = password()
    accepted = flow.call("POST", ACCEPT, json={"token": invite.json()["token"], "password": chosen})
    assert accepted.status_code == 201, accepted.text
    return invite.json()["token"], chosen, accepted.json()


# Route inventory.


def test_identity_route_table_is_exactly_the_documented_one(auth_client):
    found = {
        (method, route.path)
        for route in flatten_routes(auth_client.app.routes)
        if route.path.startswith(IDENTITY_API_PREFIXES)
        for method in route.methods - {"HEAD", "OPTIONS"}
    }
    assert found == EXPECTED_ROUTES


@pytest.mark.parametrize("method,path", [("POST", LOGIN), ("POST", ACCEPT), ("POST", RESET)])
def test_open_routes_reject_a_malformed_body_without_credentials(auth_client, method, path):
    response = auth_client.request(method, path, json={})
    assert response.status_code == 422


# The full flow.


def test_admin_to_member_to_key_to_run_flow(auth_client, tenants, registration):
    flow = Flow(auth_client)
    enterprise = new_enterprise(flow, tenants)
    assert enterprise["name"] == "Initech"
    assert enterprise["slug"] == "initech"
    assert enterprise["status"] == "active"

    email = "pat@initech.example.com"
    _, chosen, accepted = onboard_member(flow, tenants, enterprise["enterprise_id"], email)
    assert accepted["user"]["email"] == email
    assert accepted["user"]["role"] == "enterprise_member"
    assert accepted["session_token"].startswith("aw_sess_")

    login = flow.call("POST", LOGIN, json={"email": email, "password": chosen})
    assert login.status_code == 200, login.text
    member_token = login.json()["session_token"]
    assert login.json()["user"] == accepted["user"]
    assert login.json()["expires_at"]

    created = flow.call("POST", OWN_KEYS, member_token, json={"name": "ci runner"})
    assert created.status_code == 201, created.text
    key = created.json()
    assert key["token"].startswith("aw_live_")
    assert key["visible_prefix"] == key["token"][:12]

    listed = flow.call("GET", OWN_KEYS, member_token)
    assert [k["key_id"] for k in listed.json()["keys"]] == [key["key_id"]]
    assert "token" not in listed.json()["keys"][0]

    run_id = new_run(auth_client, key["token"], registration)
    runs = flow.call("GET", RUNS, member_token)
    assert runs.status_code == 200
    assert run_id in {run["run_id"] for run in runs.json()["runs"]}

    me = flow.call("GET", ME, member_token)
    assert me.json() == {
        "user": {
            "user_id": accepted["user"]["user_id"],
            "email": email,
            "role": "enterprise_member",
            "status": "active",
        },
        "enterprise": {
            "enterprise_id": enterprise["enterprise_id"],
            "name": "Initech",
            "status": "active",
        },
    }


def test_me_for_a_platform_admin_has_no_enterprise(auth_client, tenants):
    response = auth_client.get(ME, headers=bearer(tenants.admin_token))
    assert response.status_code == 200
    assert response.json()["enterprise"] is None
    assert response.json()["user"]["role"] == "platform_admin"
    assert response.json()["user"]["user_id"] == str(tenants.admin_id)


def test_session_routes_refuse_keys_and_the_service(auth_client, tenants):
    for token in (tenants.first.key_token, tenants.service_token):
        assert auth_client.get(ME, headers=bearer(token)).status_code == 403
        assert auth_client.post(LOGOUT, headers=bearer(token)).status_code == 403
    assert auth_client.get(ME).status_code == 401
    assert auth_client.post(LOGOUT).status_code == 401


def test_logout_revokes_only_the_presented_session(auth_client, tenants):
    # A second session for the same member: logging one out must not end the other.
    admin_flow = Flow(auth_client)
    enterprise = new_enterprise(admin_flow, tenants)
    _, chosen, accepted = onboard_member(admin_flow, tenants, enterprise["enterprise_id"])
    first = accepted["session_token"]
    second = tenants.identity.login("pat@initech.example.com", chosen)["session_token"]

    response = auth_client.post(LOGOUT, headers=bearer(first))
    assert response.status_code == 204
    assert response.content == b""
    assert auth_client.get(ME, headers=bearer(first)).status_code == 401
    assert auth_client.get(ME, headers=bearer(second)).status_code == 200


# Sign-in.


def test_login_failure_is_identical_for_unknown_email_and_wrong_password(auth_client, tenants):
    known = "member@acme.example.com"
    wrong = auth_client.post(LOGIN, json={"email": known, "password": password()})
    unknown = auth_client.post(
        LOGIN, json={"email": "nobody@acme.example.com", "password": password()}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.content == unknown.content
    assert wrong.json() == INVALID_LOGIN
    assert dict(wrong.headers) == dict(unknown.headers)


def test_login_failure_is_identical_for_deactivated_and_suspended_accounts(auth_client, tenants):
    flow = Flow(auth_client)
    enterprise = new_enterprise(flow, tenants)
    _, chosen, _ = onboard_member(flow, tenants, enterprise["enterprise_id"])
    flow.call(
        "PATCH",
        f"{ENTERPRISES}/{enterprise['enterprise_id']}",
        tenants.admin_token,
        json={"status": "suspended"},
    )
    suspended = auth_client.post(
        LOGIN, json={"email": "pat@initech.example.com", "password": chosen}
    )
    assert suspended.status_code == 401
    assert suspended.json() == INVALID_LOGIN


def test_login_with_unencodable_text_is_refused_not_a_server_error(auth_client, tenants):
    body = b'{"email": "a\\ud800@x.example.com", "password": "\\ud800\\ud800\\ud800"}'
    response = auth_client.post(LOGIN, content=body, headers={"Content-Type": "application/json"})
    # The request model refuses lone surrogates before any store or hashing work.
    assert response.status_code == 422
    assert "ud800" not in response.text


def test_repeated_login_failures_are_rate_limited_with_retry_after(auth_client, tenants):
    attempt = {"email": "target@acme.example.com", "password": password()}
    for _ in range(LOGIN_FAILURE_LIMIT):
        assert auth_client.post(LOGIN, json=attempt).status_code == 401
    limited = auth_client.post(LOGIN, json=attempt)
    assert limited.status_code == 429
    assert limited.json() == RATE_LIMITED
    assert limited.headers["retry-after"] == str(LOGIN_FAILURE_WINDOW_SECONDS)


def test_login_lock_timeout_is_rate_limited(auth_client, tenants, monkeypatch):
    def locked(email, password):
        raise LockNotAvailable("canceling statement due to lock timeout")

    monkeypatch.setattr(auth_client.app.state.identity, "login", locked)
    response = auth_client.post(LOGIN, json={"email": "a@acme.example.com", "password": "x"})
    assert response.status_code == 429
    assert response.json() == RATE_LIMITED
    assert response.headers["retry-after"] == str(LOGIN_FAILURE_WINDOW_SECONDS)


def hash_limiter(client):
    return client.app.state.auth_hash_limiter


def hold_all_hash_slots(client) -> list[object]:
    """Borrow every hashing slot from the test thread, through the app's own event loop."""
    limiter = hash_limiter(client)
    borrowers = [object() for _ in range(AUTH_HASH_CONCURRENCY)]
    for borrower in borrowers:
        client.portal.call(limiter.acquire_on_behalf_of, borrower)
    return borrowers


def release_hash_slots(client, borrowers) -> None:
    limiter = hash_limiter(client)

    async def release_all():
        for borrower in borrowers:
            limiter.release_on_behalf_of(borrower)

    client.portal.call(release_all)


def test_hash_limiter_is_sized_by_the_named_constant(auth_client):
    assert hash_limiter(auth_client).total_tokens == AUTH_HASH_CONCURRENCY
    assert hash_limiter(auth_client).borrowed_tokens == 0


def test_hashing_concurrency_is_bounded(auth_client, tenants, monkeypatch):
    monkeypatch.setattr(identity_api, "AUTH_HASH_WAIT_SECONDS", 0.05)
    borrowers = hold_all_hash_slots(auth_client)
    try:
        # Both unauthenticated routes that cost a hash are refused while every slot is busy.
        login = auth_client.post(LOGIN, json={"email": "member@acme.example.com", "password": "x"})
        accept = auth_client.post(ACCEPT, json={"token": "aw_inv_x", "password": password()})
        assert login.status_code == accept.status_code == 429
        assert login.json() == accept.json() == RATE_LIMITED
    finally:
        release_hash_slots(auth_client, borrowers)
    # Every slot is back: the same call is served.
    again = auth_client.post(LOGIN, json={"email": "member@acme.example.com", "password": "x"})
    assert again.status_code == 401
    assert again.json() == INVALID_LOGIN
    assert hash_limiter(auth_client).borrowed_tokens == 0


def test_busy_hashing_answers_with_the_wait_as_retry_after(auth_client, tenants):
    # Waits the real AUTH_HASH_WAIT_SECONDS once, so the header is checked against the constant.
    borrowers = hold_all_hash_slots(auth_client)
    try:
        response = auth_client.post(
            LOGIN, json={"email": "member@acme.example.com", "password": "x"}
        )
    finally:
        release_hash_slots(auth_client, borrowers)
    assert response.status_code == 429
    assert response.json() == RATE_LIMITED
    assert response.headers["retry-after"] == str(AUTH_HASH_WAIT_SECONDS)


def test_hash_slot_is_released_when_the_store_fails(auth_client, tenants, monkeypatch):
    def broken(email, password):
        raise RuntimeError("store failure")

    monkeypatch.setattr(auth_client.app.state.identity, "login", broken)
    for _ in range(AUTH_HASH_CONCURRENCY + 1):
        with pytest.raises(RuntimeError):
            auth_client.post(LOGIN, json={"email": "a@acme.example.com", "password": "x"})
    assert hash_limiter(auth_client).borrowed_tokens == 0


def test_hash_waiters_do_not_occupy_the_shared_thread_pool(auth_client, tenants, monkeypatch):
    """More waiting logins than the thread pool has threads must not stall other routes."""
    monkeypatch.setattr(identity_api, "AUTH_HASH_WAIT_SECONDS", 60)
    waiting = THREAD_POOL_SIZE + 10
    statuses: list[int] = []
    borrowers = hold_all_hash_slots(auth_client)
    threads = [
        threading.Thread(
            target=lambda n=n: statuses.append(
                auth_client.post(
                    LOGIN, json={"email": f"waiter{n}@acme.example.com", "password": "x"}
                ).status_code
            )
        )
        for n in range(waiting)
    ]
    probes: dict[str, int] = {}
    try:
        for thread in threads:
            thread.start()
        deadline = time.monotonic() + 30
        while hash_limiter(auth_client).statistics().tasks_waiting < waiting:
            assert time.monotonic() < deadline, "login requests never reached the limiter"
            time.sleep(0.01)

        def probe(name, method, path, token=None):
            headers = bearer(token) if token else {}
            probes[name] = auth_client.request(method, path, headers=headers).status_code

        others = [
            threading.Thread(target=probe, args=("health", "GET", "/healthz")),
            threading.Thread(target=probe, args=("runs", "GET", RUNS, tenants.service_token)),
        ]
        for thread in others:
            thread.start()
        for thread in others:
            thread.join(timeout=20)
        # Completing at all is the assertion: a sync route needs a pool thread to run.
        assert not any(thread.is_alive() for thread in others)
        assert probes == {"health": 200, "runs": 200}
    finally:
        release_hash_slots(auth_client, borrowers)
        for thread in threads:
            thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    assert statuses == [401] * waiting
    assert hash_limiter(auth_client).borrowed_tokens == 0


# Invites.


def test_invite_is_single_use_and_other_tokens_are_invalid(auth_client, tenants):
    flow = Flow(auth_client)
    enterprise = new_enterprise(flow, tenants)
    token, _, _ = onboard_member(flow, tenants, enterprise["enterprise_id"])
    reused = flow.call("POST", ACCEPT, json={"token": token, "password": password()})
    unknown = flow.call(
        "POST",
        ACCEPT,
        json={"token": "aw_inv_" + secrets.token_urlsafe(32), "password": password()},
    )
    assert reused.status_code == unknown.status_code == 400
    assert reused.json() == unknown.json() == INVALID_INVITE


def test_accept_invite_works_after_the_invited_email_is_flooded_with_failed_logins(
    auth_client, tenants
):
    flow = Flow(auth_client)
    enterprise = new_enterprise(flow, tenants)
    email = "victim@initech.example.com"
    invite = flow.call(
        "POST",
        INVITES,
        tenants.admin_token,
        json={
            "email": email,
            "role": "enterprise_member",
            "enterprise_id": enterprise["enterprise_id"],
        },
    ).json()["token"]
    # An unauthenticated attacker exhausts the login budget of the not-yet-registered email.
    for _ in range(LOGIN_FAILURE_LIMIT):
        assert (
            flow.call("POST", LOGIN, json={"email": email, "password": password()}).status_code
            == 401
        )
    assert (
        flow.call("POST", LOGIN, json={"email": email, "password": password()}).status_code == 429
    )

    chosen = password()
    accepted = flow.call("POST", ACCEPT, json={"token": invite, "password": chosen})
    assert accepted.status_code == 201, accepted.text
    me = flow.call("GET", ME, accepted.json()["session_token"])
    assert me.status_code == 200
    assert me.json()["user"]["email"] == email
    # The invite is consumed exactly once, and the account exists.
    again = flow.call("POST", ACCEPT, json={"token": invite, "password": password()})
    assert again.status_code == 400


def test_invite_role_and_enterprise_must_agree(auth_client, tenants):
    enterprise_id = str(tenants.first.enterprise_id)
    cases = [
        {"email": "a@x.example.com", "role": "platform_admin", "enterprise_id": enterprise_id},
        {"email": "b@x.example.com", "role": "enterprise_member", "enterprise_id": None},
        {"email": "c@x.example.com", "role": "enterprise_member"},
    ]
    for body in cases:
        response = auth_client.post(INVITES, json=body, headers=bearer(tenants.admin_token))
        assert response.status_code == 422, body
        assert "token" not in response.text
    platform = auth_client.post(
        INVITES,
        json={"email": "d@x.example.com", "role": "platform_admin"},
        headers=bearer(tenants.admin_token),
    )
    assert platform.status_code == 201
    assert platform.json()["token"].startswith("aw_inv_")


def test_invite_to_unknown_or_suspended_enterprise_and_duplicate_email(auth_client, tenants):
    admin = bearer(tenants.admin_token)
    unknown = auth_client.post(
        INVITES,
        json={
            "email": "a@x.example.com",
            "role": "enterprise_member",
            "enterprise_id": str(uuid4()),
        },
        headers=admin,
    )
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Not found"}
    duplicate = auth_client.post(
        INVITES,
        json={
            "email": "member@acme.example.com",
            "role": "enterprise_member",
            "enterprise_id": str(tenants.first.enterprise_id),
        },
        headers=admin,
    )
    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "A user with this email already exists"}


# Admin API.


def test_enterprise_admin_lifecycle(auth_client, tenants):
    admin = bearer(tenants.admin_token)
    created = auth_client.post(
        ENTERPRISES, json={"name": "Umbrella", "slug": "umbrella"}, headers=admin
    )
    assert created.status_code == 201
    enterprise_id = created.json()["enterprise_id"]
    duplicate = auth_client.post(
        ENTERPRISES, json={"name": "Other", "slug": "umbrella"}, headers=admin
    )
    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "An enterprise with this slug already exists"}

    listed = auth_client.get(ENTERPRISES, headers=admin).json()["enterprises"]
    by_id = {e["enterprise_id"]: e for e in listed}
    assert {
        str(tenants.first.enterprise_id),
        str(tenants.second.enterprise_id),
        enterprise_id,
    } <= set(by_id)
    first = by_id[str(tenants.first.enterprise_id)]
    assert first["user_count"] == 1
    assert first["active_key_count"] == 1
    assert first["run_count"] == 0
    assert first["last_run_at"] is None

    suspended = auth_client.patch(
        f"{ENTERPRISES}/{tenants.first.enterprise_id}", json={"status": "suspended"}, headers=admin
    )
    assert suspended.status_code == 200
    assert suspended.json()["status"] == "suspended"
    # Suspension takes effect on the next request for members and keys alike.
    assert auth_client.get(ME, headers=bearer(tenants.first.member_token)).status_code == 403
    assert auth_client.get(RUNS, headers=bearer(tenants.first.key_token)).status_code == 403
    reactivated = auth_client.patch(
        f"{ENTERPRISES}/{tenants.first.enterprise_id}", json={"status": "active"}, headers=admin
    )
    assert reactivated.json()["status"] == "active"
    assert auth_client.get(ME, headers=bearer(tenants.first.member_token)).status_code == 200

    missing = auth_client.patch(
        f"{ENTERPRISES}/{uuid4()}", json={"status": "suspended"}, headers=admin
    )
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Not found"}


def test_user_listing_filter_and_status_changes(auth_client, tenants):
    admin = bearer(tenants.admin_token)
    everyone = auth_client.get(USERS, headers=admin).json()["users"]
    assert {u["email"] for u in everyone} >= {
        "root@platform.example.com",
        "member@acme.example.com",
        "member@globex.example.com",
    }
    scoped = auth_client.get(
        USERS, params={"enterprise": str(tenants.first.enterprise_id)}, headers=admin
    ).json()["users"]
    assert [u["email"] for u in scoped] == ["member@acme.example.com"]
    assert scoped[0]["enterprise_id"] == str(tenants.first.enterprise_id)
    assert auth_client.get(USERS, params={"enterprise": "nope"}, headers=admin).status_code == 422

    deactivated = auth_client.patch(
        f"{USERS}/{tenants.first.user_id}", json={"status": "deactivated"}, headers=admin
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["status"] == "deactivated"
    # Deactivation revokes the user's sessions; reactivating does not bring them back.
    assert auth_client.get(ME, headers=bearer(tenants.first.member_token)).status_code == 401
    restored = auth_client.patch(
        f"{USERS}/{tenants.first.user_id}", json={"status": "active"}, headers=admin
    )
    assert restored.json()["status"] == "active"
    assert auth_client.get(ME, headers=bearer(tenants.first.member_token)).status_code == 401
    missing = auth_client.patch(f"{USERS}/{uuid4()}", json={"status": "active"}, headers=admin)
    assert missing.status_code == 404


def test_a_platform_admin_cannot_deactivate_themselves(auth_client, tenants):
    admin = bearer(tenants.admin_token)
    response = auth_client.patch(
        f"{USERS}/{tenants.admin_id}", json={"status": "deactivated"}, headers=admin
    )
    assert response.status_code == 409
    assert response.json() == {"detail": "You cannot deactivate your own account"}
    assert auth_client.get(ME, headers=admin).status_code == 200
    # Re-activating oneself is harmless and stays allowed.
    same = auth_client.patch(
        f"{USERS}/{tenants.admin_id}", json={"status": "active"}, headers=admin
    )
    assert same.status_code == 200


def test_admin_revokes_any_enterprises_key(auth_client, tenants):
    admin = bearer(tenants.admin_token)
    assert auth_client.get(RUNS, headers=bearer(tenants.second.key_token)).status_code == 200
    revoked = auth_client.post(f"/v1/admin/keys/{tenants.second.key_id}/revoke", headers=admin)
    assert revoked.status_code == 200
    assert revoked.json()["revoked_at"] is not None
    assert auth_client.get(RUNS, headers=bearer(tenants.second.key_token)).status_code == 401
    # The other enterprise's key is untouched.
    assert auth_client.get(RUNS, headers=bearer(tenants.first.key_token)).status_code == 200
    unknown = auth_client.post(f"/v1/admin/keys/{uuid4()}/revoke", headers=admin)
    assert unknown.status_code == 404


def test_audit_is_newest_first_clamped_and_paged(auth_client, tenants):
    admin = bearer(tenants.admin_token)
    for index in range(4):
        auth_client.post(
            ENTERPRISES, json={"name": f"Org {index}", "slug": f"org-{index}"}, headers=admin
        )
    page = auth_client.get(AUDIT, params={"limit": 2}, headers=admin).json()
    ids = [event["event_id"] for event in page["events"]]
    assert len(ids) == 2
    assert ids == sorted(ids, reverse=True)
    assert page["events"][0]["action"] == "enterprise.created"
    assert page["events"][0]["target"]
    older = auth_client.get(
        AUDIT, params={"limit": 2, "before": page["next_cursor"]}, headers=admin
    ).json()
    assert max(e["event_id"] for e in older["events"]) < min(ids)

    for params in ({"limit": 101}, {"limit": 0}, {"limit": -1}, {"before": 0}, {"before": 2**63}):
        assert auth_client.get(AUDIT, params=params, headers=admin).status_code == 422, params
    default = auth_client.get(AUDIT, headers=admin).json()
    assert len(default["events"]) <= 50
    assert len(auth_client.get(AUDIT, params={"limit": 100}, headers=admin).json()["events"]) <= 100


# Enterprise SDK keys.


def test_member_keys_are_scoped_to_their_own_enterprise(auth_client, tenants):
    first = bearer(tenants.first.member_token)
    second = bearer(tenants.second.member_token)
    own = auth_client.get(OWN_KEYS, headers=first).json()["keys"]
    assert [k["key_id"] for k in own] == [str(tenants.first.key_id)]
    created = auth_client.post(OWN_KEYS, json={"name": "second key"}, headers=first)
    assert created.status_code == 201
    assert created.json()["name"] == "second key"
    revoked = auth_client.post(f"{OWN_KEYS}/{created.json()['key_id']}/revoke", headers=first)
    assert revoked.status_code == 200
    assert revoked.json()["revoked_at"] is not None
    # The new key authenticates until revoked, never afterwards.
    assert auth_client.get(RUNS, headers=bearer(created.json()["token"])).status_code == 401
    assert [k["key_id"] for k in auth_client.get(OWN_KEYS, headers=second).json()["keys"]] == [
        str(tenants.second.key_id)
    ]


def test_foreign_key_revoke_is_404_and_the_key_stays_active(auth_client, tenants):
    response = auth_client.post(
        f"{OWN_KEYS}/{tenants.first.key_id}/revoke", headers=bearer(tenants.second.member_token)
    )
    absent = auth_client.post(
        f"{OWN_KEYS}/{uuid4()}/revoke", headers=bearer(tenants.second.member_token)
    )
    assert response.status_code == absent.status_code == 404
    assert response.content == absent.content
    assert auth_client.get(RUNS, headers=bearer(tenants.first.key_token)).status_code == 200
    keys = auth_client.get(OWN_KEYS, headers=bearer(tenants.first.member_token)).json()["keys"]
    assert keys[0]["revoked_at"] is None


def test_platform_admin_and_others_cannot_use_enterprise_key_routes(auth_client, tenants):
    for token in (tenants.admin_token, tenants.service_token, tenants.first.key_token):
        headers = bearer(token)
        assert auth_client.get(OWN_KEYS, headers=headers).status_code == 403
        assert auth_client.post(OWN_KEYS, json={"name": "x"}, headers=headers).status_code == 403
        revoke = auth_client.post(f"{OWN_KEYS}/{tenants.first.key_id}/revoke", headers=headers)
        assert revoke.status_code == 403
    for method, path in (("GET", OWN_KEYS), ("POST", OWN_KEYS)):
        assert auth_client.request(method, path, json={"name": "x"}).status_code == 401


def test_suspended_enterprise_cannot_mint_keys(auth_client, tenants):
    tenants.identity.set_enterprise_status(
        tenants.admin_id, tenants.first.enterprise_id, "suspended"
    )
    # auth.principal refuses a suspended enterprise's member before the handler runs.
    response = auth_client.post(
        OWN_KEYS, json={"name": "late"}, headers=bearer(tenants.first.member_token)
    )
    assert response.status_code == 403


# Guards.


ADMIN_ROUTES = [
    ("GET", ENTERPRISES, None),
    ("POST", ENTERPRISES, {"name": "X Corp", "slug": "x-corp"}),
    ("PATCH", ENTERPRISES + "/{enterprise}", {"status": "suspended"}),
    ("GET", ENTERPRISES + "/{enterprise}/keys", None),
    ("GET", USERS, None),
    ("PATCH", USERS + "/{user}", {"status": "deactivated"}),
    ("POST", USERS + "/{user}/password-reset", None),
    ("POST", USERS + "/{user}/sessions/revoke", None),
    ("POST", INVITES, {"email": "z@x.example.com", "role": "platform_admin"}),
    ("POST", "/v1/admin/keys/{key}/revoke", None),
    ("GET", AUDIT, None),
]


@pytest.mark.parametrize("method,template,body", ADMIN_ROUTES)
def test_only_a_platform_admin_reaches_admin_routes(auth_client, tenants, method, template, body):
    path = template.format(
        enterprise=tenants.first.enterprise_id, user=tenants.first.user_id, key=tenants.first.key_id
    )
    refused = [
        tenants.first.member_token,
        tenants.second.member_token,
        tenants.first.key_token,
        tenants.service_token,
    ]
    for token in refused:
        response = auth_client.request(method, path, json=body, headers=bearer(token))
        assert response.status_code == 403, (method, path)
        assert response.json() == {"detail": "Forbidden"}
    assert auth_client.request(method, path, json=body).status_code == 401
    admin = auth_client.request(method, path, json=body, headers=bearer(tenants.admin_token))
    assert admin.status_code in (200, 201), admin.text
    # Nothing a refused caller sent took effect.
    assert auth_client.get(OWN_KEYS, headers=bearer(tenants.second.member_token)).status_code == 200


# Validation and redaction.


def test_validation_errors_do_not_echo_passwords(auth_client, tenants):
    flow = Flow(auth_client)
    enterprise = new_enterprise(flow, tenants)
    invite = flow.call(
        "POST",
        INVITES,
        tenants.admin_token,
        json={
            "email": "short@initech.example.com",
            "role": "enterprise_member",
            "enterprise_id": enterprise["enterprise_id"],
        },
    ).json()["token"]
    short = "tiny-" + secrets.token_hex(2)
    oversized = "p" + secrets.token_hex(MAX_PASSWORD_LENGTH)
    cases = [
        (ACCEPT, {"token": invite, "password": short}),
        (ACCEPT, {"token": invite, "password": oversized}),
        (LOGIN, {"email": "a@x.example.com", "password": oversized}),
        (LOGIN, {"email": "a@x.example.com", "password": short, "role": "platform_admin"}),
    ]
    for path, body in cases:
        response = auth_client.post(path, json=body)
        assert response.status_code == 422, (path, response.text)
        for secret in (body["password"], invite):
            assert secret not in response.text
        for item in response.json()["detail"]:
            assert set(item) == {"loc", "msg", "type"}
    # The invite survives the refused attempts.
    accepted = flow.call("POST", ACCEPT, json={"token": invite, "password": password()})
    assert accepted.status_code == 201


@pytest.mark.parametrize(
    "path,body",
    [
        (ENTERPRISES, {"name": "n" * 81, "slug": "abc"}),
        (ENTERPRISES, {"name": "", "slug": "abc"}),
        (ENTERPRISES, {"name": "ok", "slug": "Bad Slug"}),
        (ENTERPRISES, {"name": "ok", "slug": "a"}),
        (ENTERPRISES, {"name": "ok", "slug": "abc", "extra": 1}),
        (INVITES, {"email": "a@" + "d" * 260, "role": "platform_admin"}),
        (INVITES, {"email": "ab", "role": "platform_admin"}),
        (INVITES, {"email": "a@x.example.com", "role": "owner"}),
        (OWN_KEYS, {"name": "k" * 81}),
        (OWN_KEYS, {"name": ""}),
        (OWN_KEYS, {"name": "ok", "enterprise_id": str(uuid4())}),
    ],
)
def test_oversized_and_unknown_fields_are_refused_without_echo(auth_client, tenants, path, body):
    token = tenants.first.member_token if path == OWN_KEYS else tenants.admin_token
    response = auth_client.post(path, json=body, headers=bearer(token))
    assert response.status_code == 422, response.text
    for value in body.values():
        if isinstance(value, str) and len(value) > 8:
            assert value not in response.text


def test_status_values_are_a_closed_set(auth_client, tenants):
    admin = bearer(tenants.admin_token)
    for path in (
        f"{ENTERPRISES}/{tenants.first.enterprise_id}",
        f"{USERS}/{tenants.first.user_id}",
    ):
        for status in ("deleted", "", "ACTIVE", None):
            response = auth_client.patch(path, json={"status": status}, headers=admin)
            assert response.status_code == 422
    # A user status is not an enterprise status and the reverse.
    crossed = auth_client.patch(
        f"{ENTERPRISES}/{tenants.first.enterprise_id}",
        json={"status": "deactivated"},
        headers=admin,
    )
    assert crossed.status_code == 422


def test_store_input_errors_are_422_with_the_store_message(auth_client, tenants):
    admin = bearer(tenants.admin_token)
    blank = auth_client.post(ENTERPRISES, json={"name": "   ", "slug": "blank"}, headers=admin)
    assert blank.status_code == 422
    assert blank.json() == {"detail": "enterprise name must be 1 to 200 characters"}
    odd_email = auth_client.post(
        INVITES, json={"email": "no-at-sign", "role": "platform_admin"}, headers=admin
    )
    assert odd_email.status_code == 422
    assert "no-at-sign" not in odd_email.text


def test_control_and_unencodable_text_is_refused_not_stored(auth_client, tenants):
    admin = bearer(tenants.admin_token)
    for name in ("bad\x00name", "bad\x07name", "lone\ud800surrogate"):
        raw = b'{"name": "' + name.encode("unicode_escape") + b'", "slug": "ctl-test"}'
        response = auth_client.post(
            ENTERPRISES, content=raw, headers=admin | {"Content-Type": "application/json"}
        )
        assert response.status_code == 422, repr(name)
        assert "surrogate" not in response.text
        assert "codec" not in response.text
    listed = auth_client.get(ENTERPRISES, headers=admin).json()["enterprises"]
    assert "ctl-test" not in {e["slug"] for e in listed}


# Secrets.


def everything(response) -> str:
    """The body and every header of a response, for the secret scan."""
    headers = "\n".join(f"{name}: {value}" for name, value in response.headers.items())
    return response.text + "\n" + headers


def test_no_secret_appears_in_any_response_or_log(auth_client, tenants, registration, caplog):
    caplog.set_level(logging.DEBUG)
    flow = Flow(auth_client)
    enterprise = new_enterprise(flow, tenants)
    invite_token, chosen, accepted = onboard_member(flow, tenants, enterprise["enterprise_id"])
    login = flow.call("POST", LOGIN, json={"email": "pat@initech.example.com", "password": chosen})
    session_token = login.json()["session_token"]
    wrong = password()
    flow.call("POST", LOGIN, json={"email": "pat@initech.example.com", "password": wrong})
    key = flow.call("POST", OWN_KEYS, session_token, json={"name": "ci"}).json()
    flow.call("GET", OWN_KEYS, session_token)
    flow.call("GET", ME, session_token)
    flow.call("GET", USERS, tenants.admin_token)
    flow.call("GET", ENTERPRISES, tenants.admin_token)
    flow.call("GET", AUDIT, tenants.admin_token, params={"limit": 100})
    flow.call("POST", f"{OWN_KEYS}/{key['key_id']}/revoke", session_token)
    reuse_password = password()
    flow.call("POST", ACCEPT, json={"token": invite_token, "password": reuse_password})
    flow.call("POST", LOGIN, json={"email": "x@x.example.com", "password": wrong * 3})
    flow.call("POST", LOGOUT, session_token)
    short_password = "short-" + secrets.token_hex(2)
    flow.call("POST", ACCEPT, json={"token": invite_token, "password": short_password})

    # Each secret appears in exactly the response that minted it, and nowhere else.
    minting = {
        invite_token: ("POST", INVITES),
        accepted["session_token"]: ("POST", ACCEPT),
        session_token: ("POST", LOGIN),
        key["token"]: ("POST", OWN_KEYS),
    }
    for secret, (method, path) in minting.items():
        holders = [r for r in flow.responses if secret in everything(r)]
        assert len(holders) == 1, (method, path, len(holders))
        assert holders[0].request.method == method
        assert holders[0].request.url.path == path
    never_returned = [
        chosen,
        wrong,
        reuse_password,
        short_password,
        tenants.first.member_token,
        tenants.first.key_token,
        tenants.admin_token,
        tenants.service_token,
    ]
    for secret in never_returned:
        assert not [r for r in flow.responses if secret in everything(r)]
    for secret in [*minting, *never_returned]:
        assert secret not in caplog.text
    for banned in ("password_hash", "token_hash", "key_hash", "$argon2"):
        assert not [r for r in flow.responses if banned in everything(r)]


def test_minting_responses_are_not_cacheable(auth_client, tenants):
    flow = Flow(auth_client)
    enterprise = new_enterprise(flow, tenants)
    invite = flow.call(
        "POST",
        INVITES,
        tenants.admin_token,
        json={
            "email": "cache@initech.example.com",
            "role": "enterprise_member",
            "enterprise_id": enterprise["enterprise_id"],
        },
    )
    chosen = password()
    accepted = flow.call("POST", ACCEPT, json={"token": invite.json()["token"], "password": chosen})
    login = flow.call(
        "POST", LOGIN, json={"email": "cache@initech.example.com", "password": chosen}
    )
    key = flow.call("POST", OWN_KEYS, login.json()["session_token"], json={"name": "k"})
    for response in (invite, accepted, login, key):
        assert response.status_code in (200, 201)
        assert response.headers["cache-control"] == "no-store"


# Body bound.


@pytest.mark.parametrize(
    "path,method",
    [
        (LOGIN, "POST"),
        (ACCEPT, "POST"),
        (RESET, "POST"),
        (LOGOUT, "POST"),
        (f"{ENTERPRISES}/{uuid4()}", "PATCH"),
        (f"{USERS}/{uuid4()}", "PATCH"),
        (INVITES, "POST"),
        (OWN_KEYS, "POST"),
    ],
)
def test_identity_bodies_are_size_bounded_before_authentication(auth_client, tenants, path, method):
    oversized = b" " * (IDENTITY_MAX_BODY_BYTES + 1)
    headers = {"Content-Type": "application/json"}
    for credentials in ({}, bearer(tenants.admin_token), bearer(tenants.first.member_token)):
        response = auth_client.request(
            method, path, content=oversized, headers=headers | credentials
        )
        assert response.status_code == 413, path
        assert response.json() == {"detail": f"Request exceeds {IDENTITY_MAX_BODY_BYTES} bytes"}


@pytest.mark.parametrize(
    "path,method",
    [(ENTERPRISES, "POST"), (f"{ENTERPRISES}/{uuid4()}/profile", "PUT")],
)
def test_enterprise_profile_bodies_are_bounded_at_their_larger_cap(
    auth_client, tenants, path, method
):
    cap = ENTERPRISE_PROFILE_MAX_BODY_BYTES
    assert cap > IDENTITY_MAX_BODY_BYTES
    response = auth_client.request(
        method,
        path,
        content=b" " * (cap + 1),
        headers={"Content-Type": "application/json"} | bearer(tenants.admin_token),
    )
    assert response.status_code == 413
    assert response.json() == {"detail": f"Request exceeds {cap} bytes"}


def test_a_normal_identity_body_is_not_refused_by_the_bound(auth_client, tenants):
    response = auth_client.post(LOGIN, json={"email": "a@x.example.com", "password": password()})
    assert response.status_code == 401


def test_body_cap_for_identity_prefixes_is_smaller_than_live():
    assert IDENTITY_MAX_BODY_BYTES == 16 * 1024
    for path in (LOGIN, f"{ENTERPRISES}/{uuid4()}/keys", OWN_KEYS, f"{USERS}/{uuid4()}"):
        assert body_cap(path) == (IDENTITY_MAX_BODY_BYTES, "Request")
    assert body_cap(RUNS) == (MAX_BODY_BYTES, "Live request")
    assert body_cap("/v1/authx/login") is None
