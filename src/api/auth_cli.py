"""Provision an account from a hidden password prompt; never accept passwords as command-line arguments."""
from __future__ import annotations

import argparse
import getpass

from src.api.auth import provision
from src.api.db import init_db, make_engine, make_session_factory


def main(argv: list[str] | None = None) -> int:
    """Create/reset a user on the configured database using a password read without terminal echo."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("user_id")
    parser.add_argument("--name", required=True)
    parser.add_argument("--role", choices=("editor", "reviewer", "admin"), required=True)
    args = parser.parse_args(argv)
    password = getpass.getpass("Password (at least 12 characters): ")
    if password != getpass.getpass("Confirm password: "):
        parser.error("Passwords did not match")
    engine = make_engine()
    try:
        init_db(engine)
        with make_session_factory(engine)() as session:
            provision(session, args.user_id, args.name, args.role, password)
    finally:
        engine.dispose()
    print(f"Account {args.user_id} provisioned; existing sessions revoked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
