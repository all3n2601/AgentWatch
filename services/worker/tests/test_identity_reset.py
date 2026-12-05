"""Admin-issued password reset: store behaviour, HTTP routes and the 0008 migration.

Every credential is generated at runtime; no test uses a fixed password or token.
"""

import json
import os
import secrets
import threading
from importlib.resources import files
from uuid import uuid4

import psycopg
import pytest
from agentwatch_worker import identity_store
from agentwatch_worker.credentials import hash_token
from agentwatch_worker.identity_limits import INVITE_SECONDS, LOGIN_FAILURE_LIMIT
from agentwatch_worker.identity_store import (
    AuthFailedError,
    ConflictIdentityError,
    IdentityStore,
    InviteInvalidError,
    NotFoundError,
    RateLimitedError,
    ResetInvalidError,
)
from psycopg import sql
from psycopg.conninfo import make_conninfo
from test_tenancy_live import bearer

RESET = "/v1/auth/reset-password"
ACCEPT = "/v1/auth/accept-invite"
LOGIN = "/v1/auth/login"
ME = "/v1/auth/me"
INVALID_RESET = {"detail": "Reset link is invalid or expired"}
INVALID_INVITE = {"detail": "Invite is invalid or expired"}


def fresh_password() -> str:
    return secrets.token_urlsafe(18)


@pytest.fixture
def identity(client):
    return IdentityStore(client.app.state.store)


@pytest.fixture
def admin(identity):
    return identity.create_platform_admin("root@example.com", fresh_password())


@pytest.fixture
def enterprise(identity, admin):
    return identity.create_enterprise(admin["user_id"], "Acme Corp", "acme")


@pytest.fixture
def member_password():
    return fresh_password()


@pytest.fixture
def member(identity, admin, enterprise, member_password):
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    return identity.accept_invite(invite["token"], member_password)["user"]


def run_sql(client, statement, params=()):
    with client.app.state.store.connect() as conn:
        cursor = conn.execute(statement, params)
        return cursor.fetchall() if cursor.description else []


def audit_actions(client) -> list[str]:
    return [row["action"] for row in run_sql(client, "SELECT action FROM audit_events ORDER BY 1")]


def test_reset_issues_single_use_token_and_revokes_sessions(
    client, identity, admin, member, member_password
):
    first = identity.login("a@x.com", member_password)
    second = identity.login("a@x.com", member_password)

    reset = identity.create_password_reset(admin["user_id"], member["user_id"])
    assert reset["token"].startswith("aw_inv_")
    assert reset["email"] == "a@x.com"
    new_password = fresh_password()
    session = identity.reset_password(reset["token"], new_password)

    assert session["user"]["user_id"] == member["user_id"]
    assert session["session_token"].startswith("aw_sess_")
    with pytest.raises(AuthFailedError):
        identity.login("a@x.com", member_password)
    identity.login("a@x.com", new_password)
    # Every earlier session of the user is revoked; the one the reset opened works.
    assert identity.resolve_session(first["session_token"]) is None
    assert identity.resolve_session(second["session_token"]) is None
    assert identity.resolve_session(session["session_token"])["user_id"] == member["user_id"]
    # The token is single use.
    with pytest.raises(ResetInvalidError):
        identity.reset_password(reset["token"], fresh_password())
    actions = audit_actions(client)
    assert actions.count("password.reset_requested") == 1
    assert actions.count("password.reset") == 1
    requested = run_sql(
        client, "SELECT * FROM audit_events WHERE action='password.reset_requested'"
    )[0]
    assert requested["actor_user_id"] == admin["user_id"]
    assert requested["target"] == str(member["user_id"])
    done = run_sql(client, "SELECT * FROM audit_events WHERE action='password.reset'")[0]
    assert done["actor_user_id"] == member["user_id"]
    assert done["enterprise_id"] == member["enterprise_id"]
    assert done["target"] == str(member["user_id"])
    # No secret reaches the audit log.
    audit_text = json.dumps(
        run_sql(client, "SELECT action, target, detail FROM audit_events"), default=str
    )
    for secret in (reset["token"], new_password, member_password):
        assert secret not in audit_text


def test_reset_stores_only_the_token_hash(client, identity, admin, member):
    reset = identity.create_password_reset(admin["user_id"], member["user_id"])

    rows = run_sql(
        client,
        "SELECT token_hash, purpose, user_id FROM invites WHERE purpose='password_reset'",
    )

    assert [row["token_hash"] for row in rows] == [hash_token(reset["token"])]
    assert rows[0]["user_id"] == member["user_id"]


def test_reset_token_expires_after_7_days(client, identity, admin, member):
    assert INVITE_SECONDS == 7 * 24 * 3600
    reset = identity.create_password_reset(admin["user_id"], member["user_id"])
    window = run_sql(
        client,
        "SELECT expires_at - created_at AS lifetime FROM invites WHERE token_hash=%s",
        (hash_token(reset["token"]),),
    )[0]["lifetime"]
    assert window.total_seconds() == INVITE_SECONDS

    run_sql(
        client,
        "UPDATE invites SET expires_at = now() - interval '1 second' WHERE token_hash=%s",
        (hash_token(reset["token"]),),
    )

    with pytest.raises(ResetInvalidError):
        identity.reset_password(reset["token"], fresh_password())


def test_reset_for_deactivated_user_is_409(identity, admin, member):
    identity.set_user_status(admin["user_id"], member["user_id"], "deactivated")

    with pytest.raises(ConflictIdentityError):
        identity.create_password_reset(admin["user_id"], member["user_id"])


def test_reset_for_unknown_user_is_not_found(identity, admin):
    with pytest.raises(NotFoundError):
        identity.create_password_reset(admin["user_id"], uuid4())


def test_reset_for_a_user_of_a_suspended_enterprise_is_refused(identity, admin, enterprise, member):
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "suspended")

    with pytest.raises(ConflictIdentityError):
        identity.create_password_reset(admin["user_id"], member["user_id"])


def test_invites_and_resets_a_deactivated_admin_issued_stop_working(
    client, identity, admin, enterprise, member
):
    second = identity.create_platform_admin("second@example.com", fresh_password())
    takeover = identity.create_invite(second["user_id"], "new@example.com", "platform_admin", None)
    enterprise_invite = identity.create_invite(
        second["user_id"], "b@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    reset = identity.create_password_reset(second["user_id"], member["user_id"])
    surviving = identity.create_invite(
        admin["user_id"], "c@x.com", "enterprise_member", enterprise["enterprise_id"]
    )

    identity.set_user_status(admin["user_id"], second["user_id"], "deactivated")

    for invite in (takeover, enterprise_invite):
        with pytest.raises(InviteInvalidError):
            identity.accept_invite(invite["token"], fresh_password())
    with pytest.raises(ResetInvalidError):
        identity.reset_password(reset["token"], fresh_password())
    # Reactivating the admin does not revive what they issued before.
    identity.set_user_status(admin["user_id"], second["user_id"], "active")
    with pytest.raises(InviteInvalidError):
        identity.accept_invite(takeover["token"], fresh_password())
    # An invite from another admin is untouched.
    assert identity.accept_invite(surviving["token"], fresh_password())["user"]["email"] == (
        "c@x.com"
    )


def test_an_invite_whose_creator_is_deactivated_is_refused_even_if_still_unexpired(
    client, identity, admin, enterprise
):
    second = identity.create_platform_admin("second@example.com", fresh_password())
    invite = identity.create_invite(
        second["user_id"], "b@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    # Deactivate without going through set_user_status, so no expiry is applied to the invite.
    run_sql(client, "UPDATE users SET status='deactivated' WHERE user_id=%s", (second["user_id"],))
    with pytest.raises(InviteInvalidError):
        identity.accept_invite(invite["token"], fresh_password())
    assert run_sql(client, "SELECT count(*) AS n FROM users WHERE email='b@x.com'")[0]["n"] == 0


def test_token_issued_before_deactivation_stops_working(
    client, identity, admin, member, member_password
):
    reset = identity.create_password_reset(admin["user_id"], member["user_id"])
    identity.set_user_status(admin["user_id"], member["user_id"], "deactivated")

    with pytest.raises(ResetInvalidError):
        identity.reset_password(reset["token"], fresh_password())

    # The rejected attempt changed nothing: no password.reset event, the token is not consumed.
    assert "password.reset" not in audit_actions(client)
    assert (
        run_sql(client, "SELECT accepted_at FROM invites WHERE purpose='password_reset'")[0][
            "accepted_at"
        ]
        is None
    )
    identity.set_user_status(admin["user_id"], member["user_id"], "active")
    identity.login("a@x.com", member_password)
    # Reactivation does not revive the link issued before the deactivation.
    with pytest.raises(ResetInvalidError):
        identity.reset_password(reset["token"], fresh_password())


def test_reset_token_stays_dead_after_suspending_and_reactivating_the_enterprise(
    client, identity, admin, enterprise, member, member_password
):
    reset = identity.create_password_reset(admin["user_id"], member["user_id"])
    pending_invite = identity.create_invite(
        admin["user_id"], "b@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "suspended")
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "active")

    with pytest.raises(ResetInvalidError):
        identity.reset_password(reset["token"], fresh_password())
    with pytest.raises(InviteInvalidError):
        identity.accept_invite(pending_invite["token"], fresh_password())
    identity.login("a@x.com", member_password)
    # A link issued after reactivation works.
    fresh = identity.create_password_reset(admin["user_id"], member["user_id"])
    assert identity.reset_password(fresh["token"], fresh_password())["user"]["email"] == "a@x.com"


def test_suspending_one_enterprise_leaves_other_enterprises_links_usable(
    identity, admin, enterprise, member
):
    other = identity.create_enterprise(admin["user_id"], "Other Corp", "other")
    invite = identity.create_invite(
        admin["user_id"], "c@x.com", "enterprise_member", other["enterprise_id"]
    )
    other_user = identity.accept_invite(invite["token"], fresh_password())["user"]
    reset = identity.create_password_reset(admin["user_id"], other_user["user_id"])

    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "suspended")

    assert identity.reset_password(reset["token"], fresh_password())["user"]["email"] == "c@x.com"


def test_reset_token_is_not_an_invite_token(identity, admin, enterprise, member):
    reset = identity.create_password_reset(admin["user_id"], member["user_id"])
    invite = identity.create_invite(
        admin["user_id"], "b@x.com", "enterprise_member", enterprise["enterprise_id"]
    )

    with pytest.raises(InviteInvalidError):
        identity.accept_invite(reset["token"], fresh_password())
    with pytest.raises(ResetInvalidError):
        identity.reset_password(invite["token"], fresh_password())

    # Neither wrong-purpose attempt consumed anything: both tokens still do their own job.
    identity.reset_password(reset["token"], fresh_password())
    assert identity.accept_invite(invite["token"], fresh_password())["user"]["email"] == "b@x.com"


def test_rejected_new_password_does_not_consume_the_token(identity, admin, member):
    reset = identity.create_password_reset(admin["user_id"], member["user_id"])

    with pytest.raises(ValueError, match="at least"):
        identity.reset_password(reset["token"], "short")

    identity.reset_password(reset["token"], fresh_password())


def test_a_newer_reset_supersedes_the_older_token(identity, admin, member):
    older = identity.create_password_reset(admin["user_id"], member["user_id"])
    newer = identity.create_password_reset(admin["user_id"], member["user_id"])

    with pytest.raises(ResetInvalidError):
        identity.reset_password(older["token"], fresh_password())
    identity.reset_password(newer["token"], fresh_password())


def test_admin_can_be_reset_and_still_signs_in_after_a_lockout(client, identity, admin):
    # The failure lockout is counted from append-only audit rows, so a reset cannot clear it;
    # the reset still hands the user a working session directly.
    for _ in range(LOGIN_FAILURE_LIMIT):
        with pytest.raises(AuthFailedError):
            identity.login("root@example.com", fresh_password())
    reset = identity.create_password_reset(admin["user_id"], admin["user_id"])

    session = identity.reset_password(reset["token"], fresh_password())

    assert session["user"]["role"] == "platform_admin"
    assert identity.resolve_session(session["session_token"]) is not None


def test_reset_does_not_change_other_enterprise_users(
    client, identity, admin, member, member_password
):
    other_enterprise = identity.create_enterprise(admin["user_id"], "Globex", "globex")
    other_password = fresh_password()
    other_invite = identity.create_invite(
        admin["user_id"], "b@y.com", "enterprise_member", other_enterprise["enterprise_id"]
    )
    other = identity.accept_invite(other_invite["token"], other_password)["user"]
    other_session = identity.login("b@y.com", other_password)

    reset = identity.create_password_reset(admin["user_id"], other["user_id"])
    new_password = fresh_password()
    identity.reset_password(reset["token"], new_password)

    # User B's password changed; user A's password and sessions are untouched.
    with pytest.raises(AuthFailedError):
        identity.login("b@y.com", other_password)
    identity.login("b@y.com", new_password)
    assert identity.resolve_session(other_session["session_token"]) is None
    first = identity.login("a@x.com", member_password)
    assert identity.resolve_session(first["session_token"])["user_id"] == member["user_id"]


def test_login_in_flight_during_a_reset_does_not_keep_access(
    identity, admin, member, member_password, monkeypatch
):
    """A login that verified the old password before the reset commits must not outlive it."""
    verified = threading.Event()
    proceed = threading.Event()
    real_verify = identity_store.verify_password

    def verify_then_wait(password, stored_hash):
        result = real_verify(password, stored_hash)
        if result:
            verified.set()
            assert proceed.wait(timeout=30)
        return result

    monkeypatch.setattr(identity_store, "verify_password", verify_then_wait)
    outcome: dict[str, object] = {}

    def sign_in_with_old_password():
        try:
            outcome["session"] = identity.login("a@x.com", member_password)
        except AuthFailedError as error:  # the only acceptable refusal, asserted below
            outcome["error"] = error

    reset = identity.create_password_reset(admin["user_id"], member["user_id"])
    login_thread = threading.Thread(target=sign_in_with_old_password)
    login_thread.start()
    assert verified.wait(timeout=30)
    new_password = fresh_password()
    reset_thread = threading.Thread(
        target=lambda: outcome.__setitem__(
            "reset", identity.reset_password(reset["token"], new_password)
        )
    )
    reset_thread.start()
    # With the per-email lock the reset waits for the login; without it the reset commits now.
    reset_thread.join(timeout=2)
    proceed.set()
    login_thread.join(timeout=30)
    reset_thread.join(timeout=30)

    assert not login_thread.is_alive()
    assert not reset_thread.is_alive()
    assert "reset" in outcome
    in_flight = outcome.get("session")
    if in_flight is not None:
        assert identity.resolve_session(in_flight["session_token"]) is None
    else:
        assert isinstance(outcome["error"], AuthFailedError)
    # The reset's own session works and the new password signs in.
    assert identity.resolve_session(outcome["reset"]["session_token"]) is not None
    identity.login("a@x.com", new_password)


def test_reset_waiting_on_the_login_lock_is_rate_limited_and_keeps_the_token(
    client, identity, admin, member, monkeypatch
):
    monkeypatch.setattr(identity_store, "LOGIN_LOCK_TIMEOUT_SECONDS", 1)
    reset = identity.create_password_reset(admin["user_id"], member["user_id"])
    with client.app.state.store.connect() as holder:
        holder.execute(
            "SELECT pg_advisory_xact_lock(%s, hashtext(%s))",
            (identity_store.LOGIN_LOCK_NAMESPACE, "a@x.com"),
        )

        with pytest.raises(RateLimitedError):
            identity.reset_password(reset["token"], fresh_password())

    # The refused attempt consumed nothing.
    identity.reset_password(reset["token"], fresh_password())


# HTTP routes.


def admin_reset(auth_client, tenants, user_id):
    return auth_client.post(
        f"/v1/admin/users/{user_id}/password-reset", headers=bearer(tenants.admin_token)
    )


def test_admin_reset_route_issues_a_no_store_token(auth_client, tenants):
    response = admin_reset(auth_client, tenants, tenants.first.user_id)

    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body) == {"token", "email", "expires_at"}
    assert body["token"].startswith("aw_inv_")
    assert body["email"] == "member@acme.example.com"


def test_admin_reset_route_statuses(auth_client, tenants):
    path = f"/v1/admin/users/{tenants.first.user_id}/password-reset"
    for token in (tenants.first.member_token, tenants.second.member_token, tenants.service_token):
        refused = auth_client.post(path, headers=bearer(token))
        assert refused.status_code == 403
    assert auth_client.post(path).status_code == 401
    assert admin_reset(auth_client, tenants, uuid4()).status_code == 404
    tenants.identity.set_user_status(tenants.admin_id, tenants.first.user_id, "deactivated")
    conflict = admin_reset(auth_client, tenants, tenants.first.user_id)
    assert conflict.status_code == 409
    assert "token" not in conflict.json()


def test_reset_password_route_signs_the_user_in_and_revokes_old_sessions(auth_client, tenants):
    token = admin_reset(auth_client, tenants, tenants.first.user_id).json()["token"]
    new_password = fresh_password()

    response = auth_client.post(RESET, json={"token": token, "password": new_password})

    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["user"]["user_id"] == str(tenants.first.user_id)
    assert auth_client.get(ME, headers=bearer(tenants.first.member_token)).status_code == 401
    assert auth_client.get(ME, headers=bearer(body["session_token"])).status_code == 200
    assert (
        auth_client.post(
            LOGIN, json={"email": "member@acme.example.com", "password": new_password}
        ).status_code
        == 200
    )
    # The other enterprise's member session is untouched.
    assert auth_client.get(ME, headers=bearer(tenants.second.member_token)).status_code == 200
    # Single use.
    again = auth_client.post(RESET, json={"token": token, "password": fresh_password()})
    assert again.status_code == 400
    assert again.json() == INVALID_RESET


def test_reset_and_invite_tokens_are_not_interchangeable_over_http(auth_client, tenants):
    reset_token = admin_reset(auth_client, tenants, tenants.first.user_id).json()["token"]
    invite = auth_client.post(
        "/v1/admin/invites",
        headers=bearer(tenants.admin_token),
        json={
            "email": "new@acme.example.com",
            "role": "enterprise_member",
            "enterprise_id": str(tenants.first.enterprise_id),
        },
    ).json()["token"]

    on_accept = auth_client.post(ACCEPT, json={"token": reset_token, "password": fresh_password()})
    on_reset = auth_client.post(RESET, json={"token": invite, "password": fresh_password()})

    assert on_accept.status_code == 400
    assert on_accept.json() == INVALID_INVITE
    assert on_reset.status_code == 400
    assert on_reset.json() == INVALID_RESET


def test_reset_password_route_validates_the_body_without_echoing_it(auth_client, tenants):
    token = admin_reset(auth_client, tenants, tenants.first.user_id).json()["token"]
    short = "short-" + secrets.token_hex(2)

    response = auth_client.post(RESET, json={"token": token, "password": short})

    assert response.status_code == 422
    assert short not in response.text
    assert token not in response.text
    assert auth_client.post(RESET, json={}).status_code == 422
    extra = {"token": token, "password": fresh_password(), "user_id": str(uuid4())}
    assert auth_client.post(RESET, json=extra).status_code == 422


def test_reset_password_route_is_body_bounded_before_parsing(auth_client):
    oversized = b" " * (16 * 1024 + 1)

    response = auth_client.post(
        RESET, content=oversized, headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 413


# Migration 0008.


def migration_text(prefix: str) -> str:
    matches = [
        item
        for item in files("agentwatch_worker").joinpath("migrations").iterdir()
        if item.name.startswith(prefix) and item.name.endswith(".sql")
    ]
    assert len(matches) == 1
    return matches[0].read_text()


def test_upgrade_from_0007_keeps_existing_invites_as_invites():
    dsn = os.environ.get("AGENTWATCH_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set AGENTWATCH_TEST_DATABASE_URL for isolated PostgreSQL migration tests")
    schema = "aw_test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin_conn:
        admin_conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with psycopg.connect(
            make_conninfo(dsn, options=f"-csearch_path={schema}"), autocommit=True
        ) as conn:
            for prefix in ("0001", "0002", "0003", "0004", "0005", "0006", "0007"):
                conn.execute(migration_text(prefix), prepare=False)
            enterprise_id, user_id = uuid4(), uuid4()
            conn.execute(
                "INSERT INTO enterprises(enterprise_id, name, slug) VALUES (%s,'Acme','acme')",
                (enterprise_id,),
            )
            conn.execute(
                "INSERT INTO users(user_id, email, password_hash, role, enterprise_id) "
                "VALUES (%s,'a@x.com','hash','enterprise_member',%s)",
                (user_id, enterprise_id),
            )
            conn.execute(
                "INSERT INTO invites(token_hash, email, role, enterprise_id, expires_at) "
                "VALUES ('open','b@x.com','enterprise_member',%s, now() + interval '1 day'), "
                "('used','c@x.com','enterprise_member',%s, now() + interval '1 day')",
                (enterprise_id, enterprise_id),
            )
            conn.execute("UPDATE invites SET accepted_at=now() WHERE token_hash='used'")
            before = conn.execute(
                "SELECT token_hash, email, role, enterprise_id, expires_at, accepted_at, "
                "created_by, created_at FROM invites ORDER BY token_hash"
            ).fetchall()

            conn.execute(migration_text("0008"), prepare=False)

            after = conn.execute(
                "SELECT token_hash, email, role, enterprise_id, expires_at, accepted_at, "
                "created_by, created_at FROM invites ORDER BY token_hash"
            ).fetchall()
            assert after == before
            added = conn.execute(
                "SELECT purpose, user_id FROM invites ORDER BY token_hash"
            ).fetchall()
            assert added == [("invite", None), ("invite", None)]
            # A reset row carries its user; an invite row cannot, and a reset row needs one.
            conn.execute(
                "INSERT INTO invites(token_hash, email, role, enterprise_id, expires_at, "
                "purpose, user_id) VALUES ('reset','a@x.com','enterprise_member',%s, "
                "now() + interval '1 day','password_reset',%s)",
                (enterprise_id, user_id),
            )
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "INSERT INTO invites(token_hash, email, role, enterprise_id, expires_at, "
                    "purpose) VALUES ('orphan','a@x.com','enterprise_member',%s, "
                    "now() + interval '1 day','password_reset')",
                    (enterprise_id,),
                )
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "INSERT INTO invites(token_hash, email, role, enterprise_id, expires_at, "
                    "purpose) VALUES ('other','a@x.com','enterprise_member',%s, "
                    "now() + interval '1 day','unknown')",
                    (enterprise_id,),
                )
    finally:
        with psycopg.connect(dsn, autocommit=True) as admin_conn:
            admin_conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
