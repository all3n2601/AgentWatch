"""Enterprise, user, invite and audit storage against isolated PostgreSQL schemas."""

import json
from uuid import uuid4

import pytest
from agentwatch_worker.credentials import hash_token
from agentwatch_worker.identity_store import (
    ConflictIdentityError,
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
    return identity.accept_invite(invite["token"], MEMBER_PASSWORD)


def test_create_enterprise_rejects_duplicate_slug(identity, admin):
    new_enterprise(identity, admin)
    with pytest.raises(ConflictIdentityError):
        identity.create_enterprise(admin["user_id"], "Other", "acme")


def test_invite_accepts_once(identity, admin):
    enterprise = new_enterprise(identity, admin)
    invite = identity.create_invite(
        admin["user_id"], "a@x.com", "enterprise_member", enterprise["enterprise_id"]
    )
    user = identity.accept_invite(invite["token"], MEMBER_PASSWORD)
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


def test_accept_rechecks_email_when_two_invites_raced(identity, admin):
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
    assert identity.accept_invite(invite["token"], MEMBER_PASSWORD)["email"] == "a@x.com"


def test_platform_admin_invite_creates_admin_without_enterprise(identity, admin):
    invite = identity.create_invite(admin["user_id"], "second@example.com", "platform_admin", None)
    user = identity.accept_invite(invite["token"], MEMBER_PASSWORD)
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
    member = identity.accept_invite(invite["token"], MEMBER_PASSWORD)
    identity.set_enterprise_status(admin["user_id"], enterprise["enterprise_id"], "suspended")
    identity.set_user_status(admin["user_id"], member["user_id"], "deactivated")

    page = identity.audit(None, 50)
    actions = [event["action"] for event in page["events"]]
    assert actions == [
        "user.status_changed",
        "enterprise.status_changed",
        "invite.accepted",
        "invite.created",
        "enterprise.created",
        "user.created",
    ]
    assert page["next_cursor"] is None
    serialized = json.dumps(page["events"], default=str)
    for secret in (invite["token"], hash_token(invite["token"]), MEMBER_PASSWORD, ADMIN_PASSWORD):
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
