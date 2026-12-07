"""Enterprises, users, invites and the append-only audit log.

Every mutating method commits its audit event in the same transaction as the change,
so a rolled-back change leaves no audit row. Audit `detail` never carries tokens,
passwords or hashes. Callers map the error classes to HTTP statuses.
"""

import hashlib
import re
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.errors import LockNotAvailable, UniqueViolation
from psycopg.types.json import Jsonb

from agentwatch_worker.credentials import (
    DUMMY_PASSWORD_HASH,
    hash_password,
    hash_token,
    mint_token,
    validate_password,
    verify_password,
    visible_prefix,
)
from agentwatch_worker.enterprise_profile import PROFILE_SCHEMA_VERSION
from agentwatch_worker.identity_limits import (
    INVITE_SECONDS,
    KEY_USED_UPDATE_SECONDS,
    LOGIN_FAILURE_LIMIT,
    LOGIN_FAILURE_WINDOW_SECONDS,
    LOGIN_LOCK_TIMEOUT_SECONDS,
    LOGIN_STATEMENT_TIMEOUT_SECONDS,
    SESSION_ABSOLUTE_SECONDS,
    SESSION_IDLE_SECONDS,
)
from agentwatch_worker.store import RunStore

INVITE_TOKEN_PREFIX = "aw_inv_"
SESSION_TOKEN_PREFIX = "aw_sess_"
API_KEY_PREFIX = "aw_live_"
LOGIN_FAILED_MESSAGE = "Invalid email or password"
# First key of the two-integer advisory lock serializing login attempts per email. The
# two-integer key space is separate from the single-bigint one the migration (730501),
# run-creation (730502) and policy (730503) locks use, so an attacker-chosen email cannot
# collide with them; the number is distinct (attribution uses 730504) so a grep finds one
# lock per number.
LOGIN_LOCK_NAMESPACE = 730505
ROLES = ("platform_admin", "enterprise_member")
ENTERPRISE_STATUSES = ("active", "suspended")
USER_STATUSES = ("active", "deactivated")
MAX_EMAIL_LENGTH = 254
MAX_NAME_LENGTH = 200
MAX_AUDIT_TARGET_LENGTH = 254
# Failed sign-ins whose typed value is not an email are counted and audited under this digest.
HASHED_LOGIN_KEY_PREFIX = "hash:"
HASHED_LOGIN_KEY_HEX_LENGTH = 16
# Must equal the slug rule of the enterprise API (2 to 39 characters); Task 8 imports it.
SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}$")

ENTERPRISE_COLUMNS = "enterprise_id, name, slug, status, created_at"
# password_hash is deliberately absent: it must never leave the store through these dicts.
USER_COLUMNS = "user_id, email, role, enterprise_id, status, created_at"
# key_hash is deliberately absent: it must never leave the store through these dicts.
KEY_COLUMNS = (
    "key_id, enterprise_id, name, visible_prefix, created_by, created_at, last_used_at, revoked_at"
)
AUDIT_COLUMNS = "event_id, at, actor_user_id, enterprise_id, action, target, detail"


class IdentityError(Exception):
    """Base class for identity failures that callers translate into HTTP responses."""


class NotFoundError(IdentityError):
    """The enterprise or user does not exist (404)."""


class ConflictIdentityError(IdentityError):
    """A duplicate slug or email, or a suspended enterprise (409)."""


class InviteInvalidError(IdentityError):
    """The invite token is unknown, expired, already used or no longer usable (400)."""


class ResetInvalidError(IdentityError):
    """The password-reset token is unknown, expired, already used or no longer usable (400)."""


class AuthFailedError(IdentityError):
    """Login failed; one generic message covers every cause (401)."""


class RateLimitedError(IdentityError):
    """Too many recent failed logins for this email (429)."""


class CurrentPasswordError(IdentityError):
    """A password change presented the wrong current password (400)."""


class SessionInvalidError(IdentityError):
    """The session presented for a password change is no longer live (401)."""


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


def login_key(email: str) -> str:
    """Normalize a presented email for the failure count and audit target.

    A plausible email (it encodes as UTF-8 and passes `validate_email`, which also rejects NUL
    and other unprintable characters) is kept lowercase, so admins can read whose sign-in
    failed. Anything else, such as a password with a space typed into the email field, is
    kept only as a digest, so the admin-readable audit log does not hold it; a password that
    passes the email check is still stored as typed. The failure count applies to the digest
    too. A digest key never equals the presented email, so it is never looked up.
    """
    lowered = email.lower()
    try:
        lowered.encode("utf-8")
        validate_email(lowered)
    except ValueError:
        # surrogatepass keeps distinct unencodable inputs distinct in the digest.
        digest = hashlib.sha256(lowered.encode("utf-8", "surrogatepass")).hexdigest()
        return HASHED_LOGIN_KEY_PREFIX + digest[:HASHED_LOGIN_KEY_HEX_LENGTH]
    return lowered


class IdentityStore:
    """Enterprise, user, invite and audit persistence.

    Methods trust `actor`: authorizing the caller is the API layer's job. `audit` has no
    upper bound on `limit`, so callers clamp it. Invalid input raises ValueError, which
    callers map to a 4xx response.
    """

    def __init__(self, store: RunStore) -> None:
        self.store = store

    def has_enterprises(self) -> bool:
        """Whether any enterprise exists, whatever its status."""
        with self.store.connect() as conn:
            row = conn.execute("SELECT EXISTS (SELECT 1 FROM enterprises) AS found").fetchone()
        assert row is not None
        return bool(row["found"])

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

    def create_enterprise(
        self,
        actor: UUID | None,
        name: str,
        slug: str,
        profile: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create an enterprise, and its declared profile in the same transaction when given.

        A profile that cannot be stored creates nothing: the enterprise row rolls back with it.
        """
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
                detail={"slug": slug, "name": name, "with_profile": profile is not None},
            )
            if profile is not None:
                conn.execute(
                    "INSERT INTO enterprise_profiles(enterprise_id, schema_version, profile, "
                    "updated_by) VALUES (%s,%s,%s,%s)",
                    (enterprise_id, PROFILE_SCHEMA_VERSION, Jsonb(profile), actor),
                )
        assert row is not None
        return row

    def get_enterprise_profile(self, enterprise_id: UUID) -> dict[str, Any]:
        """The declared profile, or `profile: None` for an enterprise that has none yet."""
        with self.store.connect() as conn:
            if (
                conn.execute(
                    "SELECT 1 FROM enterprises WHERE enterprise_id=%s", (enterprise_id,)
                ).fetchone()
                is None
            ):
                raise NotFoundError("Enterprise not found")
            row = conn.execute(
                "SELECT schema_version, profile, updated_at FROM enterprise_profiles "
                "WHERE enterprise_id=%s",
                (enterprise_id,),
            ).fetchone()
        return {
            "enterprise_id": enterprise_id,
            "schema_version": None if row is None else row["schema_version"],
            "profile": None if row is None else row["profile"],
            "updated_at": None if row is None else row["updated_at"],
        }

    def put_enterprise_profile(
        self,
        actor: UUID | None,
        enterprise_id: UUID,
        profile: dict[str, Any],
        expected_updated_at: datetime | None,
    ) -> dict[str, Any]:
        """Create or replace the profile; a stale `expected_updated_at` is refused, not merged.

        `None` means the caller read no profile, so it may only create one. The audit event
        names the sections that changed, never their contents.
        """
        with self.store.connect() as conn:
            if (
                conn.execute(
                    "SELECT 1 FROM enterprises WHERE enterprise_id=%s FOR UPDATE",
                    (enterprise_id,),
                ).fetchone()
                is None
            ):
                raise NotFoundError("Enterprise not found")
            current = conn.execute(
                "SELECT profile, updated_at FROM enterprise_profiles "
                "WHERE enterprise_id=%s FOR UPDATE",
                (enterprise_id,),
            ).fetchone()
            if current is None:
                if expected_updated_at is not None:
                    raise ConflictIdentityError("The profile changed since it was read")
                row = conn.execute(
                    "INSERT INTO enterprise_profiles(enterprise_id, schema_version, profile, "
                    "updated_by) VALUES (%s,%s,%s,%s) RETURNING schema_version, profile, updated_at",
                    (enterprise_id, PROFILE_SCHEMA_VERSION, Jsonb(profile), actor),
                ).fetchone()
                action, sections = "enterprise.profile_created", sorted(profile)
            else:
                if expected_updated_at != current["updated_at"]:
                    raise ConflictIdentityError("The profile changed since it was read")
                row = conn.execute(
                    "UPDATE enterprise_profiles SET schema_version=%s, profile=%s, "
                    "updated_at=now(), updated_by=%s WHERE enterprise_id=%s "
                    "RETURNING schema_version, profile, updated_at",
                    (PROFILE_SCHEMA_VERSION, Jsonb(profile), actor, enterprise_id),
                ).fetchone()
                action = "enterprise.profile_updated"
                before = current["profile"]
                sections = sorted(
                    key
                    for key in profile.keys() | before.keys()
                    if profile.get(key) != before.get(key)
                )
            self.record(
                conn,
                action,
                actor=actor,
                enterprise_id=enterprise_id,
                target=str(enterprise_id),
                detail={"sections": sections},
            )
        assert row is not None
        return {
            "enterprise_id": enterprise_id,
            "schema_version": row["schema_version"],
            "profile": row["profile"],
            "updated_at": row["updated_at"],
        }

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
            if status == "suspended":
                # Pending links must not revive on reactivation: expire every unused invite and
                # reset link of the enterprise, so an admin has to issue fresh ones.
                conn.execute(
                    "UPDATE invites SET expires_at=now() WHERE enterprise_id=%s "
                    "AND accepted_at IS NULL AND expires_at > now()",
                    (enterprise_id,),
                )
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
                "AND k.revoked_at IS NULL) AS active_key_count, "
                # Declared, not measured: null when the enterprise has no declared cluster.
                "(SELECT sum((c->>'node_count')::bigint * (c->>'gpus_per_node')::bigint) "
                "FROM enterprise_profiles p, jsonb_array_elements("
                "coalesce(p.profile->'infrastructure'->'clusters', '[]'::jsonb)) c "
                "WHERE p.enterprise_id = e.enterprise_id) AS declared_gpu_count, "
                "(SELECT sum((c->>'node_count')::bigint) "
                "FROM enterprise_profiles p, jsonb_array_elements("
                "coalesce(p.profile->'infrastructure'->'clusters', '[]'::jsonb)) c "
                "WHERE p.enterprise_id = e.enterprise_id) AS declared_node_count "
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
        """Create the invited user, mark the invite used and open their first session.

        All three happen in one transaction, so a consumed invite always yields a session.
        The result has the shape of `login`. Accepting never consults the failed-login limit,
        which an attacker could otherwise exhaust for an invitee's email to strand the invite.
        """
        validate_password(password)
        try:
            token_hash = hash_token(token)
        except ValueError:
            raise InviteInvalidError("Invite is invalid or expired") from None
        password_hash = hash_password(password)
        with self.store.connect() as conn:
            invite = conn.execute(
                "SELECT i.email, i.role, i.enterprise_id, c.status AS creator_status "
                "FROM invites i LEFT JOIN users c ON c.user_id = i.created_by "
                "WHERE i.token_hash=%s AND i.purpose='invite' AND i.accepted_at IS NULL "
                "AND i.expires_at > now() FOR UPDATE OF i",
                (token_hash,),
            ).fetchone()
            if invite is None:
                raise InviteInvalidError("Invite is invalid or expired")
            # An invite made by an account that has since been deactivated no longer stands,
            # even when it predates the expiry done at deactivation.
            if invite["creator_status"] not in (None, "active"):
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
            session = self._open_session(conn, login_key(invite["email"]), user["user_id"])
            if session is None:
                # Unreachable for a user inserted in this transaction; rolling back keeps the
                # invite usable instead of consuming it without a session.
                raise InviteInvalidError("Invite is invalid or expired")
        return session

    def create_password_reset(self, actor: UUID, user_id: UUID) -> dict[str, Any]:
        """Issue a single-use reset token for an active user and return it once.

        The token reuses the invite lifetime and storage (`purpose='password_reset'`); only its
        hash is stored. A newer token supersedes any unused older one for the same user. A
        deactivated user or a user of a suspended enterprise cannot sign in, so issuing one is a
        conflict.
        """
        token = mint_token(INVITE_TOKEN_PREFIX)
        with self.store.connect() as conn:
            if conn.execute("SELECT 1 FROM users WHERE user_id=%s", (actor,)).fetchone() is None:
                raise NotFoundError("Resetting user not found")
            user = conn.execute(
                "SELECT u.email, u.role, u.enterprise_id, u.status, "
                "e.status AS enterprise_status FROM users u "
                "LEFT JOIN enterprises e ON e.enterprise_id = u.enterprise_id "
                "WHERE u.user_id=%s FOR UPDATE OF u",
                (user_id,),
            ).fetchone()
            if user is None:
                raise NotFoundError("User not found")
            if user["status"] != "active":
                raise ConflictIdentityError("User is deactivated")
            if user["enterprise_status"] not in (None, "active"):
                raise ConflictIdentityError("Enterprise is suspended")
            conn.execute(
                "UPDATE invites SET expires_at=now() WHERE user_id=%s AND purpose='password_reset' "
                "AND accepted_at IS NULL AND expires_at > now()",
                (user_id,),
            )
            expires = conn.execute(
                "INSERT INTO invites(token_hash, email, role, enterprise_id, expires_at, "
                "created_by, purpose, user_id) "
                "VALUES (%s,%s,%s,%s, now() + %s, %s, 'password_reset', %s) RETURNING expires_at",
                (
                    hash_token(token),
                    user["email"],
                    user["role"],
                    user["enterprise_id"],
                    timedelta(seconds=INVITE_SECONDS),
                    actor,
                    user_id,
                ),
            ).fetchone()
            self.record(
                conn,
                "password.reset_requested",
                actor=actor,
                enterprise_id=user["enterprise_id"],
                target=str(user_id),
            )
        assert expires is not None
        return {"token": token, "expires_at": expires["expires_at"], "email": user["email"]}

    def reset_password(self, token: str, password: str) -> dict[str, Any]:
        """Consume a reset token, set the new password and open a session for the user.

        One transaction: the token is consumed, the argon2id hash replaced, every earlier
        session of the user revoked and a fresh one opened, so a rejected attempt leaves the
        token usable. The result has the shape of `login`. The per-email failed-login count is
        derived from append-only audit rows, so there is nothing to clear; this session is
        returned directly and does not consult the limit.

        The reset takes the per-email advisory lock that `login` holds, so a login that already
        verified the old password finishes (and its session is revoked here) before the hash
        changes, and a later login waits and sees the new hash. Locks are taken in the order
        advisory lock, user row, invite row, which matches `login` and `create_password_reset`;
        the invite row is first read without a lock only to learn whose lock to take.
        """
        validate_password(password)
        try:
            token_hash = hash_token(token)
        except ValueError:
            raise ResetInvalidError("Reset link is invalid or expired") from None
        password_hash = hash_password(password)
        with self.store.connect() as conn:
            target = conn.execute(
                "SELECT user_id, email FROM invites WHERE token_hash=%s "
                "AND purpose='password_reset' AND accepted_at IS NULL AND expires_at > now()",
                (token_hash,),
            ).fetchone()
            if target is None:
                raise ResetInvalidError("Reset link is invalid or expired")
            conn.execute(
                "SELECT set_config('lock_timeout', %s, true)", (f"{LOGIN_LOCK_TIMEOUT_SECONDS}s",)
            )
            try:
                conn.execute(
                    "SELECT pg_advisory_xact_lock(%s, hashtext(%s))",
                    (LOGIN_LOCK_NAMESPACE, login_key(target["email"])),
                )
            except LockNotAvailable:
                raise RateLimitedError("Too many attempts; try again later") from None
            # Row locks below wait as long as their holders' short transactions run.
            conn.execute("SELECT set_config('lock_timeout', '0', true)")
            user = conn.execute(
                "SELECT enterprise_id, status FROM users WHERE user_id=%s FOR UPDATE",
                (target["user_id"],),
            ).fetchone()
            # Re-check under the row lock: another reset, a newer token or a password change may
            # have used or expired it. clock_timestamp(), not now(): now() is this transaction's
            # start, so a token expired (expires_at=now()) by a transaction that began later but
            # committed while this one waited for the locks would still look valid.
            reset = conn.execute(
                "SELECT user_id, email FROM invites WHERE token_hash=%s "
                "AND purpose='password_reset' AND accepted_at IS NULL "
                "AND expires_at > clock_timestamp() FOR UPDATE",
                (token_hash,),
            ).fetchone()
            if reset is None or user is None or user["status"] != "active":
                raise ResetInvalidError("Reset link is invalid or expired")
            conn.execute(
                "UPDATE users SET password_hash=%s WHERE user_id=%s",
                (password_hash, reset["user_id"]),
            )
            conn.execute(
                "UPDATE sessions SET revoked_at=now() WHERE user_id=%s AND revoked_at IS NULL",
                (reset["user_id"],),
            )
            conn.execute("UPDATE invites SET accepted_at=now() WHERE token_hash=%s", (token_hash,))
            self.record(
                conn,
                "password.reset",
                actor=reset["user_id"],
                enterprise_id=user["enterprise_id"],
                target=str(reset["user_id"]),
            )
            session = self._open_session(conn, login_key(reset["email"]), reset["user_id"])
            if session is None:
                # The enterprise was suspended after the token was issued; rolling back keeps
                # the old password and the token intact.
                raise ResetInvalidError("Reset link is invalid or expired")
        return session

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

    def set_user_status(
        self, actor: UUID, user_id: UUID, status: str, *, revoke_keys: bool = False
    ) -> dict[str, Any]:
        """Change a user's status; the result is the user plus `keys_revoked`.

        Deactivating revokes the user's sessions and expires their pending reset link. With
        `revoke_keys` it also revokes, in the same transaction, every active SDK key whose
        `created_by` is this user (keys belong to the enterprise; their creator is the only
        user link a key has, so a key with no recorded creator is never revoked here). Each
        revoked key gets its own `key.revoked` audit event.
        """
        if status not in USER_STATUSES:
            raise ValueError("user status must be active or deactivated")
        if revoke_keys and status != "deactivated":
            raise ValueError("revoke_keys applies only when deactivating a user")
        keys_revoked = 0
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
                # A pending reset link must not revive when the account is reactivated.
                conn.execute(
                    "UPDATE invites SET expires_at=now() WHERE user_id=%s "
                    "AND purpose='password_reset' AND accepted_at IS NULL AND expires_at > now()",
                    (user_id,),
                )
                # Nor may what a deactivated admin issued: an unused invite or reset link they
                # created would otherwise still open an account, or take one over, for up to
                # the invite lifetime.
                conn.execute(
                    "UPDATE invites SET expires_at=now() WHERE created_by=%s "
                    "AND accepted_at IS NULL AND expires_at > now()",
                    (user_id,),
                )
            if revoke_keys:
                keys_revoked = self._revoke_keys_created_by(conn, actor, user_id)
            detail: dict[str, Any] = {"from": current["status"], "to": status}
            if revoke_keys:
                detail["keys_revoked"] = keys_revoked
            self.record(
                conn,
                "user.status_changed",
                actor=actor,
                enterprise_id=row["enterprise_id"],
                target=str(user_id),
                detail=detail,
            )
        return row | {"keys_revoked": keys_revoked}

    def _revoke_keys_created_by(self, conn: Connection, actor: UUID, user_id: UUID) -> int:
        """Revoke the creator's active keys inside the caller's transaction; return the count."""
        revoked = conn.execute(
            "UPDATE api_keys SET revoked_at=now() WHERE created_by=%s AND revoked_at IS NULL "
            "RETURNING key_id, enterprise_id, name",
            (user_id,),
        ).fetchall()
        for key in revoked:
            self.record(
                conn,
                "key.revoked",
                actor=actor,
                enterprise_id=key["enterprise_id"],
                target=str(key["key_id"]),
                detail={"name": key["name"], "reason": "creator_deactivated"},
            )
        return len(revoked)

    def revoke_user_sessions(self, actor: UUID, user_id: UUID) -> dict[str, Any]:
        """End every live session of a user now; the result is the user plus `sessions_revoked`.

        The password and any pending reset link are unchanged, so the user can sign in again
        with their current password. The user row is locked first, as `set_user_status` does,
        so a sign-in finishing at the same moment either opens its session before the
        revocation (and loses it) or after it.
        """
        with self.store.connect() as conn:
            user = conn.execute(
                f"SELECT {USER_COLUMNS} FROM users WHERE user_id=%s FOR UPDATE", (user_id,)
            ).fetchone()
            if user is None:
                raise NotFoundError("User not found")
            revoked = conn.execute(
                "UPDATE sessions SET revoked_at=now() WHERE user_id=%s AND revoked_at IS NULL "
                "AND expires_at > now()",
                (user_id,),
            ).rowcount
            self.record(
                conn,
                "user.sessions_revoked",
                actor=actor,
                enterprise_id=user["enterprise_id"],
                target=str(user_id),
                detail={"sessions_revoked": revoked},
            )
        return user | {"sessions_revoked": revoked}

    def change_password(
        self, session_token: str, current_password: str, new_password: str
    ) -> dict[str, Any]:
        """Change the signed-in user's password and end their other sessions.

        The current password is verified under the same per-email advisory lock and failure
        count as `login`: a wrong current password is recorded as a `login.failed` row (detail
        `{"via": "change_password"}`), so it counts toward, and is refused by, the sign-in
        lockout. On success the argon2id hash is replaced, every other live session of the user
        is revoked (the presenting session stays live), any unused reset link of the user is
        expired and `password.changed` is audited, all in one transaction. Locks are taken in
        the order advisory lock, user row, then session and invite rows, as `reset_password`
        takes them. The result carries `other_sessions_revoked`.

        A new password equal to the current one is a ValueError, raised after the session and
        lockout checks (so a dead session is still SessionInvalidError and a locked-out email
        RateLimitedError) but before the current password is verified or a failure counted.
        Comparing the two presented strings suffices: the change only goes ahead when
        `current_password` verifies against the stored hash, and argon2 hashes the exact text.
        """
        validate_password(new_password)
        try:
            token_hash = hash_token(session_token)
        except ValueError:
            raise SessionInvalidError("Session is not live") from None
        new_hash = hash_password(new_password)
        verified = False
        revoked = 0
        with self.store.connect() as conn:
            # Read without a lock only to learn whose advisory lock to take.
            owner = conn.execute(
                "SELECT u.user_id, u.email FROM sessions s JOIN users u ON u.user_id = s.user_id "
                "WHERE s.token_hash=%s AND s.revoked_at IS NULL AND s.expires_at > now()",
                (token_hash,),
            ).fetchone()
            if owner is None:
                raise SessionInvalidError("Session is not live")
            key = login_key(owner["email"])
            conn.execute(
                "SELECT set_config('lock_timeout', %s, true), "
                "set_config('statement_timeout', %s, true)",
                (f"{LOGIN_LOCK_TIMEOUT_SECONDS}s", f"{LOGIN_STATEMENT_TIMEOUT_SECONDS}s"),
            )
            try:
                conn.execute(
                    "SELECT pg_advisory_xact_lock(%s, hashtext(%s))", (LOGIN_LOCK_NAMESPACE, key)
                )
            except LockNotAvailable:
                raise RateLimitedError("Too many attempts; try again later") from None
            # Row locks below wait as long as their holders' short transactions run.
            conn.execute("SELECT set_config('lock_timeout', '0', true)")
            failures = conn.execute(
                "SELECT count(*) AS n FROM audit_events WHERE action='login.failed' "
                "AND target=%s AND at > now() - %s",
                (key, timedelta(seconds=LOGIN_FAILURE_WINDOW_SECONDS)),
            ).fetchone()
            assert failures is not None
            if failures["n"] >= LOGIN_FAILURE_LIMIT:
                raise RateLimitedError("Too many failed attempts; try again later")
            user = conn.execute(
                "SELECT enterprise_id, status, password_hash FROM users WHERE user_id=%s "
                "FOR UPDATE",
                (owner["user_id"],),
            ).fetchone()
            # Re-check under the user lock: a deactivation or sign-out everywhere that
            # committed meanwhile has revoked this session.
            live = conn.execute(
                "SELECT 1 FROM sessions WHERE token_hash=%s AND revoked_at IS NULL "
                "AND expires_at > now() FOR UPDATE",
                (token_hash,),
            ).fetchone()
            if user is None or user["status"] != "active" or live is None:
                raise SessionInvalidError("Session is not live")
            if new_password == current_password:
                raise ValueError("new password must differ from the current password")
            verified = verify_password(current_password, user["password_hash"])
            if not verified:
                self.record(
                    conn,
                    "login.failed",
                    actor=owner["user_id"],
                    enterprise_id=user["enterprise_id"],
                    target=key,
                    detail={"via": "change_password"},
                )
            else:
                conn.execute(
                    "UPDATE users SET password_hash=%s WHERE user_id=%s",
                    (new_hash, owner["user_id"]),
                )
                revoked = conn.execute(
                    "UPDATE sessions SET revoked_at=now() WHERE user_id=%s "
                    "AND revoked_at IS NULL AND expires_at > now() AND token_hash <> %s",
                    (owner["user_id"], token_hash),
                ).rowcount
                # A reset link issued before the change must not replace the password the user
                # just chose: whoever holds it could otherwise take the account over.
                conn.execute(
                    "UPDATE invites SET expires_at=now() WHERE user_id=%s "
                    "AND purpose='password_reset' AND accepted_at IS NULL AND expires_at > now()",
                    (owner["user_id"],),
                )
                self.record(
                    conn,
                    "password.changed",
                    actor=owner["user_id"],
                    enterprise_id=user["enterprise_id"],
                    target=str(owner["user_id"]),
                    detail={"other_sessions_revoked": revoked},
                )
        # Raised after the with block commits, so the failure is counted.
        if not verified:
            raise CurrentPasswordError("Current password is incorrect")
        return {"other_sessions_revoked": revoked}

    def list_users(self, enterprise_id: UUID | None) -> list[dict[str, Any]]:
        """Users of one enterprise, or every user when `enterprise_id` is None."""
        with self.store.connect() as conn:
            return conn.execute(
                f"SELECT {USER_COLUMNS} FROM users "
                "WHERE (%s::uuid IS NULL OR enterprise_id = %s::uuid) "
                "ORDER BY created_at, user_id",
                (enterprise_id, enterprise_id),
            ).fetchall()

    def describe_user(self, user_id: UUID) -> dict[str, Any] | None:
        """The user with their enterprise's name and status, or None if the user is gone."""
        with self.store.connect() as conn:
            return conn.execute(
                "SELECT u.user_id, u.email, u.role, u.status, u.enterprise_id, "
                "e.name AS enterprise_name, e.status AS enterprise_status FROM users u "
                "LEFT JOIN enterprises e ON e.enterprise_id = u.enterprise_id "
                "WHERE u.user_id=%s",
                (user_id,),
            ).fetchone()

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

    def login(self, email: str, password: str) -> dict[str, Any]:
        """Verify credentials and open a session; every failure raises one generic error.

        Unknown, deactivated and suspended-enterprise accounts each cost exactly one
        argon2 verification (against a dummy hash) so timing does not reveal which
        accounts exist. The failure rate limit counts audit rows for the email, whether
        or not the account exists, and applies before the password is verified.

        Attempts for one login key are serialized by an advisory lock held across the
        count, the verification and the failure or session write, so parallel requests
        cannot all pass the count. Other keys are not blocked.
        """
        key = login_key(email)
        with self.store.connect() as conn:
            conn.execute(
                "SELECT set_config('lock_timeout', %s, true), "
                "set_config('statement_timeout', %s, true)",
                (f"{LOGIN_LOCK_TIMEOUT_SECONDS}s", f"{LOGIN_STATEMENT_TIMEOUT_SECONDS}s"),
            )
            try:
                conn.execute(
                    "SELECT pg_advisory_xact_lock(%s, hashtext(%s))", (LOGIN_LOCK_NAMESPACE, key)
                )
            except LockNotAvailable:
                raise RateLimitedError("Too many failed logins; try again later") from None
            # The count below must see failures committed by attempts that held this lock
            # before us, which relies on the default READ COMMITTED isolation.
            failures = conn.execute(
                "SELECT count(*) AS n FROM audit_events WHERE action='login.failed' "
                "AND target=%s AND at > now() - %s",
                (key, timedelta(seconds=LOGIN_FAILURE_WINDOW_SECONDS)),
            ).fetchone()
            assert failures is not None
            if failures["n"] >= LOGIN_FAILURE_LIMIT:
                raise RateLimitedError("Too many failed logins; try again later")
            # Look up only when the key is the presented email itself, never a digest key:
            # a hostile "a\ud800@x.com" must not match the real account "a?@x.com", and an
            # over-long email cannot match a stored one.
            user = (
                conn.execute(
                    "SELECT u.user_id, u.email, u.role, u.enterprise_id, u.status, u.created_at, "
                    "u.password_hash, e.status AS enterprise_status FROM users u "
                    "LEFT JOIN enterprises e ON e.enterprise_id = u.enterprise_id "
                    "WHERE lower(u.email) = lower(%s)",
                    (key,),
                ).fetchone()
                if key == email.lower() and len(email) <= MAX_EMAIL_LENGTH
                else None
            )
            usable = (
                user is not None
                and user["status"] == "active"
                and user["enterprise_status"] in (None, "active")
            )
            stored_hash = (
                user["password_hash"] if usable and user is not None else DUMMY_PASSWORD_HASH
            )
            verified = verify_password(password, stored_hash)
            if usable and verified and user is not None:
                session = self._open_session(conn, key, user["user_id"])
                if session is not None:
                    return session
            self.record(
                conn,
                "login.failed",
                actor=None if user is None else user["user_id"],
                enterprise_id=None if user is None else user["enterprise_id"],
                target=key,
            )
        # Raised after the with block commits, so the failure is counted.
        raise AuthFailedError(LOGIN_FAILED_MESSAGE)

    def _open_session(self, conn: Connection, key: str, user_id: UUID) -> dict[str, Any] | None:
        """Create a session if the user is still active; None if it changed meanwhile."""
        token = mint_token(SESSION_TOKEN_PREFIX)
        # FOR SHARE blocks a concurrent deactivation until this session row exists,
        # so set_user_status's session revocation then covers it.
        user = conn.execute(
            f"SELECT {USER_COLUMNS}, "
            "(SELECT status FROM enterprises e WHERE e.enterprise_id = users.enterprise_id) "
            "AS enterprise_status FROM users WHERE user_id=%s FOR SHARE",
            (user_id,),
        ).fetchone()
        if user is None:
            return None
        enterprise_status = user.pop("enterprise_status")
        if user["status"] != "active" or enterprise_status not in (None, "active"):
            return None
        expires = conn.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at) "
            "VALUES (%s,%s, now() + %s) RETURNING expires_at",
            (hash_token(token), user_id, timedelta(seconds=SESSION_ABSOLUTE_SECONDS)),
        ).fetchone()
        assert expires is not None
        self.record(
            conn,
            "login.succeeded",
            actor=user_id,
            enterprise_id=user["enterprise_id"],
            target=key,
        )
        return {"session_token": token, "expires_at": expires["expires_at"], "user": user}

    def logout(self, session_token: str) -> None:
        """Revoke a session; an unknown, unencodable or already revoked token is a no-op."""
        try:
            token_hash = hash_token(session_token)
        except ValueError:
            return
        with self.store.connect() as conn:
            row = conn.execute(
                "UPDATE sessions s SET revoked_at=now() FROM users u "
                "WHERE s.token_hash=%s AND s.revoked_at IS NULL AND u.user_id = s.user_id "
                "RETURNING u.user_id, u.enterprise_id",
                (token_hash,),
            ).fetchone()
            if row is not None:
                self.record(
                    conn,
                    "logout",
                    actor=row["user_id"],
                    enterprise_id=row["enterprise_id"],
                    target=str(row["user_id"]),
                )

    def resolve_session(self, token: str) -> dict[str, Any] | None:
        """Return the session's user and enterprise status, or None if it is not live.

        Deactivated users and suspended enterprises are returned with their statuses so
        the API layer can answer 403 rather than 401. last_seen_at is refreshed only for a
        usable account: a token held by a deactivated user or a suspended enterprise must not
        keep its idle timer alive by polling, or reactivation would revive it. An expired,
        idle or revoked session is left untouched.
        """
        try:
            token_hash = hash_token(token)
        except ValueError:
            return None
        idle = timedelta(seconds=SESSION_IDLE_SECONDS)
        with self.store.connect() as conn:
            return conn.execute(
                "WITH who AS (SELECT u.user_id, u.email, u.role, u.enterprise_id, "
                "u.status AS user_status, e.status AS enterprise_status FROM sessions s "
                "JOIN users u ON u.user_id = s.user_id "
                "LEFT JOIN enterprises e ON e.enterprise_id = u.enterprise_id "
                "WHERE s.token_hash=%s AND s.revoked_at IS NULL AND s.expires_at > now() "
                "AND s.last_seen_at > now() - %s), "
                "touched AS (UPDATE sessions SET last_seen_at=now() "
                "WHERE token_hash=%s AND revoked_at IS NULL AND expires_at > now() "
                "AND last_seen_at > now() - %s AND EXISTS (SELECT 1 FROM who "
                "WHERE user_status='active' AND (enterprise_id IS NULL "
                "OR enterprise_status='active')) RETURNING 1) "
                "SELECT * FROM who",
                (token_hash, idle, token_hash, idle),
            ).fetchone()

    def create_key(self, actor: UUID, enterprise_id: UUID, name: str) -> dict[str, Any]:
        """Create an SDK key and return its token once; only the token hash is stored.

        A deactivated creator is a conflict. FOR SHARE on the creator's row orders this with
        `set_user_status`: a deactivation that commits first is seen here, and one that comes
        later waits for this key to commit, so `revoke_keys` then covers it. Locks are taken in
        the order user row, enterprise row; `create_invite` and `accept_invite` take the
        enterprise row first, but only in share mode, and nothing takes an exclusive lock in the
        other order.
        """
        if not name.strip() or len(name) > MAX_NAME_LENGTH:
            raise ValueError("key name must be 1 to 200 characters")
        token = mint_token(API_KEY_PREFIX)
        key_id = uuid4()
        prefix = visible_prefix(token)
        with self.store.connect() as conn:
            creator = conn.execute(
                "SELECT status FROM users WHERE user_id=%s FOR SHARE", (actor,)
            ).fetchone()
            if creator is None:
                raise NotFoundError("Creating user not found")
            if creator["status"] != "active":
                raise ConflictIdentityError("User is deactivated")
            enterprise = conn.execute(
                "SELECT status FROM enterprises WHERE enterprise_id=%s FOR SHARE",
                (enterprise_id,),
            ).fetchone()
            if enterprise is None:
                raise NotFoundError("Enterprise not found")
            if enterprise["status"] != "active":
                raise ConflictIdentityError("Enterprise is suspended")
            conn.execute(
                "INSERT INTO api_keys(key_id, enterprise_id, name, visible_prefix, key_hash, "
                "created_by) VALUES (%s,%s,%s,%s,%s,%s)",
                (key_id, enterprise_id, name, prefix, hash_token(token), actor),
            )
            self.record(
                conn,
                "key.created",
                actor=actor,
                enterprise_id=enterprise_id,
                target=str(key_id),
                detail={"name": name, "visible_prefix": prefix},
            )
        return {"key_id": key_id, "token": token, "visible_prefix": prefix}

    @staticmethod
    def _keys_of(conn: Connection, enterprise_id: UUID) -> list[dict[str, Any]]:
        return conn.execute(
            f"SELECT {KEY_COLUMNS} FROM api_keys WHERE enterprise_id=%s "
            "ORDER BY created_at, key_id",
            (enterprise_id,),
        ).fetchall()

    def list_keys(self, enterprise_id: UUID) -> list[dict[str, Any]]:
        with self.store.connect() as conn:
            return self._keys_of(conn, enterprise_id)

    def list_keys_for_admin(self, enterprise_id: UUID) -> list[dict[str, Any]]:
        """Every key of one enterprise, revoked ones included; NotFoundError if it is unknown."""
        with self.store.connect() as conn:
            if (
                conn.execute(
                    "SELECT 1 FROM enterprises WHERE enterprise_id=%s", (enterprise_id,)
                ).fetchone()
                is None
            ):
                raise NotFoundError("Enterprise not found")
            return self._keys_of(conn, enterprise_id)

    def revoke_key(self, actor: UUID, key_id: UUID, enterprise_id: UUID | None) -> dict[str, Any]:
        """Revoke a key. With `enterprise_id` the key must belong to it, else NotFoundError.

        Revoking an already revoked key returns it unchanged and writes no audit event.
        """
        with self.store.connect() as conn:
            # The enterprise predicate is in the WHERE clause, so a member never takes (or waits
            # on) the row lock of another enterprise's key; a foreign key is simply not found.
            row = conn.execute(
                f"SELECT {KEY_COLUMNS} FROM api_keys WHERE key_id=%s "
                "AND (%s::uuid IS NULL OR enterprise_id = %s::uuid) FOR UPDATE",
                (key_id, enterprise_id, enterprise_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Key not found")
            if row["revoked_at"] is not None:
                return row
            row = conn.execute(
                f"UPDATE api_keys SET revoked_at=now() WHERE key_id=%s RETURNING {KEY_COLUMNS}",
                (key_id,),
            ).fetchone()
            assert row is not None
            self.record(
                conn,
                "key.revoked",
                actor=actor,
                enterprise_id=row["enterprise_id"],
                target=str(key_id),
                detail={"name": row["name"]},
            )
        return row

    def resolve_key(self, token: str) -> dict[str, Any] | None:
        """Return the live key with its enterprise status, or None if unknown or revoked.

        A key of a suspended enterprise is returned so the caller can answer 403.
        `last_used_at` is refreshed at most once per KEY_USED_UPDATE_SECONDS.
        """
        try:
            token_hash = hash_token(token)
        except ValueError:
            return None
        with self.store.connect() as conn:
            row = conn.execute(
                "SELECT k.key_id, k.enterprise_id, k.name, e.status AS enterprise_status "
                "FROM api_keys k JOIN enterprises e ON e.enterprise_id = k.enterprise_id "
                "WHERE k.key_hash=%s AND k.revoked_at IS NULL",
                (token_hash,),
            ).fetchone()
            if row is not None:
                conn.execute(
                    "UPDATE api_keys SET last_used_at=now() WHERE key_id=%s "
                    "AND revoked_at IS NULL AND (last_used_at IS NULL OR last_used_at < now() - %s)",
                    (row["key_id"], timedelta(seconds=KEY_USED_UPDATE_SECONDS)),
                )
            return row

    def describe_key(self, key_id: UUID) -> dict[str, Any] | None:
        """A live key's name and visible prefix with its enterprise, or None if revoked or gone.

        Never selects `key_hash`. Unlike `resolve_key` it does not refresh `last_used_at`.
        """
        with self.store.connect() as conn:
            return conn.execute(
                "SELECT k.key_id, k.name, k.visible_prefix, k.enterprise_id, "
                "e.name AS enterprise_name, e.status AS enterprise_status "
                "FROM api_keys k JOIN enterprises e ON e.enterprise_id = k.enterprise_id "
                "WHERE k.key_id=%s AND k.revoked_at IS NULL",
                (key_id,),
            ).fetchone()
