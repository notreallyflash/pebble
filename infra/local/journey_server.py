"""Serve the backend for the Android journey test. CI only.

The Android workflow runs the app's own client and form logic against a real backend
(``android/app/src/test/.../journey/JourneyTest.kt``). This script provides that backend on
the job's disposable stack: it adds one verified account with a known password, as
registration would leave it, then serves the application with uvicorn on 127.0.0.1 until the
job ends.

It refuses to run outside CI. A known account must never be added to a database that is
kept, and a developer's local database is not this script's to change.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import dbctl
import uvicorn
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

BACKEND = Path(__file__).resolve().parents[2] / "backend"
EMAIL = "journey@example.com"
HOST = "127.0.0.1"
PORT = 8000


def create_account() -> None:
    """One verified account with a profile. Safe to repeat: an existing one is kept."""
    sys.path.insert(0, str(BACKEND))
    from tests.auth_support import insert_account

    engine = create_engine(
        dbctl.runtime_url(), poolclass=NullPool, connect_args={"prepare_threshold": None}
    )
    try:
        with engine.begin() as connection:
            known = connection.execute(
                text("SELECT 1 FROM app_auth.accounts WHERE email = :email"), {"email": EMAIL}
            ).first()
            if known is None:
                account_id = insert_account(connection, email=EMAIL)
                connection.execute(text("SELECT app.register_profile(:id)"), {"id": account_id})
    finally:
        engine.dispose()


def main() -> None:
    if os.environ.get("CI") != "true":
        raise SystemExit(
            "journey_server.py runs in CI only: it adds an account with a known password."
        )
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
