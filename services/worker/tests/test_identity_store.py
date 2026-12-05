"""Enterprise, user, invite and audit storage against isolated PostgreSQL schemas."""

import json
import threading
from uuid import uuid4

import pytest
from agentwatch_worker import identity_store
from agentwatch_worker.credentials import hash_token
from agentwatch_worker.identity_limits import LOGIN_FAILURE_LIMIT
from agentwatch_worker.identity_store import (
    SLUG_PATTERN,
    AuthFailedError,
    ConflictIdentityError,
    IdentityError,
    IdentityStore,
    InviteInvalidError,
    NotFoundError,
)

ADMIN_PASSWORD = "admin-" + uuid4().hex
MEMBER_PASSWORD = "member-" + uuid4().hex


@pytest.fixture
def identity(client):
    return IdentityStore(client.app.state.store)


@pytest.fixture
def admin(identity):
    return identity.create_platform_admin("root@example.com", ADMIN_PASSWORD)


def new_enterprise(identity, admin, slug="acme"):
    return identity.create_enterprise(admin["user_id"], "Acme Corp", slug)


def new_member(identity, admin, enterprise, email="a@x.com"):
    invite = identity.create_invite(
        admin["user_id"], email, "enterprise_member", enterprise["enterprise_id"]
    )
    return identity.accept_invite(invite["token"], MEMBER_PASSWORD)["user"]


def test_create_enterprise_rejects_duplicate_slug(identity, admin):
    new_enterprise(identity, admin)
    with pytest.raises(ConflictIdentityError):
        identity.create_enterprise(admin["user_id"], "Other", "acme")


def test_invite_accepts_once(identity, admin):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    accepted = identity.accept_invite(invite["token"], MEMBER_PASSWORD)
    user = accepted["user"]
    assert user["email"] == "a@x.com"
    assert user["enterprise_id"] == enterprise["enterprise_id"]
    assert "password_hash" not in user
    with pytest.raises(InviteInvalidError):
        identity.accept_invite(invite["token"], MEMBER_PASSWORD)


def test_unknown_and_unencodable_tokens_are_invalid(identity, admin):
    with pytest.raises(InviteInvalidError):
        identity.accept_invite("aw_inv_" + uuid4().hex, MEMBER_PASSWORD)
    with pytest.raises(InviteInvalidError):
        identity.accept_invite("aw_inv_\ud800", MEMBER_PASSWORD)


def test_invite_stores_only_the_token_hash(client, identity, admin):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    with client.app.state.store.connect() as conn:
        rows = conn.execute("SELECT token_hash FROM invites").fetchall()
    assert [row["token_hash"] for row in rows] == [hash_token(invite["token"])]


def test_invite_expired_is_rejected(client, identity, admin):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    with client.app.state.store.connect() as conn:
        conn.execute("UPDATE invites SET expires_at = now() - interval '1 second'")
    with pytest.raises(InviteInvalidError):
        identity.accept_invite(invite["token"], MEMBER_PASSWORD)


def test_invite_email_case_cannot_create_second_account(identity, admin):
    enterprise = new_enterprise(identity, admin)
    new_member(identity, admin, enterprise, "A@x.com")
    with pytest.raises(ConflictIdentityError):
        identity.create_invite(
            admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
        )


def test_second_invite_for_same_email_is_refused_after_first_is_accepted(identity, admin):
    enterprise = new_enterprise(identity, admin)
    first = identity.create_invite(
        admin["user_id"], "A@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    second = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    identity.accept_invite(first["token"], MEMBER_PASSWORD)
    with pytest.raises(ConflictIdentityError):
        identity.accept_invite(second["token"], MEMBER_PASSWORD)


def test_invite_for_suspended_enterprise_refused(identity, admin):
    enterprise = new_enterprise(identity, admin)
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "suspended")
    with pytest.raises(ConflictIdentityError):
        identity.create_invite(
            admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
        )


def test_accept_refuses_when_enterprise_suspended_after_invite(identity, admin):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "suspended")
    with pytest.raises(InviteInvalidError):
        identity.accept_invite(invite["token"], MEMBER_PASSWORD)


def test_invite_for_missing_enterprise_is_not_found(identity, admin):
    with pytest.raises(NotFoundError):
        identity.create_invite(admin["user_id"], "a@x.com", "enterprise_member", uuid4())


@pytest.mark.parametrize(
    ("role", "with_enterprise"),
    [("enterprise_member", False), ("platform_admin", True), ("owner", False)],
)
def test_invite_rejects_inconsistent_role(identity, admin, role, with_enterprise):
    enterprise = new_enterprise(identity, admin)
    with pytest.raises(ValueError):
        identity.create_invite(
            admin["user_id"],
            "a@x.com",
            role,
            enterprise["enterprise_id"] if with_enterprise else None,
        )


def test_accept_invite_rejects_weak_password_and_keeps_invite_usable(identity, admin):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    with pytest.raises(ValueError):
        identity.accept_invite(invite["token"], "short")
    assert identity.accept_invite(invite["token"], MEMBER_PASSWORD)["user"]["email"] == "a@x.com"


def test_platform_admin_invite_creates_admin_without_enterprise(identity, admin):
    invite = identity.create_invite(admin["user_id"], "second@example.com", "platform_admin", None)
    user = identity.accept_invite(invite["token"], MEMBER_PASSWORD)["user"]
    assert user["role"] == "platform_admin"
    assert user["enterprise_id"] is None


def test_create_platform_admin_rejects_duplicate_email_and_weak_password(identity, admin):
    with pytest.raises(ConflictIdentityError):
        identity.create_platform_admin("ROOT@example.com", ADMIN_PASSWORD)
    with pytest.raises(ValueError):
        identity.create_platform_admin("other@example.com", "short")


def test_deactivate_user_revokes_sessions(client, identity, admin):
    enterprise = new_enterprise(identity, admin)
    member = new_member(identity, admin, enterprise)
    with client.app.state.store.connect() as conn:
        conn.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at) "
            "VALUES (%s, %s, now() + interval '1 day')",
            (hash_token("aw_sess_" + uuid4().hex), member["user_id"]),
        )
    user = identity.set_user_status(admin["user_id"], member["user_id"], "deactivated")
    assert user["status"] == "deactivated"
    with client.app.state.store.connect() as conn:
        rows = conn.execute("SELECT revoked_at FROM sessions").fetchall()
    assert rows
    assert all(row["revoked_at"] is not None for row in rows)


def test_set_status_rejects_unknown_values_and_missing_records(identity, admin):
    enterprise = new_enterprise(identity, admin)
    with pytest.raises(ValueError):
        identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "gone")
    with pytest.raises(ValueError):
        identity.set_user_status(admin["user_id"], admin["user_id"], "gone")
    with pytest.raises(NotFoundError):
        identity.set_enterprise_status(admin["user_id"], uuid4(), "suspended")
    with pytest.raises(NotFoundError):
        identity.set_user_status(admin["user_id"], uuid4(), "deactivated")


def test_list_users_filters_by_enterprise(identity, admin):
    acme = new_enterprise(identity, admin)
    globex = new_enterprise(identity, admin, "globex")
    new_member(identity, admin, acme, "a@x.com")
    new_member(identity, admin, globex, "b@x.com")
    assert [u["email"] for u in identity.list_users(acme["enterprise_id"])] == ["a@x.com"]
    everyone = {u["email"] for u in identity.list_users(None)}
    assert everyone == {"root@example.com", "a@x.com", "b@x.com"}
    assert all("password_hash" not in user for user in identity.list_users(None))


def test_list_enterprises_reports_stats_from_live_runs_and_keys(client, identity, admin):
    acme = new_enterprise(identity, admin)
    idle = new_enterprise(identity, admin, "idle")
    new_member(identity, admin, acme)
    with client.app.state.store.connect() as conn:
        for _ in range(2):
            conn.execute(
                "INSERT INTO live_runs(run_id, request_id, registration, enterprise_id) "
                "VALUES (%s,%s,%s::jsonb,%s)",
                (uuid4(), uuid4(), json.dumps({}), acme["enterprise_id"]),
            )
        conn.execute(
            "INSERT INTO live_runs(run_id, request_id, registration) VALUES (%s,%s,%s::jsonb)",
            (uuid4(), uuid4(), json.dumps({})),
        )
        for revoked in (False, True):
            conn.execute(
                "INSERT INTO api_keys(key_id, enterprise_id, name, visible_prefix, key_hash, "
                "revoked_at) VALUES (%s,%s,'k','aw_live_xxxx',%s, "
                "CASE WHEN %s THEN now() END)",
                (uuid4(), acme["enterprise_id"], uuid4().hex, revoked),
            )
    stats = {e["slug"]: e for e in identity.list_enterprises()}
    assert stats["acme"]["run_count"] == 2
    assert stats["acme"]["last_run_at"] is not None
    assert stats["acme"]["user_count"] == 1
    assert stats["acme"]["active_key_count"] == 1
    assert stats["idle"]["run_count"] == 0
    assert stats["idle"]["last_run_at"] is None
    assert stats["idle"]["user_count"] == 0
    assert stats["idle"]["active_key_count"] == 0
    assert idle["enterprise_id"] == stats["idle"]["enterprise_id"]


def test_every_mutation_is_audited(identity, admin):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "A@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    accepted = identity.accept_invite(invite["token"], MEMBER_PASSWORD)
    member = accepted["user"]
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "suspended")
    identity.set_user_status(admin["user_id"], member["user_id"], "deactivated")

    page = identity.audit(None, 50)
    actions = [event["action"] for event in page["events"]]
    assert actions == [
        "user.status_changed",
        "enterprise.status_changed",
        "login.succeeded",
        "invite.accepted",
        "invite.created",
        "enterprise.created",
        "user.created",
    ]
    assert page["next_cursor"] is None
    serialized = json.dumps(page["events"], default=str)
    for secret in (
        invite["token"],
        hash_token(invite["token"]),
        accepted["session_token"],
        hash_token(accepted["session_token"]),
        MEMBER_PASSWORD,
        ADMIN_PASSWORD,
    ):
        assert secret not in serialized
    assert "$argon2" not in serialized
    created = next(e for e in page["events"] if e["action"] == "invite.created")
    assert created["target"] == "a@x.com"
    assert created["actor_user_id"] == admin["user_id"]


def test_audit_pages_newest_first_with_cursor(identity, admin):
    for index in range(4):
        new_enterprise(identity, admin, f"slug-{index}")
    first = identity.audit(None, 2)
    assert len(first["events"]) == 2
    assert first["next_cursor"] == first["events"][-1]["event_id"]
    second = identity.audit(first["next_cursor"], 2)
    ids = [e["event_id"] for e in [*first["events"], *second["events"]]]
    assert ids == sorted(ids, reverse=True)
    assert len(set(ids)) == 4
    last = identity.audit(second["next_cursor"], 10)
    assert last["next_cursor"] is None
    assert [e["action"] for e in last["events"]] == ["user.created"]


def test_audit_rejects_non_positive_limit(identity):
    with pytest.raises(ValueError):
        identity.audit(None, 0)


def test_failed_mutation_leaves_no_audit_row(identity, admin):
    new_enterprise(identity, admin)
    with pytest.raises(ConflictIdentityError):
        identity.create_enterprise(admin["user_id"], "Other", "acme")
    actions = [e["action"] for e in identity.audit(None, 50)["events"]]
    assert actions.count("enterprise.created") == 1


@pytest.mark.parametrize(
    ("slug", "valid"),
    [
        ("a", False),
        ("ab", True),
        ("a" * 39, True),
        ("a" * 40, False),
        ("Acme", False),
        ("-acme", False),
        ("ac_me", False),
        ("a-1", True),
    ],
)
def test_slug_rule_matches_api_rule(identity, admin, slug, valid):
    assert bool(SLUG_PATTERN.fullmatch(slug)) is valid
    if valid:
        assert identity.create_enterprise(admin["user_id"], "Name", slug)["slug"] == slug
    else:
        with pytest.raises(ValueError):
            identity.create_enterprise(admin["user_id"], "Name", slug)


def test_concurrent_accepts_of_one_invite_create_exactly_one_user(client, identity, admin):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    barrier = threading.Barrier(2)
    outcomes: list[object] = []

    def accept():
        barrier.wait(timeout=10)
        try:
            outcomes.append(identity.accept_invite(invite["token"], MEMBER_PASSWORD))
        except IdentityError as error:  # recorded and asserted below
            outcomes.append(error)

    threads = [threading.Thread(target=accept) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(thread.is_alive() for thread in threads)

    users = [o for o in outcomes if isinstance(o, dict)]
    failures = [o for o in outcomes if isinstance(o, IdentityError)]
    assert len(users) == 1
    assert len(failures) == 1
    assert isinstance(failures[0], InviteInvalidError)
    with client.app.state.store.connect() as conn:
        assert (
            conn.execute("SELECT count(*) AS n FROM users WHERE email='a@x.com'").fetchone()["n"]
            == 1
        )


def test_accept_waits_for_a_concurrent_hold_on_the_invite_row(client, identity, admin):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    outcome: list[object] = []

    def accept():
        try:
            outcome.append(identity.accept_invite(invite["token"], MEMBER_PASSWORD))
        except IdentityError as error:  # recorded and asserted below
            outcome.append(error)

    holder = client.app.state.store.connect()
    try:
        holder.execute(
            "SELECT 1 FROM invites WHERE token_hash=%s FOR UPDATE", (hash_token(invite["token"]),)
        )
        thread = threading.Thread(target=accept)
        thread.start()
        # Hashing the password takes tens of milliseconds, so a second is ample for an
        # unlocked accept to finish; a locked one cannot until the holder commits.
        thread.join(timeout=1)
        assert thread.is_alive()
        holder.commit()
    finally:
        holder.close()
    thread.join(timeout=30)
    assert not thread.is_alive()
    assert len(outcome) == 1
    assert isinstance(outcome[0], dict)


def test_unique_violation_at_insert_is_a_conflict_and_keeps_the_invite(
    client, identity, admin, monkeypatch
):
    enterprise = new_enterprise(identity, admin)
    new_member(identity, admin, enterprise, "A@x.com")
    # A user created between the pre-check and the INSERT: the pre-check sees nobody,
    # so only the unique index on lower(email) can stop the second account.
    with client.app.state.store.connect() as conn:
        token = mint_pending_invite(conn, admin, enterprise, "a@x.com")
    monkeypatch.setattr(IdentityStore, "email_taken", staticmethod(lambda conn, email: False))
    with pytest.raises(ConflictIdentityError):
        identity.accept_invite(token, MEMBER_PASSWORD)
    with client.app.state.store.connect() as conn:
        invite = conn.execute(
            "SELECT accepted_at FROM invites WHERE token_hash=%s", (hash_token(token),)
        ).fetchone()
        users = conn.execute("SELECT count(*) AS n FROM users WHERE lower(email)='a@x.com'")
        assert users.fetchone()["n"] == 1
    assert invite["accepted_at"] is None


def mint_pending_invite(conn, admin, enterprise, email):
    """Insert an invite row directly, bypassing the creation-time duplicate check."""
    token = "aw_inv_" + uuid4().hex
    conn.execute(
        "INSERT INTO invites(token_hash, email, role, enterprise_id, expires_at, created_by) "
        "VALUES (%s,%s,'enterprise_member',%s, now() + interval '1 day', %s)",
        (hash_token(token), email, enterprise["enterprise_id"], admin["user_id"]),
    )
    return token


def test_accept_invite_returns_a_working_session_in_the_login_shape(identity, admin):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    accepted = identity.accept_invite(invite["token"], MEMBER_PASSWORD)
    assert set(accepted) == {"session_token", "expires_at", "user"}
    assert accepted["user"]["email"] == "a@x.com"
    resolved = identity.resolve_session(accepted["session_token"])
    assert resolved is not None
    assert resolved["user_id"] == accepted["user"]["user_id"]
    assert resolved["enterprise_id"] == enterprise["enterprise_id"]


def test_accept_invite_ignores_the_failed_login_limit_for_the_invited_email(identity, admin):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    # Anyone can burn the failure budget of an email that has no account yet.
    for _ in range(LOGIN_FAILURE_LIMIT):
        with pytest.raises(AuthFailedError):
            identity.login("a@x.com", "wrong-" + uuid4().hex)
    accepted = identity.accept_invite(invite["token"], MEMBER_PASSWORD)
    assert identity.resolve_session(accepted["session_token"]) is not None


def test_accept_invite_costs_one_password_hash_and_no_verification(identity, admin, monkeypatch):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    hashed: list[str] = []
    real_hash = identity_store.hash_password

    def counting_hash(password):
        hashed.append(password)
        return real_hash(password)

    def forbidden_verify(password, stored_hash):
        raise AssertionError("accept_invite must not verify a password")

    monkeypatch.setattr(identity_store, "hash_password", counting_hash)
    monkeypatch.setattr(identity_store, "verify_password", forbidden_verify)
    identity.accept_invite(invite["token"], MEMBER_PASSWORD)
    assert hashed == [MEMBER_PASSWORD]


def test_failed_accept_leaves_no_session_and_keeps_the_invite_usable(
    client, identity, admin, monkeypatch
):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    monkeypatch.setattr(IdentityStore, "_open_session", lambda *args: None)
    with pytest.raises(InviteInvalidError):
        identity.accept_invite(invite["token"], MEMBER_PASSWORD)
    monkeypatch.undo()
    with client.app.state.store.connect() as conn:
        counts = conn.execute(
            "SELECT (SELECT count(*) FROM users WHERE email='a@x.com') AS users, "
            "(SELECT count(*) FROM sessions) AS sessions"
        ).fetchone()
    assert counts == {"users": 0, "sessions": 0}
    assert identity.accept_invite(invite["token"], MEMBER_PASSWORD)["user"]["email"] == "a@x.com"
