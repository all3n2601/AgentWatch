"""Login, sessions and SDK keys against isolated PostgreSQL schemas."""

import threading
import time
from uuid import uuid4

import pytest
from agentwatch_worker import credentials
from agentwatch_worker.credentials import hash_token
from agentwatch_worker.identity_limits import LOGIN_FAILURE_LIMIT
from agentwatch_worker.identity_store import (
    LOGIN_LOCK_NAMESPACE,
    AuthFailedError,
    ConflictIdentityError,
    IdentityStore,
    NotFoundError,
    RateLimitedError,
)

ADMIN_PASSWORD = "admin-" + uuid4().hex
MEMBER_PASSWORD = "member-" + uuid4().hex


@pytest.fixture
def identity(client):
    return IdentityStore(client.app.state.store)


@pytest.fixture
def admin(identity):
    return identity.create_platform_admin("root@example.com", ADMIN_PASSWORD)


@pytest.fixture
def enterprise(identity, admin):
    return identity.create_enterprise(admin["user_id"], "Acme Corp", "acme")


@pytest.fixture
def member(identity, admin, enterprise):
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    return identity.accept_invite(invite["token"], MEMBER_PASSWORD)["user"]


def run_sql(client, statement, params=()):
    with client.app.state.store.connect() as conn:
        cursor = conn.execute(statement, params)
        return cursor.fetchall() if cursor.description else []


def audit_rows(client, action):
    return run_sql(
        client, "SELECT * FROM audit_events WHERE action=%s ORDER BY event_id", (action,)
    )


def test_login_returns_session_and_audits(client, identity, member):
    result = identity.login("A@X.com", MEMBER_PASSWORD)
    assert result["session_token"].startswith("aw_sess_")
    assert result["user"]["user_id"] == member["user_id"]
    assert "password_hash" not in result["user"]
    rows = audit_rows(client, "login.succeeded")
    # The fixture's invite acceptance opened the first session; this login is the second.
    assert [(r["actor_user_id"], r["target"]) for r in rows] == [(member["user_id"], "a@x.com")] * 2
    stored = run_sql(client, "SELECT token_hash FROM sessions ORDER BY created_at, token_hash")
    assert hash_token(result["session_token"]) in [r["token_hash"] for r in stored]
    assert len(stored) == 2


def test_login_failure_is_identical_for_unknown_email_and_wrong_password(client, identity, member):
    with pytest.raises(AuthFailedError) as wrong:
        identity.login("a@x.com", "not-the-password-0")
    with pytest.raises(AuthFailedError) as unknown:
        identity.login("nobody@x.com", "not-the-password-0")
    assert type(wrong.value) is type(unknown.value)
    assert str(wrong.value) == str(unknown.value)
    targets = [r["target"] for r in audit_rows(client, "login.failed")]
    assert targets == ["a@x.com", "nobody@x.com"]


def test_login_failure_paths_each_verify_exactly_once(
    identity, admin, enterprise, member, monkeypatch
):
    calls = []
    real = credentials.verify_password

    def counting(password, stored_hash):
        calls.append(stored_hash)
        return real(password, stored_hash)

    monkeypatch.setattr("agentwatch_worker.identity_store.verify_password", counting)
    identity.set_user_status(admin["user_id"], member["user_id"], "deactivated")
    cases = [
        ("nobody@x.com", MEMBER_PASSWORD, True),
        ("a@x.com", MEMBER_PASSWORD, True),  # deactivated, correct password
        ("root@example.com", "wrong-password-xx", False),
    ]
    for email, password, uses_dummy in cases:
        calls.clear()
        with pytest.raises(AuthFailedError):
            identity.login(email, password)
        assert len(calls) == 1
        assert (calls[0] == credentials.DUMMY_PASSWORD_HASH) is uses_dummy


def test_unencodable_password_and_email_are_ordinary_failures(client, identity, member):
    with pytest.raises(AuthFailedError):
        identity.login("a@x.com", "bad-\ud800-password")
    with pytest.raises(AuthFailedError):
        identity.login("a\ud800@x.com", MEMBER_PASSWORD)
    with pytest.raises(AuthFailedError):
        identity.login("a\x00@x.com", MEMBER_PASSWORD)
    assert len(audit_rows(client, "login.failed")) == 3


def test_login_rate_limit(client, identity, member, admin):
    for _ in range(LOGIN_FAILURE_LIMIT):
        with pytest.raises(AuthFailedError):
            identity.login("a@x.com", "wrong-password-xx")
    with pytest.raises(RateLimitedError):
        identity.login("A@x.com", MEMBER_PASSWORD)
    # The limit does not distinguish unknown emails from real ones.
    for _ in range(LOGIN_FAILURE_LIMIT):
        with pytest.raises(AuthFailedError):
            identity.login("ghost@x.com", "wrong-password-xx")
    with pytest.raises(RateLimitedError):
        identity.login("ghost@x.com", "wrong-password-xx")
    assert identity.login("root@example.com", ADMIN_PASSWORD)["session_token"]
    # A rate-limited attempt is not itself counted as another failure.
    assert len(audit_rows(client, "login.failed")) == 2 * LOGIN_FAILURE_LIMIT


def audit_text(client) -> str:
    rows = run_sql(client, "SELECT target, detail::text AS detail FROM audit_events")
    return "\n".join(f"{row['target']} {row['detail']}" for row in rows)


@pytest.mark.parametrize(
    "typed",
    [
        "correct horse battery staple " + uuid4().hex,  # a password typed into the email field
        "no-at-sign-" + uuid4().hex,
        "two@at@signs-" + uuid4().hex,
        "x" * 300 + "@example.com",
        "a\ud800@x.com",
    ],
)
def test_failed_login_audit_never_stores_typed_text_that_is_not_an_email(
    client, identity, member, typed
):
    for _ in range(LOGIN_FAILURE_LIMIT):
        with pytest.raises(AuthFailedError):
            identity.login(typed, MEMBER_PASSWORD)
    # The limit still counts per typed value, under its digest.
    with pytest.raises(RateLimitedError):
        identity.login(typed.upper(), MEMBER_PASSWORD)
    targets = {row["target"] for row in audit_rows(client, "login.failed")}
    assert len(targets) == 1
    (target,) = targets
    assert target.startswith("hash:") and len(target) == len("hash:") + 16
    assert typed not in audit_text(client)
    assert typed[:20] not in audit_text(client)
    # Another typed value has its own count.
    with pytest.raises(AuthFailedError):
        identity.login("other-" + typed, MEMBER_PASSWORD)


def test_failed_login_audit_keeps_a_typed_email_readable(client, identity, member):
    with pytest.raises(AuthFailedError):
        identity.login("Nobody@Example.com", MEMBER_PASSWORD)
    assert [row["target"] for row in audit_rows(client, "login.failed")] == ["nobody@example.com"]


def test_hostile_email_does_not_match_a_sanitised_account(identity, admin, enterprise):
    invite = identity.create_invite(
        admin["user_id"], "a?@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    identity.accept_invite(invite["token"], MEMBER_PASSWORD)
    assert identity.login("a?@x.com", MEMBER_PASSWORD)["session_token"]
    with pytest.raises(AuthFailedError):
        identity.login("a\ud800@x.com", MEMBER_PASSWORD)


def test_parallel_failed_logins_cannot_exceed_the_rate_limit(client, identity, member, monkeypatch):
    attempts = 3 * LOGIN_FAILURE_LIMIT
    verifications = []
    real = credentials.verify_password

    def counting(password, stored_hash):
        verifications.append(stored_hash)  # list.append is atomic under the GIL
        return real(password, stored_hash)

    monkeypatch.setattr("agentwatch_worker.identity_store.verify_password", counting)
    barrier = threading.Barrier(attempts, timeout=30)
    outcomes = []

    def attempt():
        try:
            barrier.wait()
            identity.login("a@x.com", "wrong-password-xx")
        except (AuthFailedError, RateLimitedError, threading.BrokenBarrierError) as exc:
            outcomes.append(exc)

    threads = [threading.Thread(target=attempt) for _ in range(attempts)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    assert not any(thread.is_alive() for thread in threads)
    assert len(outcomes) == attempts
    assert not any(isinstance(o, threading.BrokenBarrierError) for o in outcomes)
    # Attempts are serialized per key, so exactly the limit's worth get verified.
    assert len(verifications) == LOGIN_FAILURE_LIMIT
    assert sum(isinstance(o, AuthFailedError) for o in outcomes) == LOGIN_FAILURE_LIMIT
    assert sum(isinstance(o, RateLimitedError) for o in outcomes) == attempts - LOGIN_FAILURE_LIMIT
    assert len(audit_rows(client, "login.failed")) == LOGIN_FAILURE_LIMIT


# hashtextextended(email, 0) of this address is exactly 730502, the run-creation lock id,
# so the single-bigint form of the login lock would collide with it.
COLLIDING_EMAIL = "#}:%*x.rj3:<@example.com"


def test_login_lock_does_not_collide_with_the_run_creation_lock(client, identity):
    with client.app.state.store.connect() as conn:
        collision = conn.execute(
            "SELECT hashtextextended(%s, 0) AS id", (COLLIDING_EMAIL,)
        ).fetchone()
    assert collision["id"] == 730502
    outcome = []

    def attempt():
        try:
            identity.login(COLLIDING_EMAIL, "wrong-password-xx")
        except (AuthFailedError, RateLimitedError) as exc:
            outcome.append(exc)

    with client.app.state.store.connect() as holder:
        holder.execute("SELECT pg_advisory_xact_lock(730502)")
        thread = threading.Thread(target=attempt)
        thread.start()
        thread.join(timeout=2)
        finished = not thread.is_alive()
    thread.join(timeout=20)
    assert finished, "login waited on the run-creation advisory lock"
    assert [type(o) for o in outcome] == [AuthFailedError]


def test_login_waiting_on_its_key_lock_times_out_as_rate_limited(client, identity, member):
    started = time.monotonic()
    with client.app.state.store.connect() as holder:
        holder.execute(
            "SELECT pg_advisory_xact_lock(%s, hashtext(%s))", (LOGIN_LOCK_NAMESPACE, "a@x.com")
        )
        with pytest.raises(RateLimitedError):
            identity.login("A@x.com", MEMBER_PASSWORD)
    assert time.monotonic() - started < 15
    assert audit_rows(client, "login.failed") == []
    assert identity.login("a@x.com", MEMBER_PASSWORD)["session_token"]


def test_login_failures_older_than_the_window_are_ignored(client, identity, member):
    for _ in range(LOGIN_FAILURE_LIMIT):
        with pytest.raises(AuthFailedError):
            identity.login("a@x.com", "wrong-password-xx")
    run_sql(client, "UPDATE audit_events SET at = now() - interval '1 hour'")
    assert identity.login("a@x.com", MEMBER_PASSWORD)["session_token"]


def test_deactivated_user_cannot_log_in(identity, admin, member):
    identity.set_user_status(admin["user_id"], member["user_id"], "deactivated")
    with pytest.raises(AuthFailedError, match="Invalid email or password"):
        identity.login("a@x.com", MEMBER_PASSWORD)


def test_member_of_suspended_enterprise_cannot_log_in(identity, admin, enterprise, member):
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "suspended")
    with pytest.raises(AuthFailedError, match="Invalid email or password"):
        identity.login("a@x.com", MEMBER_PASSWORD)


def test_session_resolves_and_touches_last_seen(client, identity, member, enterprise):
    token = identity.login("a@x.com", MEMBER_PASSWORD)["session_token"]
    run_sql(client, "UPDATE sessions SET last_seen_at = now() - interval '1 hour'")
    resolved = identity.resolve_session(token)
    assert resolved == {
        "user_id": member["user_id"],
        "email": "a@x.com",
        "role": "enterprise_member",
        "enterprise_id": enterprise["enterprise_id"],
        "user_status": "active",
        "enterprise_status": "active",
    }
    seen = run_sql(
        client,
        "SELECT last_seen_at > now() - interval '1 minute' AS fresh FROM sessions "
        "WHERE token_hash=%s",
        (hash_token(token),),
    )
    assert seen[0]["fresh"] is True


def last_seen(client, token):
    return run_sql(
        client, "SELECT last_seen_at FROM sessions WHERE token_hash=%s", (hash_token(token),)
    )[0]["last_seen_at"]


def test_a_deactivated_users_session_still_resolves_but_is_not_kept_alive(
    client, identity, admin, member
):
    token = identity.login("a@x.com", MEMBER_PASSWORD)["session_token"]
    identity.set_user_status(admin["user_id"], member["user_id"], "deactivated")
    # Deactivation revokes the session; make it live again to model a token that polls on,
    # as it could after a revocation gap, so only the refresh rule is under test.
    run_sql(client, "UPDATE sessions SET revoked_at = NULL")
    run_sql(client, "UPDATE sessions SET last_seen_at = now() - interval '1 hour'")
    before = last_seen(client, token)
    resolved = identity.resolve_session(token)
    assert resolved["user_status"] == "deactivated"
    assert last_seen(client, token) == before


def test_a_suspended_enterprises_session_resolves_without_a_refresh_and_is_not_revived(
    client, identity, admin, enterprise, member
):
    token = identity.login("a@x.com", MEMBER_PASSWORD)["session_token"]
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "suspended")
    run_sql(client, "UPDATE sessions SET revoked_at = NULL")
    run_sql(client, "UPDATE sessions SET last_seen_at = now() - interval '11 hours'")
    before = last_seen(client, token)
    for _ in range(3):
        resolved = identity.resolve_session(token)
        assert resolved["enterprise_status"] == "suspended"
    assert last_seen(client, token) == before
    # The idle timer kept running, so the token is dead once it passes the idle limit.
    run_sql(client, "UPDATE sessions SET last_seen_at = now() - interval '13 hours'")
    assert identity.resolve_session(token) is None
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "active")
    assert identity.resolve_session(token) is None


def test_platform_admin_session_has_no_enterprise_status(identity, admin):
    token = identity.login("root@example.com", ADMIN_PASSWORD)["session_token"]
    resolved = identity.resolve_session(token)
    assert resolved["enterprise_id"] is None
    assert resolved["enterprise_status"] is None


def test_session_expires_idle_and_absolute(client, identity, member):
    idle = identity.login("a@x.com", MEMBER_PASSWORD)["session_token"]
    run_sql(client, "UPDATE sessions SET last_seen_at = now() - interval '13 hours'")
    assert identity.resolve_session(idle) is None
    fresh = identity.login("a@x.com", MEMBER_PASSWORD)["session_token"]
    run_sql(
        client,
        "UPDATE sessions SET expires_at = now() - interval '1 second' WHERE token_hash=%s",
        (hash_token(fresh),),
    )
    assert identity.resolve_session(fresh) is None


def test_expired_session_is_not_touched(client, identity, member):
    token = identity.login("a@x.com", MEMBER_PASSWORD)["session_token"]
    run_sql(client, "UPDATE sessions SET last_seen_at = now() - interval '13 hours'")
    query = "SELECT last_seen_at FROM sessions WHERE token_hash=%s"
    params = (hash_token(token),)
    before = run_sql(client, query, params)[0]["last_seen_at"]
    assert identity.resolve_session(token) is None
    assert run_sql(client, query, params)[0]["last_seen_at"] == before


def test_unknown_and_unencodable_session_tokens_resolve_to_none(identity, member):
    assert identity.resolve_session("aw_sess_" + uuid4().hex) is None
    assert identity.resolve_session("aw_sess_\ud800") is None


def test_suspended_and_deactivated_accounts_are_returned_not_hidden(
    identity, admin, enterprise, member
):
    token = identity.login("a@x.com", MEMBER_PASSWORD)["session_token"]
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "suspended")
    assert identity.resolve_session(token)["enterprise_status"] == "suspended"
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "active")
    token2 = identity.login("a@x.com", MEMBER_PASSWORD)["session_token"]
    identity.set_user_status(admin["user_id"], member["user_id"], "deactivated")
    # Deactivation revokes sessions, so the caller sees None rather than a stale session.
    assert identity.resolve_session(token2) is None


def test_logout_revokes(client, identity, member):
    token = identity.login("a@x.com", MEMBER_PASSWORD)["session_token"]
    identity.logout(token)
    assert identity.resolve_session(token) is None
    rows = audit_rows(client, "logout")
    assert [r["actor_user_id"] for r in rows] == [member["user_id"]]
    identity.logout(token)
    identity.logout("aw_sess_" + uuid4().hex)
    identity.logout("aw_sess_\ud800")
    assert len(audit_rows(client, "logout")) == 1


def test_key_shown_once_and_stored_hashed(client, identity, admin, enterprise):
    created = identity.create_key(admin["user_id"], enterprise["enterprise_id"], "ci")
    token = created["token"]
    assert token.startswith("aw_live_")
    assert created["visible_prefix"] == token[:12]
    stored = run_sql(client, "SELECT key_hash, visible_prefix FROM api_keys")[0]
    assert stored["key_hash"] == hash_token(token) != token
    listed = identity.list_keys(enterprise["enterprise_id"])
    assert len(listed) == 1
    assert listed[0]["key_id"] == created["key_id"]
    assert not {"token", "key_hash"} & set(listed[0])
    assert token not in repr(listed)
    resolved = identity.resolve_key(token)
    assert resolved["key_id"] == created["key_id"]
    assert resolved["enterprise_id"] == enterprise["enterprise_id"]
    assert resolved["enterprise_status"] == "active"
    audit = audit_rows(client, "key.created")
    assert token not in repr(audit)
    assert [r["target"] for r in audit] == [str(created["key_id"])]


def test_create_key_requires_an_active_existing_enterprise(identity, admin, enterprise):
    with pytest.raises(NotFoundError):
        identity.create_key(admin["user_id"], uuid4(), "ci")
    with pytest.raises(NotFoundError):
        identity.create_key(uuid4(), enterprise["enterprise_id"], "ci")
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "suspended")
    with pytest.raises(ConflictIdentityError):
        identity.create_key(admin["user_id"], enterprise["enterprise_id"], "ci")
    with pytest.raises(ValueError):
        identity.create_key(admin["user_id"], enterprise["enterprise_id"], "  ")


def test_revoked_key_does_not_resolve_and_revoke_is_idempotent(client, identity, admin, enterprise):
    created = identity.create_key(admin["user_id"], enterprise["enterprise_id"], "ci")
    revoked = identity.revoke_key(admin["user_id"], created["key_id"], enterprise["enterprise_id"])
    assert revoked["revoked_at"] is not None
    assert "key_hash" not in revoked
    assert identity.resolve_key(created["token"]) is None
    again = identity.revoke_key(admin["user_id"], created["key_id"], None)
    assert again["revoked_at"] == revoked["revoked_at"]
    assert len(audit_rows(client, "key.revoked")) == 1


def test_revoke_key_other_enterprise_is_not_found(identity, admin, enterprise):
    other = identity.create_enterprise(admin["user_id"], "Other", "other")
    created = identity.create_key(admin["user_id"], enterprise["enterprise_id"], "ci")
    with pytest.raises(NotFoundError):
        identity.revoke_key(admin["user_id"], created["key_id"], other["enterprise_id"])
    with pytest.raises(NotFoundError):
        identity.revoke_key(admin["user_id"], uuid4(), None)
    assert identity.resolve_key(created["token"]) is not None


def test_revoking_another_enterprises_key_does_not_wait_on_its_row_lock(
    client, identity, admin, enterprise
):
    other = identity.create_enterprise(admin["user_id"], "Other", "other")
    foreign = identity.create_key(admin["user_id"], other["enterprise_id"], "ci")
    outcome = []

    def attempt():
        try:
            identity.revoke_key(admin["user_id"], foreign["key_id"], enterprise["enterprise_id"])
        except NotFoundError as exc:
            outcome.append(exc)

    with client.app.state.store.connect() as holder:
        holder.execute("SELECT 1 FROM api_keys WHERE key_id=%s FOR UPDATE", (foreign["key_id"],))
        thread = threading.Thread(target=attempt)
        thread.start()
        thread.join(timeout=2)
        finished = not thread.is_alive()
    thread.join(timeout=20)
    assert finished, "a foreign enterprise's revoke waited on the key's row lock"
    assert [type(o) for o in outcome] == [NotFoundError]
    assert identity.resolve_key(foreign["token"]) is not None


def test_suspended_enterprise_key_is_returned_with_status(identity, admin, enterprise):
    created = identity.create_key(admin["user_id"], enterprise["enterprise_id"], "ci")
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "suspended")
    assert identity.resolve_key(created["token"])["enterprise_status"] == "suspended"


def test_unknown_and_unencodable_keys_resolve_to_none(identity):
    assert identity.resolve_key("aw_live_" + uuid4().hex) is None
    assert identity.resolve_key("aw_live_\ud800") is None


def test_resolve_key_last_used_is_coarse(client, identity, admin, enterprise):
    created = identity.create_key(admin["user_id"], enterprise["enterprise_id"], "ci")
    assert identity.list_keys(enterprise["enterprise_id"])[0]["last_used_at"] is None
    identity.resolve_key(created["token"])
    first = identity.list_keys(enterprise["enterprise_id"])[0]["last_used_at"]
    assert first is not None
    identity.resolve_key(created["token"])
    assert identity.list_keys(enterprise["enterprise_id"])[0]["last_used_at"] == first
    run_sql(client, "UPDATE api_keys SET last_used_at = now() - interval '1 hour'")
    identity.resolve_key(created["token"])
    assert identity.list_keys(enterprise["enterprise_id"])[0]["last_used_at"] > first


def test_concurrent_login_and_deactivation_leaves_no_live_session(client, identity, admin, member):
    errors = []

    def attempt():
        try:
            identity.login("a@x.com", MEMBER_PASSWORD)
        except AuthFailedError:
            pass
        except Exception as exc:  # noqa: BLE001 - surfaced through the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=attempt) for _ in range(4)]
    for thread in threads:
        thread.start()
    identity.set_user_status(admin["user_id"], member["user_id"], "deactivated")
    for thread in threads:
        thread.join()
    assert not errors
    live = run_sql(client, "SELECT 1 FROM sessions WHERE revoked_at IS NULL")
    assert live == []
