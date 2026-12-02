"""Password hashing and token helper behavior."""

from __future__ import annotations

import re
import secrets

import pytest
from agentwatch_worker.credentials import (
    DUMMY_PASSWORD_HASH,
    hash_password,
    hash_token,
    mint_token,
    validate_password,
    verify_password,
    visible_prefix,
)
from agentwatch_worker.identity_limits import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH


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


def test_tokens_are_prefixed_unique_and_hash_is_stable() -> None:
    first = mint_token("aw_live_")
    second = mint_token("aw_live_")
    assert first.startswith("aw_live_")
    assert first != second
    digest = hash_token(first)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert hash_token(first) == digest
    assert hash_token(second) != digest
    assert len(visible_prefix(first)) == 12
    assert visible_prefix(first) == first[:12]
