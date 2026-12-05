"""Revoking a deactivated user's keys, signing a user out everywhere and changing a password.

Runs against isolated PostgreSQL schemas through the HTTP API in `required` auth mode. Every
credential is generated at runtime; no test uses a fixed password or token.
"""

import json
import secrets
import threading
from uuid import uuid4

import pytest
from agentwatch_worker import identity_store
from agentwatch_worker.identity_limits import LOGIN_FAILURE_LIMIT
from agentwatch_worker.identity_store import (
    ConflictIdentityError,
    IdentityStore,
    ResetInvalidError,
    SessionInvalidError,
)
from test_tenancy_live import bearer

ME = "/v1/auth/me"
LOGIN = "/v1/auth/login"
CHANGE_PASSWORD = "/v1/auth/change-password"
RESET_PASSWORD = "/v1/auth/reset-password"
OWN_KEYS = "/v1/enterprise/keys"
RUNS = "/v1/live/runs"
WRONG_CURRENT = {"detail": "Current password is incorrect"}
UNCHANGED_PASSWORD = {"detail": "new password must differ from the current password"}
INVALID_RESET = {"detail": "Reset link is invalid or expired"}


def fresh_password() -> str:
    return secrets.token_urlsafe(18)


def user_path(user_id) -> str:
    return f"/v1/admin/users/{user_id}"


def sessions_path(user_id) -> str:
    return f"/v1/admin/users/{user_id}/sessions/revoke"


def run_sql(client, statement, params=()):
    with client.app.state.store.connect() as conn:
        cursor = conn.execute(statement, params)
        return cursor.fetchall() if cursor.description else []


def audit_rows(client, action):
    return run_sql(
        client, "SELECT * FROM audit_events WHERE action=%s ORDER BY event_id", (action,)
    )


def onboard(identity: IdentityStore, admin_id, enterprise_id, email):
    """A member with a known password; returns (user, password, first session token)."""
    password = fresh_password()
    invite = identity.create_invite(admin_id, email, "enterprise_member", enterprise_id)
    session = identity.accept_invite(invite["token"], password)
    return session["user"], password, session["session_token"]


def sign_in(client, email, password) -> str:
    response = client.post(LOGIN, json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["session_token"]


def create_own_key(client, member_token, name) -> str:
    response = client.post(OWN_KEYS, json={"name": name}, headers=bearer(member_token))
    assert response.status_code == 201, response.text
    return response.json()["token"]


def ingest_status(client, token, registration) -> int:
    """Register a live run as the SDK does; the status shows whether the key still works."""
    body = registration | {"request_id": str(uuid4())}
    return client.post(RUNS, json=body, headers=bearer(token)).status_code


@pytest.fixture
def pat(auth_client, tenants):
    """A member of the first enterprise who has created two SDK keys of their own."""
    user, password, session = onboard(
        tenants.identity, tenants.admin_id, tenants.first.enterprise_id, "pat@acme.example.com"
    )
    keys = [create_own_key(auth_client, session, name) for name in ("ci", "batch")]
    return {"user": user, "password": password, "session": session, "keys": keys}


# X1: deactivating a user can revoke the SDK keys they created.


def test_deactivating_with_revoke_keys_stops_the_creators_keys(
    auth_client, tenants, pat, registration
):
    already_revoked = create_own_key(auth_client, pat["session"], "old")
    old_id = run_sql(auth_client, "SELECT key_id FROM api_keys WHERE name='old'")[0]["key_id"]
    tenants.identity.revoke_key(pat["user"]["user_id"], old_id, None)
    for key in pat["keys"]:
        assert ingest_status(auth_client, key, registration) == 201

    response = auth_client.patch(
        user_path(pat["user"]["user_id"]),
        json={"status": "deactivated", "revoke_keys": True},
        headers=bearer(tenants.admin_token),
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "deactivated"
    assert response.json()["keys_revoked"] == 2
    for key in pat["keys"]:
        assert ingest_status(auth_client, key, registration) == 401
    assert ingest_status(auth_client, already_revoked, registration) == 401
    # Keys with another creator, in this enterprise or another, keep working.
    assert ingest_status(auth_client, tenants.first.key_token, registration) == 201
    assert ingest_status(auth_client, tenants.second.key_token, registration) == 201
    # One key.revoked per key this change revoked, by the admin; the earlier revoke is not
    # repeated.
    revoked = [r for r in audit_rows(auth_client, "key.revoked") if r["detail"].get("reason")]
    assert len(revoked) == 2
    assert {r["actor_user_id"] for r in revoked} == {tenants.admin_id}
    assert {r["enterprise_id"] for r in revoked} == {tenants.first.enterprise_id}
    assert {r["detail"]["reason"] for r in revoked} == {"creator_deactivated"}
    assert {r["detail"]["name"] for r in revoked} == {"ci", "batch"}
    status = audit_rows(auth_client, "user.status_changed")[-1]
    assert status["detail"] == {"from": "active", "to": "deactivated", "keys_revoked": 2}
    assert not any(key in json.dumps(revoked, default=str) for key in pat["keys"])


def test_deactivating_without_revoke_keys_keeps_the_keys_working(
    auth_client, tenants, pat, registration
):
    response = auth_client.patch(
        user_path(pat["user"]["user_id"]),
        json={"status": "deactivated"},
        headers=bearer(tenants.admin_token),
    )

    assert response.status_code == 200, response.text
    assert response.json()["keys_revoked"] == 0
    for key in pat["keys"]:
        assert ingest_status(auth_client, key, registration) == 201
    # The user's own session is still revoked.
    assert auth_client.get(ME, headers=bearer(pat["session"])).status_code == 401
    assert audit_rows(auth_client, "user.status_changed")[-1]["detail"] == {
        "from": "active",
        "to": "deactivated",
    }
    assert not [r for r in audit_rows(auth_client, "key.revoked") if r["detail"].get("reason")]


def test_revoke_keys_is_refused_when_reactivating(auth_client, tenants, pat, registration):
    tenants.identity.set_user_status(tenants.admin_id, pat["user"]["user_id"], "deactivated")

    response = auth_client.patch(
        user_path(pat["user"]["user_id"]),
        json={"status": "active", "revoke_keys": True},
        headers=bearer(tenants.admin_token),
    )

    assert response.status_code == 422
    assert "revoke_keys" in response.json()["detail"]
    assert (
        run_sql(
            auth_client, "SELECT status FROM users WHERE user_id=%s", (pat["user"]["user_id"],)
        )[0]["status"]
        == "deactivated"
    )
    assert ingest_status(auth_client, pat["keys"][0], registration) == 201


def test_reactivating_does_not_restore_revoked_keys(auth_client, tenants, pat, registration):
    user_id = pat["user"]["user_id"]
    tenants.identity.set_user_status(tenants.admin_id, user_id, "deactivated", revoke_keys=True)

    response = auth_client.patch(
        user_path(user_id), json={"status": "active"}, headers=bearer(tenants.admin_token)
    )

    assert response.status_code == 200
    assert ingest_status(auth_client, pat["keys"][0], registration) == 401


def test_key_revocation_rolls_back_with_the_deactivation(
    auth_client, tenants, pat, registration, monkeypatch
):
    real_record = IdentityStore.record

    def failing_record(conn, action, **kwargs):
        if action == "user.status_changed":
            raise RuntimeError("simulated audit failure")
        real_record(conn, action, **kwargs)

    monkeypatch.setattr(IdentityStore, "record", staticmethod(failing_record))
    with pytest.raises(RuntimeError):
        tenants.identity.set_user_status(
            tenants.admin_id, pat["user"]["user_id"], "deactivated", revoke_keys=True
        )
    monkeypatch.setattr(IdentityStore, "record", staticmethod(real_record))

    # Nothing of the failed change took effect: user, session, keys and audit are unchanged.
    assert auth_client.get(ME, headers=bearer(pat["session"])).status_code == 200
    for key in pat["keys"]:
        assert ingest_status(auth_client, key, registration) == 201
    assert not [r for r in audit_rows(auth_client, "key.revoked") if r["detail"].get("reason")]


def active_key_names(client, user_id) -> set[str]:
    rows = run_sql(
        client,
        "SELECT name FROM api_keys WHERE created_by=%s AND revoked_at IS NULL",
        (user_id,),
    )
    return {row["name"] for row in rows}


def test_a_deactivated_user_cannot_create_a_key(auth_client, tenants, pat):
    user_id = pat["user"]["user_id"]
    tenants.identity.set_user_status(tenants.admin_id, user_id, "deactivated")

    with pytest.raises(ConflictIdentityError):
        tenants.identity.create_key(user_id, tenants.first.enterprise_id, "late")

    assert "late" not in active_key_names(auth_client, user_id)
    assert not [r for r in audit_rows(auth_client, "key.created") if r["detail"]["name"] == "late"]


def test_a_key_created_during_a_deactivation_is_revoked_with_the_others(
    auth_client, tenants, pat, monkeypatch
):
    """A key whose creation passed the user check before the deactivation must not survive it."""
    user_id = pat["user"]["user_id"]
    checked = threading.Event()
    proceed = threading.Event()
    real_hash_token = identity_store.hash_token
    creator = threading.current_thread()

    def hash_then_wait(token):
        # Only the key creation pauses: it hashes its token after the user check and before
        # the insert. Calls from this test's own thread are not paused.
        if threading.current_thread() is not creator and not checked.is_set():
            checked.set()
            assert proceed.wait(timeout=30)
        return real_hash_token(token)

    monkeypatch.setattr(identity_store, "hash_token", hash_then_wait)
    outcome: dict[str, object] = {}

    def create_late_key():
        outcome["key"] = tenants.identity.create_key(user_id, tenants.first.enterprise_id, "late")

    def deactivate():
        outcome["user"] = tenants.identity.set_user_status(
            tenants.admin_id, user_id, "deactivated", revoke_keys=True
        )

    create_thread = threading.Thread(target=create_late_key)
    create_thread.start()
    assert checked.wait(timeout=30)
    deactivate_thread = threading.Thread(target=deactivate)
    deactivate_thread.start()
    # With FOR SHARE on the creator the deactivation waits for the key; without it, it commits
    # now and the key inserted afterwards survives.
    deactivate_thread.join(timeout=2)
    proceed.set()
    create_thread.join(timeout=30)
    deactivate_thread.join(timeout=30)

    assert not create_thread.is_alive()
    assert not deactivate_thread.is_alive()
    assert "key" in outcome
    assert outcome["user"]["keys_revoked"] == 3
    assert active_key_names(auth_client, user_id) == set()


# X2: an admin signs a user out everywhere.


def test_sign_out_everywhere_ends_every_session_of_the_user(auth_client, tenants, pat):
    user_id = pat["user"]["user_id"]
    second = sign_in(auth_client, "pat@acme.example.com", pat["password"])
    reset = tenants.identity.create_password_reset(tenants.admin_id, user_id)

    response = auth_client.post(sessions_path(user_id), headers=bearer(tenants.admin_token))

    assert response.status_code == 200, response.text
    assert response.json()["user_id"] == str(user_id)
    assert response.json()["sessions_revoked"] == 2
    for token in (pat["session"], second):
        assert auth_client.get(ME, headers=bearer(token)).status_code == 401
    # Other users keep their sessions; the user stays active and may sign in again; SDK keys
    # and a pending reset link are untouched.
    assert auth_client.get(ME, headers=bearer(tenants.first.member_token)).status_code == 200
    assert auth_client.get(ME, headers=bearer(tenants.admin_token)).status_code == 200
    assert response.json()["status"] == "active"
    sign_in(auth_client, "pat@acme.example.com", pat["password"])
    tenants.identity.reset_password(reset["token"], fresh_password())
    event = audit_rows(auth_client, "user.sessions_revoked")[-1]
    assert event["actor_user_id"] == tenants.admin_id
    assert event["enterprise_id"] == tenants.first.enterprise_id
    assert event["target"] == str(user_id)
    assert event["detail"] == {"sessions_revoked": 2}


def test_sign_out_everywhere_without_sessions_still_audits(auth_client, tenants, pat):
    user_id = pat["user"]["user_id"]
    tenants.identity.set_user_status(tenants.admin_id, user_id, "deactivated")

    response = auth_client.post(sessions_path(user_id), headers=bearer(tenants.admin_token))

    assert response.status_code == 200
    assert response.json()["sessions_revoked"] == 0
    assert audit_rows(auth_client, "user.sessions_revoked")[-1]["detail"] == {"sessions_revoked": 0}


def test_sign_out_everywhere_for_an_unknown_user_is_404(auth_client, tenants):
    response = auth_client.post(
        sessions_path("00000000-0000-4000-8000-000000000000"),
        headers=bearer(tenants.admin_token),
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}
    assert audit_rows(auth_client, "user.sessions_revoked") == []


# X3: a signed-in user changes their own password.


def change(client, token, current, new):
    return client.post(
        CHANGE_PASSWORD,
        json={"current_password": current, "new_password": new},
        headers=bearer(token),
    )


def test_change_password_keeps_this_session_and_ends_the_others(auth_client, tenants, pat):
    other = sign_in(auth_client, "pat@acme.example.com", pat["password"])
    new_password = fresh_password()

    response = change(auth_client, pat["session"], pat["password"], new_password)

    assert response.status_code == 200, response.text
    assert response.json() == {"other_sessions_revoked": 1}
    assert response.headers["cache-control"] == "no-store"
    assert auth_client.get(ME, headers=bearer(pat["session"])).status_code == 200
    assert auth_client.get(ME, headers=bearer(other)).status_code == 401
    old = auth_client.post(
        LOGIN, json={"email": "pat@acme.example.com", "password": pat["password"]}
    )
    assert old.status_code == 401
    sign_in(auth_client, "pat@acme.example.com", new_password)
    # SDK keys and other users are untouched.
    assert auth_client.get(ME, headers=bearer(tenants.first.member_token)).status_code == 200
    event = audit_rows(auth_client, "password.changed")[-1]
    assert event["actor_user_id"] == pat["user"]["user_id"]
    assert event["enterprise_id"] == tenants.first.enterprise_id
    assert event["target"] == str(pat["user"]["user_id"])
    assert event["detail"] == {"other_sessions_revoked": 1}
    audit_text = json.dumps(run_sql(auth_client, "SELECT * FROM audit_events"), default=str)
    assert pat["password"] not in audit_text
    assert new_password not in audit_text


def test_wrong_current_password_is_rejected_and_counted(auth_client, tenants, pat):
    other = sign_in(auth_client, "pat@acme.example.com", pat["password"])
    attempted = fresh_password()

    response = change(auth_client, pat["session"], "not-the-password-" + "0" * 4, attempted)

    assert response.status_code == 400
    assert response.json() == WRONG_CURRENT
    assert attempted not in response.text
    # Nothing changed: both sessions live, the old password still signs in.
    assert auth_client.get(ME, headers=bearer(pat["session"])).status_code == 200
    assert auth_client.get(ME, headers=bearer(other)).status_code == 200
    sign_in(auth_client, "pat@acme.example.com", pat["password"])
    assert audit_rows(auth_client, "password.changed") == []
    failure = audit_rows(auth_client, "login.failed")[-1]
    assert failure["target"] == "pat@acme.example.com"
    assert failure["actor_user_id"] == pat["user"]["user_id"]
    assert failure["detail"] == {"via": "change_password"}


def test_wrong_current_passwords_share_the_sign_in_lockout(auth_client, tenants, pat):
    for _ in range(LOGIN_FAILURE_LIMIT):
        assert (
            change(auth_client, pat["session"], "wrong-password-00", fresh_password()).status_code
            == 400
        )

    # The next attempt is refused before verifying, even with the right password, and sign-in
    # for the same email is locked out too.
    locked = change(auth_client, pat["session"], pat["password"], fresh_password())
    assert locked.status_code == 429
    assert "retry-after" in locked.headers
    # The lockout is checked before the unchanged-password rule.
    assert change(auth_client, pat["session"], pat["password"], pat["password"]).status_code == 429
    refused = auth_client.post(
        LOGIN, json={"email": "pat@acme.example.com", "password": pat["password"]}
    )
    assert refused.status_code == 429
    assert audit_rows(auth_client, "password.changed") == []
    # The session itself is not ended by the lockout.
    assert auth_client.get(ME, headers=bearer(pat["session"])).status_code == 200


def test_change_password_validates_the_body_without_echoing_it(auth_client, pat):
    short = "s" * 11
    too_short = change(auth_client, pat["session"], pat["password"], short)
    assert too_short.status_code == 422
    assert short not in too_short.text
    assert pat["password"] not in too_short.text
    extra = auth_client.post(
        CHANGE_PASSWORD,
        json={"current_password": pat["password"], "new_password": fresh_password(), "x": 1},
        headers=bearer(pat["session"]),
    )
    assert extra.status_code == 422
    assert audit_rows(auth_client, "password.changed") == []


def test_only_a_session_can_change_a_password(auth_client, tenants, pat):
    body = {"current_password": pat["password"], "new_password": fresh_password()}
    assert auth_client.post(CHANGE_PASSWORD, json=body).status_code == 401
    for token in (pat["keys"][0], tenants.service_token):
        refused = auth_client.post(CHANGE_PASSWORD, json=body, headers=bearer(token))
        assert refused.status_code == 403
    assert (
        auth_client.post(
            CHANGE_PASSWORD, json=body, headers=bearer("aw_sess_" + "x" * 43)
        ).status_code
        == 401
    )


def test_platform_admin_can_change_their_own_password(auth_client, tenants):
    password = fresh_password()
    tenants.identity.create_platform_admin("ops@platform.example.com", password)
    token = sign_in(auth_client, "ops@platform.example.com", password)
    new_password = fresh_password()

    response = change(auth_client, token, password, new_password)

    assert response.status_code == 200, response.text
    assert response.json() == {"other_sessions_revoked": 0}
    sign_in(auth_client, "ops@platform.example.com", new_password)


def test_change_password_expires_a_pending_reset_link(auth_client, tenants, pat):
    user_id = pat["user"]["user_id"]
    reset = tenants.identity.create_password_reset(tenants.admin_id, user_id)
    new_password = fresh_password()

    assert change(auth_client, pat["session"], pat["password"], new_password).status_code == 200

    # Whoever holds the link issued before the change can no longer set a password.
    refused = auth_client.post(
        RESET_PASSWORD, json={"token": reset["token"], "password": fresh_password()}
    )
    assert refused.status_code == 400
    assert refused.json() == INVALID_RESET
    with pytest.raises(ResetInvalidError):
        tenants.identity.reset_password(reset["token"], fresh_password())
    sign_in(auth_client, "pat@acme.example.com", new_password)
    assert auth_client.get(ME, headers=bearer(pat["session"])).status_code == 200
    assert audit_rows(auth_client, "password.reset") == []
    # A link issued after the change works.
    later = tenants.identity.create_password_reset(tenants.admin_id, user_id)
    tenants.identity.reset_password(later["token"], fresh_password())


def test_a_refused_password_change_keeps_the_reset_link(auth_client, tenants, pat):
    reset = tenants.identity.create_password_reset(tenants.admin_id, pat["user"]["user_id"])

    wrong = change(auth_client, pat["session"], "not-the-password-" + "0" * 4, fresh_password())
    unchanged = change(auth_client, pat["session"], pat["password"], pat["password"])

    assert wrong.status_code == 400
    assert unchanged.status_code == 422
    tenants.identity.reset_password(reset["token"], fresh_password())


@pytest.mark.parametrize("expired_by", ["password change", "newer reset link"])
def test_a_reset_begun_before_its_link_expired_is_refused(
    auth_client, tenants, pat, monkeypatch, expired_by
):
    """A reset whose transaction began before the link was expired must not win afterwards.

    The reset pauses after its first, unlocked read of the link and before it takes the
    per-email lock, so its transaction (and its now()) starts before the expiring one.
    """
    user_id = pat["user"]["user_id"]
    old = tenants.identity.create_password_reset(tenants.admin_id, user_id)
    read = threading.Event()
    proceed = threading.Event()
    real_login_key = identity_store.login_key
    main = threading.current_thread()

    def key_then_wait(email):
        if threading.current_thread() is not main and not read.is_set():
            read.set()
            assert proceed.wait(timeout=30)
        return real_login_key(email)

    monkeypatch.setattr(identity_store, "login_key", key_then_wait)
    outcome: dict[str, object] = {}

    def reset_with_old_link():
        try:
            outcome["session"] = tenants.identity.reset_password(old["token"], fresh_password())
        except ResetInvalidError as error:  # the expected refusal, asserted below
            outcome["error"] = error

    reset_thread = threading.Thread(target=reset_with_old_link)
    reset_thread.start()
    assert read.wait(timeout=30)
    new_password = fresh_password()
    newer = None
    if expired_by == "password change":
        tenants.identity.change_password(pat["session"], pat["password"], new_password)
    else:
        newer = tenants.identity.create_password_reset(tenants.admin_id, user_id)
    proceed.set()
    reset_thread.join(timeout=30)

    assert not reset_thread.is_alive()
    assert "session" not in outcome
    assert isinstance(outcome["error"], ResetInvalidError)
    assert audit_rows(auth_client, "password.reset") == []
    if newer is None:
        sign_in(auth_client, "pat@acme.example.com", new_password)
    else:
        tenants.identity.reset_password(newer["token"], fresh_password())


def test_a_new_password_equal_to_the_current_one_is_refused(auth_client, tenants, pat):
    other = sign_in(auth_client, "pat@acme.example.com", pat["password"])

    response = change(auth_client, pat["session"], pat["password"], pat["password"])

    assert response.status_code == 422
    assert response.json() == UNCHANGED_PASSWORD
    assert pat["password"] not in response.text
    # Nothing changed and nothing was counted toward the lockout.
    assert auth_client.get(ME, headers=bearer(other)).status_code == 200
    assert audit_rows(auth_client, "password.changed") == []
    assert audit_rows(auth_client, "login.failed") == []
    with pytest.raises(ValueError, match="must differ"):
        tenants.identity.change_password(pat["session"], pat["password"], pat["password"])
    # The session is checked first: an unknown token is still refused as not signed in.
    with pytest.raises(SessionInvalidError):
        tenants.identity.change_password("aw_sess_" + "x" * 43, pat["password"], pat["password"])


def test_change_password_with_a_session_revoked_meanwhile_is_refused(auth_client, tenants, pat):
    tenants.identity.revoke_user_sessions(tenants.admin_id, pat["user"]["user_id"])
    with pytest.raises(SessionInvalidError):
        tenants.identity.change_password(pat["session"], pat["password"], fresh_password())
    sign_in(auth_client, "pat@acme.example.com", pat["password"])
