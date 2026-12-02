"""Password hashing and opaque token helpers for worker identity.

Tokens are stored only as SHA-256 digests. Tokens carry 256 bits of entropy,
so a fast unsalted digest is sufficient; passwords use argon2id.
"""

from __future__ import annotations

import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from agentwatch_worker.identity_limits import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH

VISIBLE_PREFIX_LENGTH = 12
TOKEN_ENTROPY_BYTES = 32

_hasher = PasswordHasher()

# Verified against when an account does not exist so failed logins cost the same.
# Hashing a throwaway random value keeps a usable password out of the source.
DUMMY_PASSWORD_HASH: str = _hasher.hash(secrets.token_urlsafe(32))


def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"password must be at most {MAX_PASSWORD_LENGTH} characters")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, stored_hash: str) -> bool:
    """Return False for a mismatch or an unusable stored hash; never raises."""
    try:
        return _hasher.verify(stored_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def mint_token(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(TOKEN_ENTROPY_BYTES)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def visible_prefix(token: str) -> str:
    return token[:VISIBLE_PREFIX_LENGTH]
