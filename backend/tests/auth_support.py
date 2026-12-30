"""Test helpers for authentication tests against the real local stack.

Rows are written as ``pebble_backend`` (the runtime role, through PgBouncer), with the same
statements the application uses. Every account a test creates must be deleted afterwards
(``delete_accounts``); the foreign keys inside ``app_auth`` cascade to its credential,
sessions, tokens and outbox rows.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterable

from sqlalchemy import Connection, Engine, text

from app.auth.crypto import new_session_token, token_digest
from app.auth.passwords import Argon2Parameters, PasswordHasher
from app.auth.sessions import create_session, lock_account
from app.auth.transport import ClientType

# Fast parameters for tests; the production parameters are asserted in the unit suite.
FAST_HASHER = PasswordHasher(Argon2Parameters(time_cost=1, memory_cost_kib=1024, parallelism=1))
PASSWORD = "correct horse battery staple"  # noqa: S105 - a test password


def unique_email(prefix: str = "t3") -> str:
    return f"{prefix}.{uuid.uuid4().hex[:12]}@example.com"


def insert_account(
    connection: Connection,
    *,
    email: str | None = None,
    password: str | None = PASSWORD,
    verified: bool = True,
    status: str = "active",
    hasher: PasswordHasher = FAST_HASHER,
) -> uuid.UUID:
    account_id = uuid.uuid4()
    connection.execute(
        text(
            "INSERT INTO app_auth.accounts (id, email, status, email_verified_at)"
            " VALUES (:id, :email, :status,"
            " CASE WHEN :verified THEN pg_catalog.now() ELSE NULL END)"
        ),
        {
            "id": account_id,
            "email": email or unique_email(),
            "status": status,
            "verified": verified,
        },
    )
    if password is not None:
        connection.execute(
            text(
                "INSERT INTO app_auth.password_credentials (account_id, password_hash)"
                " VALUES (:id, :hash)"
            ),
            {"id": account_id, "hash": hasher.hash(password)},
        )
    return account_id


def issue_session(connection: Connection, account_id: uuid.UUID, client_type: ClientType) -> str:
    """A live session as sign-in would create it (account lock, then insert); its token."""
    token = new_session_token()
    assert lock_account(connection, account_id) is not None
    create_session(connection, account_id, client_type, token_digest(token))
    return token


def purge_profiles(connection: Connection, account_ids: list[uuid.UUID]) -> None:
    """Remove the profiles of deleted accounts (no foreign key ties them, so no cascade)."""
    connection.execute(
        text("SELECT app.purge_unused_profiles(CAST(:ids AS uuid[]))"), {"ids": account_ids}
    )


def delete_accounts(engine: Engine, account_ids: Iterable[uuid.UUID]) -> None:
    ids = list(account_ids)
    if ids:
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM app_auth.accounts WHERE id = ANY(:ids)"), {"ids": ids}
            )
            purge_profiles(connection, ids)


def current_xid(connection: Connection) -> int:
    """The transaction ID of the connection's open transaction (assigning one if needed)."""
    return int(connection.execute(text("SELECT pg_current_xact_id()::text")).scalar_one())


def wait_for_lock_wait_on(owner: Engine, xid: int, timeout: float = 10.0) -> None:
    """Until some backend waits for a lock held by transaction ``xid`` (observed through the
    owner's direct connection, which never takes one of PgBouncer's server connections)."""
    deadline = time.monotonic() + timeout
    with owner.connect() as connection:
        while time.monotonic() < deadline:
            waiting = connection.execute(
                text(
                    "SELECT count(*) FROM pg_catalog.pg_locks"
                    " WHERE locktype = 'transactionid' AND NOT granted"
                    " AND transactionid::text = CAST(:xid AS text)"
                ),
                {"xid": xid},
            ).scalar_one()
            if waiting:
                return
            connection.rollback()
            time.sleep(0.01)
    raise AssertionError(f"nothing started waiting for transaction {xid}")
