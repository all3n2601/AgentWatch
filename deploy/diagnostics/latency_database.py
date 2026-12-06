"""Refuse any database but a dedicated, empty, local one for the real-pair latency session.

real-pair-attribution-latency.sh calls this twice: `url` before anything else (system Python,
no dependencies), and `empty` after `uv sync`, with the worker environment's Python, which has
psycopg. Each prints nothing on success except `url`, which prints the database name, and
exits 2 with the reason otherwise.

The URL is parsed as libpq reads it: the name is the decoded path, and a query parameter that
could choose another database or server (dbname, service, host, hostaddr) is refused rather
than interpreted, and so is a "#", which urlsplit and libpq read differently. The host must be loopback, so the measurement never writes runs into a
shared server. The database must hold no run yet, imported (`runs`) or live (`live_runs`), so
the session's runs are the only ones in it and no one's history is mixed in.

Usage: python latency_database.py url|empty DATABASE_URL
"""

import ipaddress
import sys
from urllib.parse import parse_qsl, unquote, urlsplit

SHARED_DATABASES = ("agentwatch", "agentwatch_test")
OVERRIDING_PARAMETERS = ("dbname", "service", "host", "hostaddr")
# The worker's run tables (migrations 0001 and 0002); any row means the database is in use.
RUN_TABLES = ("runs", "live_runs")
CONNECT_TIMEOUT_SECONDS = 5
EXIT_REFUSED = 2


class Refused(ValueError):
    """The database is not a dedicated, empty, local one; the message says why."""


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def database_name(url_text: str) -> str:
    """The database the URL names, after refusing any URL the session must not use."""
    try:
        url = urlsplit(url_text)
    except ValueError:
        # Such as an unclosed IPv6 bracket. The URL itself is not repeated: it may hold a password.
        raise Refused("The database URL is malformed") from None
    if url.scheme not in ("postgres", "postgresql"):
        raise Refused(
            "Set AGENTWATCH_LATENCY_DATABASE_URL to a dedicated PostgreSQL database URL "
            "(see the runbook)"
        )
    # urlsplit ends the query at "#", while libpq reads parameters after it too, so a host or
    # hostaddr hidden behind one would pass the checks below and still reach the connection.
    if "#" in url_text:
        raise Refused("The database URL must not contain '#'; write it as %23 inside a password")
    chosen = sorted(
        {key for key, _ in parse_qsl(url.query, keep_blank_values=True)}
        & set(OVERRIDING_PARAMETERS)
    )
    if chosen:
        raise Refused(
            f"Name the host and database in the URL only, without a {chosen[0]} parameter"
        )
    # libpq splits the user from the host at the first "@" and reads "," as a host list, while
    # urlsplit splits at the last "@": allow one "@" and no "," so both read the same host.
    if url.netloc.count("@") > 1 or "," in url.netloc or not url.hostname:
        raise Refused("The database URL must name one loopback host, such as 127.0.0.1")
    if not is_loopback(url.hostname):
        raise Refused(
            f"The measurement database must be on this machine (a loopback host), "
            f"not {url.hostname!r}"
        )
    name = unquote(url.path.removeprefix("/"))
    if not name or "/" in name:
        raise Refused("The database URL must name one database in its path")
    if name.lower() in SHARED_DATABASES:
        raise Refused(f"Use a dedicated database for the measurement, not {name!r}")
    return name


def require_no_runs(connection) -> None:
    """Refuse a database whose run tables hold any row; tables not created yet are empty."""
    from psycopg import sql

    for table in RUN_TABLES:
        exists = connection.execute("SELECT to_regclass(%s)", (table,)).fetchone()[0]
        if exists is None:
            continue
        query = sql.SQL("SELECT EXISTS (SELECT 1 FROM {})").format(sql.Identifier(table))
        if connection.execute(query).fetchone()[0]:
            raise Refused(
                f"The measurement database already holds runs (table {table}); create a new, "
                "empty database for the session"
            )


def require_local_connection(info, name: str) -> None:
    """Refuse a connection that libpq did not make to the named database on this machine.

    The URL check cannot see libpq's environment (PGHOSTADDR, PGSERVICE and the like; the
    wrapper unsets them), so the connection actually made is checked too: a Unix-domain socket,
    or a loopback address."""
    from psycopg import NotSupportedError

    host = info.host or ""
    if not host.startswith("/"):
        try:
            address = info.hostaddr or host
        except NotSupportedError:  # libpq before 12 cannot report the address; judge the host
            address = host
        if not is_loopback(address):
            raise Refused(
                f"The measurement database connection went to {address!r}, not a loopback "
                "address; unset PGHOST, PGHOSTADDR and PGSERVICE"
            )
    if info.dbname != name:
        raise Refused(
            f"The connection opened database {info.dbname!r}, not the URL's {name!r}; unset "
            "PGDATABASE and PGSERVICE"
        )


def check_empty(url_text: str) -> None:
    import psycopg

    name = database_name(url_text)
    try:
        with psycopg.connect(url_text, connect_timeout=CONNECT_TIMEOUT_SECONDS) as connection:
            require_local_connection(connection.info, name)
            require_no_runs(connection)
    except psycopg.Error as error:
        raise Refused(
            f"Could not check the measurement database ({type(error).__name__}); is it created "
            "and is PostgreSQL running?"
        ) from error


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("url", "empty"):
        print("Usage: python latency_database.py url|empty DATABASE_URL", file=sys.stderr)
        return EXIT_REFUSED
    command, url_text = argv
    try:
        if command == "url":
            print(database_name(url_text))
        else:
            check_empty(url_text)
    except Refused as refusal:
        print(refusal, file=sys.stderr)
        return EXIT_REFUSED
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
