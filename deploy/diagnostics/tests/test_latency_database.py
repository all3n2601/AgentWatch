"""latency_database.py: the real-pair latency session's database must be dedicated, local and
hold no run. The URL checks need nothing; the run-table checks use an isolated schema in the
PostgreSQL test database (AGENTWATCH_TEST_DATABASE_URL) and are skipped without it."""

import importlib.util
import os
from uuid import uuid4

import pytest
from test_real_pair_attribution_latency import DATABASE, DATABASE_CHECK

spec = importlib.util.spec_from_file_location("latency_database", DATABASE_CHECK)
latency_database = importlib.util.module_from_spec(spec)
spec.loader.exec_module(latency_database)


@pytest.mark.parametrize(
    "url",
    [
        DATABASE,
        "postgresql://agentwatch:agentwatch_dev@localhost/agentwatch_latency",
        "postgres://agentwatch@[::1]:5432/agentwatch_latency",
        "postgresql://agentwatch@127.0.0.2/agentwatch_latency?sslmode=disable",
    ],
)
def test_a_dedicated_local_database_is_named(url: str) -> None:
    assert latency_database.database_name(url) == "agentwatch_latency"


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("postgresql://u@db.example.com/agentwatch_latency", "not 'db.example.com'"),
        ("postgresql://u@192.168.1.20/agentwatch_latency", "not '192.168.1.20'"),
        ("postgresql://u@[2001:db8::1]/agentwatch_latency", "not '2001:db8::1'"),
        ("postgresql:///agentwatch_latency", "one loopback host"),
        ("postgresql://u@127.0.0.1,127.0.0.2/agentwatch_latency", "one loopback host"),
        ("postgresql://u@127.0.0.1/agentwatch_latency?host=/tmp", "without a host parameter"),
        ("postgresql://u@127.0.0.1/agentwatch_latency?service=x", "without a service parameter"),
        ("postgresql://u@127.0.0.1/agentwatch_test", "not 'agentwatch_test'"),
    ],
)
def test_a_shared_or_remote_database_is_refused(url: str, message: str) -> None:
    with pytest.raises(latency_database.Refused, match=message):
        latency_database.database_name(url)


def test_main_prints_the_name_or_exits_2_with_the_reason(capsys) -> None:
    assert latency_database.main(["url", DATABASE]) == 0
    assert capsys.readouterr().out.strip() == "agentwatch_latency"
    assert latency_database.main(["url", "postgresql://u@db.example.com/x"]) == 2
    assert "loopback host" in capsys.readouterr().err
    assert latency_database.main(["drop", DATABASE]) == 2


@pytest.fixture
def isolated_schema():
    """A connection whose search path is a new, empty schema in the test database."""
    psycopg = pytest.importorskip("psycopg")
    from psycopg import sql

    dsn = os.environ.get("AGENTWATCH_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set AGENTWATCH_TEST_DATABASE_URL for isolated PostgreSQL tests")
    schema = "aw_test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        try:
            yield connection
        finally:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_a_database_without_run_tables_or_with_empty_ones_is_accepted(isolated_schema) -> None:
    latency_database.require_no_runs(isolated_schema)
    isolated_schema.execute("CREATE TABLE runs (run_id text)")
    isolated_schema.execute("CREATE TABLE live_runs (run_id text)")
    latency_database.require_no_runs(isolated_schema)


@pytest.mark.parametrize("table", ["runs", "live_runs"])
def test_a_database_that_already_holds_runs_is_refused(isolated_schema, table: str) -> None:
    isolated_schema.execute("CREATE TABLE runs (run_id text)")
    isolated_schema.execute("CREATE TABLE live_runs (run_id text)")
    from psycopg import sql

    insert = sql.SQL("INSERT INTO {} VALUES ('a-run')").format(sql.Identifier(table))
    isolated_schema.execute(insert)
    with pytest.raises(latency_database.Refused, match=f"already holds runs \\(table {table}\\)"):
        latency_database.require_no_runs(isolated_schema)


def test_a_database_that_cannot_be_reached_is_refused_without_its_details() -> None:
    pytest.importorskip("psycopg")
    # Port 1 on loopback: nothing listens, so the connection is refused at once.
    url = "postgresql://agentwatch:not-a-real-password@127.0.0.1:1/agentwatch_latency"
    with pytest.raises(latency_database.Refused) as refused:
        latency_database.check_empty(url)
    assert "Could not check the measurement database" in str(refused.value)
    assert "not-a-real-password" not in str(refused.value)
