"""Password hashing and token helper behavior."""

from __future__ import annotations

import re
import secrets

import pytest
from agentwatch_worker.credentials import (
    DUMMY_PASSWORD_HASH,
    VISIBLE_PREFIX_LENGTH,
    hash_password,
    hash_token,
    mint_token,
    validate_password,
    verify_password,
    visible_prefix,
)
from agentwatch_worker.identity_limits import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError


def _password(length: int = MIN_PASSWORD_LENGTH) -> str:
    return secrets.token_urlsafe(length)[:length]


def test_short_password_rejected() -> None:
    with pytest.raises(ValueError):
        validate_password(_password(MIN_PASSWORD_LENGTH - 1))
    validate_password(_password(MIN_PASSWORD_LENGTH))


def test_overlong_password_rejected() -> None:
    validate_password(_password(MAX_PASSWORD_LENGTH))
    with pytest.raises(ValueError):
        validate_password(_password(MAX_PASSWORD_LENGTH + 1))


def test_hash_round_trip_and_unique_salt() -> None:
    password = _password()
    first = hash_password(password)
    second = hash_password(password)
    assert first != second
    assert first.startswith("$argon2id$")
    assert verify_password(password, first)
    assert verify_password(password, second)
    assert not verify_password(_password(), first)


def test_verify_rejects_malformed_hash() -> None:
    assert verify_password(_password(), "garbage") is False
    assert verify_password(_password(), "") is False


def test_dummy_hash_is_valid_argon2id_and_rejects_any_password() -> None:
    assert DUMMY_PASSWORD_HASH.startswith("$argon2id$")
    assert verify_password(_password(), DUMMY_PASSWORD_HASH) is False
    # A mismatch (not an invalid-hash error) proves the hash parses as argon2id.
    with pytest.raises(VerifyMismatchError):
        PasswordHasher().verify(DUMMY_PASSWORD_HASH, _password())


def test_tokens_are_prefixed_unique_and_hash_is_stable() -> None:
    first = mint_token("aw_live_")
    second = mint_token("aw_live_")
    assert first.startswith("aw_live_")
    assert first != second
    digest = hash_token(first)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert hash_token(first) == digest
    assert hash_token(second) != digest
    assert len(visible_prefix(first)) == VISIBLE_PREFIX_LENGTH
    assert visible_prefix(first) == first[:VISIBLE_PREFIX_LENGTH]


LONE_SURROGATE_PASSWORD = "\ud800abc" * 3


def test_validate_password_rejects_unencodable_password_without_echoing_it() -> None:
    assert len(LONE_SURROGATE_PASSWORD) >= MIN_PASSWORD_LENGTH
    with pytest.raises(ValueError) as raised:
        validate_password(LONE_SURROGATE_PASSWORD)
    assert "abc" not in str(raised.value)


def test_verify_password_returns_false_for_unencodable_password() -> None:
    assert verify_password(LONE_SURROGATE_PASSWORD, hash_password(_password())) is False


def test_hash_token_rejects_unencodable_token() -> None:
    with pytest.raises(ValueError):
        hash_token("aw_live_\ud800")
