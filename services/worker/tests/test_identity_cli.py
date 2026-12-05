import logging
import os
import secrets
from collections.abc import Callable, Iterator
from uuid import uuid4

import psycopg
import pytest
from agentwatch_worker.identity_cli import main
from agentwatch_worker.identity_store import AuthFailedError, IdentityStore
from agentwatch_worker.store import RunStore, database_url
from psycopg import sql
from psycopg.conninfo import make_conninfo

EMAIL = "root@example.com"


@pytest.fixture
def dsn() -> Iterator[str]:
    """A conninfo for an empty, isolated schema: the CLI itself must migrate it."""
    base = os.environ.get("AGENTWATCH_TEST_DATABASE_URL")
    if not base:
        pytest.skip("Set AGENTWATCH_TEST_DATABASE_URL for isolated PostgreSQL CLI tests")
    schema = "aw_test_" + uuid4().hex
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        yield make_conninfo(base, options=f"-csearch_path={schema}")
    finally:
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def no_prompt(label: str) -> str:
    raise AssertionError(f"unexpected prompt: {label}")


def scripted_prompt(*answers: str) -> Callable[[str], str]:
    remaining = list(answers)
    return lambda label: remaining.pop(0)


def counts(dsn: str) -> tuple[int, int]:
    with psycopg.connect(dsn) as conn:
        users = conn.execute("SELECT count(*) FROM users").fetchone()
        audits = conn.execute("SELECT count(*) FROM audit_events").fetchone()
    assert users is not None and audits is not None
    return users[0], audits[0]


def run_create(dsn: str, password: str | None, prompt=no_prompt, email: str = EMAIL) -> int:
    environ = {"DATABASE_URL": dsn}
    if password is not None:
        environ["AGENTWATCH_ADMIN_PASSWORD"] = password
    return main(["create-admin", "--email", email], environ, prompt)


def test_create_admin_migrates_an_empty_schema_and_the_admin_can_log_in(dsn, capsys):
    password = secrets.token_urlsafe(18)
    assert run_create(dsn, password) == 0
    assert capsys.readouterr().out.strip() == f"Created platform admin {EMAIL}"
    session = IdentityStore(RunStore(dsn)).login(EMAIL, password)
    assert session["user"]["role"] == "platform_admin"
    # Only the audit event create_platform_admin writes (login adds its own afterwards).
    with psycopg.connect(dsn) as conn:
        row = conn.execute(
            "SELECT count(*) FROM audit_events WHERE action = 'user.created'"
        ).fetchone()
    assert row is not None and row[0] == 1


def test_second_run_with_the_same_email_exits_one_and_stores_nothing(dsn, capsys):
    password = secrets.token_urlsafe(18)
    assert run_create(dsn, password) == 0
    before = counts(dsn)
    capsys.readouterr()
    assert run_create(dsn, secrets.token_urlsafe(18), email=EMAIL.upper()) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.strip() == "A user with that email already exists"
    assert counts(dsn) == before
    # The original credentials are untouched.
    IdentityStore(RunStore(dsn)).login(EMAIL, password)


def test_short_password_exits_one_and_stores_nothing(dsn, capsys):
    password = secrets.token_urlsafe(12)[:11]
    assert len(password) == 11
    assert run_create(dsn, password) == 1
    assert capsys.readouterr().err.strip() != ""
    assert counts(dsn) == (0, 0)


def test_invalid_email_exits_one_and_stores_nothing(dsn, capsys):
    assert run_create(dsn, secrets.token_urlsafe(18), email="not-an-email") == 1
    assert capsys.readouterr().err.strip() != ""
    assert counts(dsn) == (0, 0)


def test_interactive_prompts_create_the_admin_when_they_match(dsn, capsys):
    password = secrets.token_urlsafe(18)
    labels: list[str] = []

    def prompt(label: str) -> str:
        labels.append(label)
        return password

    assert run_create(dsn, None, prompt=prompt) == 0
    assert labels == ["Password: ", "Confirm password: "]
    IdentityStore(RunStore(dsn)).login(EMAIL, password)


def test_empty_environment_password_falls_back_to_the_prompt(dsn):
    password = secrets.token_urlsafe(18)
    assert run_create(dsn, "", prompt=scripted_prompt(password, password)) == 0
    IdentityStore(RunStore(dsn)).login(EMAIL, password)


def test_environment_password_never_prompts(dsn):
    assert run_create(dsn, secrets.token_urlsafe(18), prompt=no_prompt) == 0


def test_mismatched_prompts_exit_one_and_store_nothing(dsn, capsys):
    # An unreachable database proves the mismatch is refused before any connection attempt.
    unreachable = "postgresql://u:p@127.0.0.1:1/x"
    first, second = secrets.token_urlsafe(18), secrets.token_urlsafe(18)
    assert run_create(unreachable, None, prompt=scripted_prompt(first, second)) == 1
    captured = capsys.readouterr()
    assert captured.err.strip() == "Passwords do not match"
    assert first not in captured.out + captured.err
    assert second not in captured.out + captured.err
    RunStore(dsn).migrate()
    assert counts(dsn) == (0, 0)
    with pytest.raises(AuthFailedError):
        IdentityStore(RunStore(dsn)).login(EMAIL, first)


def test_password_never_reaches_output_or_logs(dsn, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    secrets_used = [secrets.token_urlsafe(18) for _ in range(3)]
    short = secrets.token_urlsafe(12)[:11]
    run_create(dsn, secrets_used[0])
    run_create(dsn, secrets_used[1])  # duplicate email
    run_create(dsn, short, email="other@example.com")
    run_create(dsn, None, prompt=scripted_prompt(secrets_used[2], short), email="x@example.com")
    captured = capsys.readouterr()
    haystack = captured.out + captured.err + caplog.text
    for secret in [*secrets_used, short]:
        assert secret not in haystack


def test_unreachable_database_exits_one_quickly(capsys):
    dsn = "postgresql://agentwatch:unused@127.0.0.1:1/agentwatch"
    assert run_create(dsn, secrets.token_urlsafe(18)) == 1
    assert capsys.readouterr().err.strip() == "Database unavailable"


def test_missing_email_is_an_argparse_usage_error():
    # argparse reports usage errors by exiting with status 2; that is accepted behaviour.
    with pytest.raises(SystemExit) as exit_info:
        main(["create-admin"], {}, no_prompt)
    assert exit_info.value.code == 2


def test_database_url_defaults_and_honours_the_environment():
    assert database_url({"DATABASE_URL": "postgresql://example/db"}) == "postgresql://example/db"
    default = database_url({})
    # Only an unset variable selects the default; an empty one stays empty.
    assert database_url({"DATABASE_URL": ""}) == ""
    assert default.startswith("postgresql://") and default.endswith("/agentwatch")


@pytest.mark.parametrize("malformed", ["postgresql://user:SECRETPW@[::1/x", "garbage"])
def test_malformed_database_url_exits_one_without_leaking_the_connection_string(
    malformed, capsys, caplog
):
    caplog.set_level(logging.DEBUG)
    assert run_create(malformed, secrets.token_urlsafe(18)) == 1
    captured = capsys.readouterr()
    assert captured.err.strip() == "Invalid DATABASE_URL"
    haystack = captured.out + captured.err + caplog.text
    for leaked in (malformed, "SECRETPW", "user:"):
        assert leaked not in haystack


@pytest.mark.parametrize("interruption", [EOFError, KeyboardInterrupt])
def test_cancelled_password_input_exits_one_without_connecting(interruption, capsys):
    def cancelled(label: str) -> str:
        raise interruption

    # A connection attempt would report "Database unavailable" instead.
    assert run_create("postgresql://u:p@127.0.0.1:1/x", None, prompt=cancelled) == 1
    assert capsys.readouterr().err.strip() == "Password input cancelled"
