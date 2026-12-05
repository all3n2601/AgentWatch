"""Operator command that creates the first platform administrator.

No default account exists anywhere; this is the only way to bootstrap one. The password is
read from AGENTWATCH_ADMIN_PASSWORD or an interactive prompt, never from argv (which other
local users can read), and is never printed or logged.
"""

import argparse
import getpass
import os
import sys
from collections.abc import Callable, Mapping

import psycopg

from agentwatch_worker.identity_store import ConflictIdentityError, IdentityStore
from agentwatch_worker.store import RunStore, database_url

PASSWORD_ENVIRONMENT_VARIABLE = "AGENTWATCH_ADMIN_PASSWORD"


def read_password(environ: Mapping[str, str], prompt: Callable[[str], str]) -> str | None:
    """The password from the environment, else a confirmed prompt; None when the prompts differ."""
    from_environment = environ.get(PASSWORD_ENVIRONMENT_VARIABLE)
    if from_environment:
        return from_environment
    password = prompt("Password: ")
    return password if prompt("Confirm password: ") == password else None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="identity_cli", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create_admin = commands.add_parser("create-admin", help="Create a platform administrator")
    create_admin.add_argument("--email", required=True, help="Sign-in email for the new admin")
    return parser


def fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


def main(argv: list[str], environ: Mapping[str, str], prompt: Callable[[str], str]) -> int:
    # Usage errors exit through argparse with status 2.
    args = build_parser().parse_args(argv)
    try:
        password = read_password(environ, prompt)
    except (EOFError, KeyboardInterrupt):
        return fail("Password input cancelled")
    if password is None:
        return fail("Passwords do not match")
    store = RunStore(database_url(environ))
    try:
        store.migrate()
        IdentityStore(store).create_platform_admin(args.email, password)
    except ValueError as error:
        return fail(str(error))
    except ConflictIdentityError:
        return fail("A user with that email already exists")
    except psycopg.OperationalError:
        return fail("Database unavailable")
    except psycopg.Error:
        # Fixed text only: psycopg messages for a malformed DSN embed the connection string,
        # including its password.
        return fail("Invalid DATABASE_URL")
    print(f"Created platform admin {args.email}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ, getpass.getpass))
