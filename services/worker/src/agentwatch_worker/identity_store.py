"""Enterprises, users, invites and the append-only audit log.

Every mutating method commits its audit event in the same transaction as the change,
so a rolled-back change leaves no audit row. Audit `detail` never carries tokens,
passwords or hashes. Callers map the error classes to HTTP statuses.
"""

import re
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from agentwatch_worker.credentials import (
    hash_password,
    hash_token,
    mint_token,
    validate_password,
)
from agentwatch_worker.identity_limits import INVITE_SECONDS
from agentwatch_worker.store import RunStore

INVITE_TOKEN_PREFIX = "aw_inv_"
ROLES = ("platform_admin", "enterprise_member")
ENTERPRISE_STATUSES = ("active", "suspended")
USER_STATUSES = ("active", "deactivated")
MAX_EMAIL_LENGTH = 254
MAX_NAME_LENGTH = 200
MAX_AUDIT_TARGET_LENGTH = 254
# Must equal the slug rule of the enterprise API (2 to 39 characters); Task 8 imports it.
SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}$")

ENTERPRISE_COLUMNS = "enterprise_id, name, slug, status, created_at"
# password_hash is deliberately absent: it must never leave the store through these dicts.
USER_COLUMNS = "user_id, email, role, enterprise_id, status, created_at"
AUDIT_COLUMNS = "event_id, at, actor_user_id, enterprise_id, action, target, detail"


class IdentityError(Exception):
    """Base class for identity failures that callers translate into HTTP responses."""


class NotFoundError(IdentityError):
    """The enterprise or user does not exist (404)."""


class ConflictIdentityError(IdentityError):
    """A duplicate slug or email, or a suspended enterprise (409)."""


class InviteInvalidError(IdentityError):
    """The invite token is unknown, expired, already used or no longer usable (400)."""


def validate_email(email: str) -> str:
    if (
        not email
        or len(email) > MAX_EMAIL_LENGTH
        or email.count("@") != 1
        or email.startswith("@")
        or email.endswith("@")
        or any(ch.isspace() or not ch.isprintable() for ch in email)
    ):
        raise ValueError("email must be a single address of at most 254 characters")
    return email


def audit_target(value: str) -> str:
    return value[:MAX_AUDIT_TARGET_LENGTH]


class IdentityStore:
    """Enterprise, user, invite and audit persistence.

    Methods trust `actor`: authorizing the caller is the API layer's job. `audit` has no
    upper bound on `limit`, so callers clamp it. Invalid input raises ValueError, which
    callers map to a 4xx response.
    """

    def __init__(self, store: RunStore) -> None:
        self.store = store

    @staticmethod
    def record(
        conn: Connection,
        action: str,
        *,
        actor: UUID | None = None,
        enterprise_id: UUID | None = None,
        target: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        """Append an audit event inside the caller's open transaction."""
        conn.execute(
            "INSERT INTO audit_events(actor_user_id, enterprise_id, action, target, detail) "
            "VALUES (%s,%s,%s,%s,%s)",
            (
                actor,
                enterprise_id,
                action,
                None if target is None else audit_target(target),
                Jsonb(detail or {}),
            ),
        )

    def create_enterprise(self, actor: UUID | None, name: str, slug: str) -> dict[str, Any]:
        if not name.strip() or len(name) > MAX_NAME_LENGTH:
            raise ValueError("enterprise name must be 1 to 200 characters")
        if not SLUG_PATTERN.fullmatch(slug):
            raise ValueError("slug must be 2 to 39 lowercase letters, digits or hyphens")
        enterprise_id = uuid4()
        with self.store.connect() as conn:
            try:
                row = conn.execute(
                    "INSERT INTO enterprises(enterprise_id, name, slug) VALUES (%s,%s,%s) "
                    f"RETURNING {ENTERPRISE_COLUMNS}",
                    (enterprise_id, name, slug),
                ).fetchone()
            except UniqueViolation:
                raise ConflictIdentityError("An enterprise with this slug already exists") from None
            self.record(
                conn,
                "enterprise.created",
                actor=actor,
                enterprise_id=enterprise_id,
                target=str(enterprise_id),
                detail={"slug": slug, "name": name},
            )
        assert row is not None
        return row

    def set_enterprise_status(
        self, actor: UUID | None, enterprise_id: UUID, status: str
    ) -> dict[str, Any]:
        if status not in ENTERPRISE_STATUSES:
            raise ValueError("enterprise status must be active or suspended")
        with self.store.connect() as conn:
            current = conn.execute(
                "SELECT status FROM enterprises WHERE enterprise_id=%s FOR UPDATE",
                (enterprise_id,),
            ).fetchone()
            if current is None:
                raise NotFoundError("Enterprise not found")
            row = conn.execute(
                f"UPDATE enterprises SET status=%s WHERE enterprise_id=%s "
                f"RETURNING {ENTERPRISE_COLUMNS}",
                (status, enterprise_id),
            ).fetchone()
            self.record(
                conn,
                "enterprise.status_changed",
                actor=actor,
                enterprise_id=enterprise_id,
                target=str(enterprise_id),
                detail={"from": current["status"], "to": status},
            )
        assert row is not None
        return row

    def list_enterprises(self) -> list[dict[str, Any]]:
        """Enterprises with run, user and key counts; legacy NULL-enterprise runs are excluded."""
        with self.store.connect() as conn:
            return conn.execute(
                "SELECT e.enterprise_id, e.name, e.slug, e.status, e.created_at, "
                "(SELECT count(*) FROM live_runs r WHERE r.enterprise_id = e.enterprise_id) "
                "AS run_count, "
                "(SELECT max(r.created_at) FROM live_runs r "
                "WHERE r.enterprise_id = e.enterprise_id) AS last_run_at, "
                "(SELECT count(*) FROM users u WHERE u.enterprise_id = e.enterprise_id) "
                "AS user_count, "
                "(SELECT count(*) FROM api_keys k WHERE k.enterprise_id = e.enterprise_id "
                "AND k.revoked_at IS NULL) AS active_key_count "
                "FROM enterprises e ORDER BY e.created_at, e.enterprise_id"
            ).fetchall()

    def create_invite(
        self, actor: UUID, email: str, role: str, enterprise_id: UUID | None
    ) -> dict[str, Any]:
        """Create an invite and return its token once; only the token hash is stored."""
        validate_email(email)
        if role not in ROLES:
            raise ValueError("role must be platform_admin or enterprise_member")
        if (role == "platform_admin") != (enterprise_id is None):
            raise ValueError("enterprise_member needs an enterprise; platform_admin has none")
        token = mint_token(INVITE_TOKEN_PREFIX)
        with self.store.connect() as conn:
            if conn.execute("SELECT 1 FROM users WHERE user_id=%s", (actor,)).fetchone() is None:
                raise NotFoundError("Inviting user not found")
            if enterprise_id is not None:
                enterprise = conn.execute(
                    "SELECT status FROM enterprises WHERE enterprise_id=%s FOR SHARE",
                    (enterprise_id,),
                ).fetchone()
                if enterprise is None:
                    raise NotFoundError("Enterprise not found")
                if enterprise["status"] != "active":
                    raise ConflictIdentityError("Enterprise is suspended")
            if conn.execute(
                "SELECT 1 FROM users WHERE lower(email)=lower(%s)", (email,)
            ).fetchone():
                raise ConflictIdentityError("A user with this email already exists")
            expires = conn.execute(
                "INSERT INTO invites(token_hash, email, role, enterprise_id, expires_at, "
                "created_by) VALUES (%s,%s,%s,%s, now() + %s, %s) RETURNING expires_at",
                (
                    hash_token(token),
                    email,
                    role,
                    enterprise_id,
                    timedelta(seconds=INVITE_SECONDS),
                    actor,
                ),
            ).fetchone()
            self.record(
                conn,
                "invite.created",
                actor=actor,
                enterprise_id=enterprise_id,
                target=email.lower(),
                detail={"role": role},
            )
        assert expires is not None
        return {"token": token, "expires_at": expires["expires_at"], "email": email}

    def accept_invite(self, token: str, password: str) -> dict[str, Any]:
        """Create the invited user and mark the invite used in one transaction."""
        validate_password(password)
        try:
            token_hash = hash_token(token)
        except ValueError:
            raise InviteInvalidError("Invite is invalid or expired") from None
        password_hash = hash_password(password)
        with self.store.connect() as conn:
            invite = conn.execute(
                "SELECT email, role, enterprise_id FROM invites WHERE token_hash=%s "
                "AND accepted_at IS NULL AND expires_at > now() FOR UPDATE",
                (token_hash,),
            ).fetchone()
            if invite is None:
                raise InviteInvalidError("Invite is invalid or expired")
            if invite["enterprise_id"] is not None:
                enterprise = conn.execute(
                    "SELECT status FROM enterprises WHERE enterprise_id=%s FOR SHARE",
                    (invite["enterprise_id"],),
                ).fetchone()
                if enterprise is None or enterprise["status"] != "active":
                    raise InviteInvalidError("Invite is invalid or expired")
            user = self.insert_user(
                conn, invite["email"], password_hash, invite["role"], invite["enterprise_id"]
            )
            conn.execute("UPDATE invites SET accepted_at=now() WHERE token_hash=%s", (token_hash,))
            self.record(
                conn,
                "invite.accepted",
                actor=user["user_id"],
                enterprise_id=user["enterprise_id"],
                target=invite["email"].lower(),
                detail={"role": invite["role"]},
            )
        return user

    def create_platform_admin(self, email: str, password: str) -> dict[str, Any]:
        validate_email(email)
        validate_password(password)
        password_hash = hash_password(password)
        with self.store.connect() as conn:
            user = self.insert_user(conn, email, password_hash, "platform_admin", None)
            self.record(
                conn,
                "user.created",
                actor=None,
                target=email.lower(),
                detail={"role": "platform_admin"},
            )
        return user

    @staticmethod
    def email_taken(conn: Connection, email: str) -> bool:
        return (
            conn.execute("SELECT 1 FROM users WHERE lower(email)=lower(%s)", (email,)).fetchone()
            is not None
        )

    @staticmethod
    def insert_user(
        conn: Connection,
        email: str,
        password_hash: str,
        role: str,
        enterprise_id: UUID | None,
    ) -> dict[str, Any]:
        # The pre-check gives a clear error; the unique index closes the concurrent race.
        if IdentityStore.email_taken(conn, email):
            raise ConflictIdentityError("A user with this email already exists")
        try:
            row = conn.execute(
                "INSERT INTO users(user_id, email, password_hash, role, enterprise_id) "
                f"VALUES (%s,%s,%s,%s,%s) RETURNING {USER_COLUMNS}",
                (uuid4(), email, password_hash, role, enterprise_id),
            ).fetchone()
        except UniqueViolation:
            raise ConflictIdentityError("A user with this email already exists") from None
        assert row is not None
        return row

    def set_user_status(self, actor: UUID, user_id: UUID, status: str) -> dict[str, Any]:
        if status not in USER_STATUSES:
            raise ValueError("user status must be active or deactivated")
        with self.store.connect() as conn:
            current = conn.execute(
                "SELECT status FROM users WHERE user_id=%s FOR UPDATE", (user_id,)
            ).fetchone()
            if current is None:
                raise NotFoundError("User not found")
            row = conn.execute(
                f"UPDATE users SET status=%s WHERE user_id=%s RETURNING {USER_COLUMNS}",
                (status, user_id),
            ).fetchone()
            assert row is not None
            if status == "deactivated":
                conn.execute(
                    "UPDATE sessions SET revoked_at=now() WHERE user_id=%s AND revoked_at IS NULL",
                    (user_id,),
                )
            self.record(
                conn,
                "user.status_changed",
                actor=actor,
                enterprise_id=row["enterprise_id"],
                target=str(user_id),
                detail={"from": current["status"], "to": status},
            )
        return row

    def list_users(self, enterprise_id: UUID | None) -> list[dict[str, Any]]:
        """Users of one enterprise, or every user when `enterprise_id` is None."""
        with self.store.connect() as conn:
            return conn.execute(
                f"SELECT {USER_COLUMNS} FROM users "
                "WHERE (%s::uuid IS NULL OR enterprise_id = %s::uuid) "
                "ORDER BY created_at, user_id",
                (enterprise_id, enterprise_id),
            ).fetchall()

    def audit(self, before: int | None, limit: int) -> dict[str, Any]:
        """Newest-first audit events; pass `next_cursor` back as `before` for the next page."""
        if limit < 1:
            raise ValueError("limit must be at least 1")
        with self.store.connect() as conn:
            rows = conn.execute(
                f"SELECT {AUDIT_COLUMNS} FROM audit_events "
                "WHERE (%s::bigint IS NULL OR event_id < %s::bigint) "
                "ORDER BY event_id DESC LIMIT %s",
                (before, before, limit + 1),
            ).fetchall()
        page = rows[:limit]
        return {
            "events": page,
            "next_cursor": page[-1]["event_id"] if len(rows) > limit else None,
        }
