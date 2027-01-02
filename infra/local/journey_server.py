"""Serve the backend for the Android journey test. CI only.

The Android workflow runs the app's own client and form logic against a real backend
(``android/app/src/test/.../journey/JourneyTest.kt``). This script provides that backend on
the job's disposable stack: it adds one verified account with a known password, as
registration would leave it, then serves the application with uvicorn on 127.0.0.1 until the
job ends.

A known account must never be added to a database that is kept, and a developer's local
database is not this script's to change. So the script refuses to start unless all of these
hold:

* it runs in GitHub Actions (``CI`` and ``GITHUB_ACTIONS`` are both ``true``);
* it was started with ``--disposable-database``, so that no one starts it by habit;
* the database holds no account at all, which is only true of one that was just created.

It adds no route and changes no setting of the application: the server is the ordinary
application, bound to the loopback address of a runner that is destroyed with the job. The
account's address is in a reserved domain and its password is the test suite's constant;
neither is a secret and neither opens anything outside that job.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

import dbctl
import uvicorn
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool

BACKEND = Path(__file__).resolve().parents[2] / "backend"
EMAIL = "journey@example.com"
HOST = "127.0.0.1"
PORT = 8000


FLAG = "--disposable-database"


def refusal(environment: Mapping[str, str], arguments: Sequence[str]) -> str | None:
    """Why the script must not start here, or ``None`` on a GitHub Actions runner that was
    told the database is disposable."""
    if environment.get("CI") != "true" or environment.get("GITHUB_ACTIONS") != "true":
        return "journey_server.py runs in GitHub Actions only: it adds a known account."
    if list(arguments) != [FLAG]:
        return f"journey_server.py takes exactly one argument, {FLAG}."
    return None


def _engine(url: str) -> Engine:
    return create_engine(url, poolclass=NullPool, connect_args={"prepare_threshold": None})


def create_account() -> None:
    """One verified account with a profile, in a database that holds no account yet."""
    sys.path.insert(0, str(BACKEND))
    from tests.auth_support import insert_account

    # Counted as the owner, whom no row-level policy hides a row from.
    owner = _engine(dbctl.owner_url())
    try:
        with owner.connect() as connection:
            accounts = connection.execute(
                text("SELECT count(*) FROM app_auth.accounts")
            ).scalar_one()
    finally:
        owner.dispose()
    if accounts:
        raise SystemExit(
            f"This database already holds {accounts} accounts: it is not a new, disposable"
            " one. Nothing was added."
        )
    # Added as the application adds one: the runtime role, through the pooler.
    runtime = _engine(dbctl.runtime_url())
    try:
        with runtime.begin() as connection:
            account_id = insert_account(connection, email=EMAIL)
            connection.execute(text("SELECT app.register_profile(:id)"), {"id": account_id})
    finally:
        runtime.dispose()


def main() -> None:
    refused = refusal(os.environ, sys.argv[1:])
    if refused:
        raise SystemExit(refused)
    create_account()
    os.environ.update(dbctl.app_key_env())
    os.environ[dbctl.APP_RUNTIME_URL_ENV] = dbctl.runtime_url()
    os.chdir(BACKEND)
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host=HOST,
        port=PORT,
        access_log=False,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
