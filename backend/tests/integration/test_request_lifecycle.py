"""Request transactions, identity isolation and timeout mapping against the real stack.

Nothing here creates tables or writes persistent data:

* commit versus rollback is observed with NOTIFY, which PostgreSQL delivers to a listener only
  when the sending transaction commits; the listener is pebble_owner on its own direct
  connection (never given to the application);
* lock contention uses a transaction-scoped advisory lock held by pebble_owner;
* timeouts are set with ``SET LOCAL`` inside the request transaction only.

The probe routes are added to a test application only; they are not part of the API.
"""

from __future__ import annotations

import configparser
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import URL, Engine, create_engine, make_url, text
from sqlalchemy.pool import NullPool

from app.config import Settings
from app.db.session import DbSession
from app.errors import PROBLEM_MEDIA_TYPE, Problem
from app.main import create_app
from tests.auth_support import delete_accounts, insert_account, issue_session
from tests.settings_support import make_settings

USER = UUID("0b7c5a3e-2d41-4f7e-8f2a-6c9d1e3b5a77")


def probe_app(settings: Settings) -> FastAPI:
    app = create_app(settings)

    @app.get("/_probe/identity")
    def identity(session: DbSession) -> dict[str, Any]:
        row = session.execute(
            text(
                "SELECT CAST(app.current_user_id() AS text) AS user_id,"
                " pg_catalog.current_setting('pebble.user_id', true) AS raw,"
                " pg_catalog.pg_backend_pid() AS pid,"
                " pg_catalog.host(pg_catalog.inet_client_addr()) AS client_addr,"
                " current_user AS current_user, session_user AS session_user"
            )
        ).one()
        return dict(row._mapping)

    @app.post("/_probe/notify/{channel}")
    def notify(channel: str, session: DbSession, outcome: str = "commit") -> dict[str, str]:
        session.execute(
            text("SELECT pg_catalog.pg_notify(:channel, :payload)"),
            {"channel": channel, "payload": outcome},
        )
        if outcome == "problem":
            raise Problem(409, "conflict", "Conflict")
        if outcome == "crash":
            raise RuntimeError("endpoint failed after NOTIFY")
        if outcome == "commit-fails":
            # The server ends this idle transaction (and its connection) before COMMIT.
            session.execute(text("SET LOCAL idle_in_transaction_session_timeout = '100ms'"))
            time.sleep(1.0)
        return {"outcome": outcome}

    @app.get("/_probe/statement-timeout")
    def statement_timeout(session: DbSession) -> None:
        session.execute(text("SET LOCAL statement_timeout = '100ms'"))
        session.execute(text("SELECT pg_catalog.pg_sleep(2)"))

    @app.get("/_probe/lock-timeout/{key}")
    def lock_timeout(key: int, session: DbSession) -> None:
        session.execute(text("SET LOCAL lock_timeout = '200ms'"))
        session.execute(text("SELECT pg_catalog.pg_advisory_xact_lock(:key)"), {"key": key})

    return app


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(probe_app(settings), raise_server_exceptions=False) as test_client:
        yield test_client


def _libpq(url: URL) -> str:
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


class Listener:
    """pebble_owner LISTENing on a unique channel over its own direct connection."""

    def __init__(self, owner_url: URL) -> None:
        self.channel = f"pebble_t2_{uuid.uuid4().hex}"
        self.conn = psycopg.connect(_libpq(owner_url), autocommit=True, connect_timeout=10)
        self.conn.execute(sql.SQL("LISTEN {}").format(sql.Identifier(self.channel)))

    def received(self, wait: float = 1.0) -> list[str]:
        return [n.payload for n in self.conn.notifies(timeout=wait, stop_after=1)]

    def close(self) -> None:
        self.conn.close()


@pytest.fixture
def listener(owner_url: URL) -> Iterator[Listener]:
    listening = Listener(owner_url)
    yield listening
    listening.close()


# ---------------------------------------------------------------- commit and rollback


def test_successful_request_commits(client: TestClient, listener: Listener) -> None:
    response = client.post(f"/_probe/notify/{listener.channel}")
    assert response.status_code == 200
    assert listener.received() == ["commit"]


@pytest.mark.parametrize(("outcome", "status"), [("problem", 409), ("crash", 500)])
def test_failed_request_rolls_back(
    client: TestClient, listener: Listener, outcome: str, status: int
) -> None:
    response = client.post(f"/_probe/notify/{listener.channel}", params={"outcome": outcome})
    assert response.status_code == status
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    assert listener.received() == []


def test_a_commit_that_fails_in_postgresql_never_returns_success(
    client: TestClient, listener: Listener
) -> None:
    response = client.post(f"/_probe/notify/{listener.channel}", params={"outcome": "commit-fails"})
    assert response.status_code >= 500
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    assert "commit-fails" not in response.text
    assert listener.received() == []
    # The pool recovers: the next request gets a healthy connection (pre-ping).
    assert client.get("/_probe/identity").status_code == 200


# ------------------------------------------------------------------------ identity


def test_runtime_requests_use_pebble_backend_through_pgbouncer(
    client: TestClient, pgbouncer_address: str
) -> None:
    body = client.get("/_probe/identity").json()
    assert (body["current_user"], body["session_user"]) == ("pebble_backend", "pebble_backend")
    assert body["client_addr"] == pgbouncer_address
    assert body["user_id"] is None


PGBOUNCER_INI = Path(__file__).resolve().parents[3] / "infra" / "local" / "pgbouncer.ini"


@pytest.fixture
def two_signed_in_accounts(app_database_url: str) -> Iterator[list[tuple[UUID, str]]]:
    """Two verified accounts, each with a live Android session (bearer token)."""
    engine = create_engine(
        app_database_url, poolclass=NullPool, connect_args={"prepare_threshold": None}
    )
    accounts: list[tuple[UUID, str]] = []
    try:
        with engine.begin() as connection:
            for _ in range(2):
                account_id = insert_account(connection)
                accounts.append((account_id, issue_session(connection, account_id, "android")))
        yield accounts
    finally:
        delete_accounts(engine, [account_id for account_id, _ in accounts])
        engine.dispose()


def test_identity_is_transaction_local_on_a_proven_reused_server_session(
    app_database_url: str, two_signed_in_accounts: list[tuple[UUID, str]]
) -> None:
    """Deterministic: one of PgBouncer's two server connections is pinned by an open, read-only
    runtime transaction, so every application request MUST run on the other one. The test
    first proves that every request ran on that single reused backend, then that a backend
    which just served one identity shows no identity (or another identity) afterwards.

    Identities come from real sessions (T3 B2): each request presents a bearer token, the
    request transaction looks it up and binds the account, exactly as in production.
    """
    (user, user_token), (other_user, other_token) = two_signed_in_accounts
    tokens = {user: user_token, other_user: other_token}
    pooler = configparser.ConfigParser()
    pooler.read_string(PGBOUNCER_INI.read_text(encoding="utf-8"))
    # The construction relies on exactly two server connections for the database.
    assert pooler["pgbouncer"]["max_db_connections"] == "2"
    assert pooler["pgbouncer"]["pool_mode"] == "transaction"
    # Same login and route as the application (pebble_backend through PgBouncer).
    pinned = psycopg.connect(
        _libpq(make_url(app_database_url)), connect_timeout=10, prepare_threshold=None
    )
    try:
        pinned_pid = pinned.execute("SELECT pg_catalog.pg_backend_pid()").fetchone()
        assert pinned_pid is not None  # the transaction stays open: this server is taken

        settings = make_settings(app_database_url, db_pool_size=1)
        app = probe_app(settings)
        sequence = [user, None, None, other_user, None, user, None]
        seen: list[dict[str, Any]] = []
        with TestClient(app) as client:
            for identity in sequence:
                headers = (
                    {} if identity is None else {"Authorization": f"Bearer {tokens[identity]}"}
                )
                seen.append(client.get("/_probe/identity", headers=headers).json())
    finally:
        pinned.rollback()
        pinned.close()

    # 1. Reuse is proven: one backend served every request, and it is not the pinned one.
    pids = {body["pid"] for body in seen}
    assert len(pids) == 1, f"expected one reused server session, saw {sorted(pids)}"
    assert pids != {pinned_pid[0]}
    # 2. Isolation on that backend: each request sees exactly its own identity, or none.
    for identity, body in zip(sequence, seen, strict=True):
        expected = None if identity is None else str(identity)
        assert body["user_id"] == expected
        if identity is None:
            assert body["raw"] in (None, "")  # '' once the placeholder exists: never a value
        else:
            assert body["raw"] == expected


def test_identity_headers_and_parameters_are_ignored(client: TestClient) -> None:
    """Only a live session is an identity source (T3 B2); user IDs in a request never are."""
    client.cookies.set("user_id", str(USER))
    body = client.get(
        "/_probe/identity",
        headers={"X-User-Id": str(USER), "X-Pebble-User": str(USER)},
        params={"user_id": str(USER)},
    ).json()
    assert body["user_id"] is None


# ------------------------------------------------------------------------ timeouts


def test_statement_timeout_is_a_safe_503_problem(client: TestClient) -> None:
    response = client.get("/_probe/statement-timeout")
    assert response.status_code == 503
    assert response.json()["type"] == "urn:pebble:problem:database-timeout"
    assert "pg_sleep" not in response.text


def test_lock_timeout_is_a_safe_503_problem(client: TestClient, owner_engine: Engine) -> None:
    key = int(uuid.uuid4().int % 2**62)
    with owner_engine.connect() as holder:
        holder.execute(text("SELECT pg_catalog.pg_advisory_xact_lock(:key)"), {"key": key})
        response = client.get(f"/_probe/lock-timeout/{key}")
        holder.rollback()
    assert response.status_code == 503
    assert response.json()["type"] == "urn:pebble:problem:database-timeout"
    assert "advisory" not in response.text


def test_pool_checkout_timeout_is_a_safe_503_problem(app_database_url: str) -> None:
    settings = make_settings(app_database_url, db_pool_size=1, db_pool_timeout_seconds=0.5)
    app = probe_app(settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        engine: Engine = app.state.engine
        with engine.connect():  # hold the only pooled connection
            started = time.monotonic()
            response = client.get("/_probe/identity")
            elapsed = time.monotonic() - started
        assert client.get("/_probe/identity").status_code == 200
    assert response.status_code == 503
    assert response.json()["type"] == "urn:pebble:problem:database-busy"
    assert 0.4 <= elapsed < 5
