"""PgBouncer SCRAM authentication end to end, and runtime timeouts on pooled sessions."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

import pytest
from sqlalchemy import URL, Engine, text
from sqlalchemy.exc import OperationalError

EXPECTED_TIMEOUTS = {
    "statement_timeout": "15s",
    "lock_timeout": "3s",
    "idle_in_transaction_session_timeout": "30s",
}


def test_runtime_login_through_pooler_reaches_postgres_as_itself(runtime_engine: Engine) -> None:
    """Client SCRAM auth at PgBouncer, then SCRAM pass-through to PostgreSQL.

    The server login only succeeds if PgBouncer's auth-file verifier is identical (salt
    and iteration count included) to pg_authid's, because PgBouncer reuses the client's
    proof material to authenticate to the server.
    """
    with runtime_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT current_user, session_user, a.usename, a.backend_type"
                " FROM pg_catalog.pg_stat_activity AS a"
                " WHERE a.pid = pg_catalog.pg_backend_pid()"
            )
        ).one()
    assert tuple(row) == ("pebble_backend", "pebble_backend", "pebble_backend", "client backend")


def test_pooler_rejects_a_wrong_password(
    runtime_url: URL, engine_factory: Callable[[URL], Engine]
) -> None:
    engine = engine_factory(runtime_url.set(password="wrong-" + "x" * 32))
    try:
        with pytest.raises(OperationalError), engine.connect():
            pass
    finally:
        engine.dispose()


def test_pooler_rejects_pebble_owner(
    owner_url: URL, runtime_url: URL, engine_factory: Callable[[URL], Engine]
) -> None:
    """pebble_owner is absent from the auth file: migrations cannot use the pooler."""
    engine = engine_factory(owner_url.set(host=runtime_url.host, port=runtime_url.port))
    try:
        with pytest.raises(OperationalError), engine.connect():
            pass
    finally:
        engine.dispose()


def test_runtime_role_cannot_log_in_directly_to_postgresql(
    owner_url: URL, runtime_url: URL, engine_factory: Callable[[URL], Engine]
) -> None:
    """pebble_backend is refused on the direct port (pg_hba.conf), even with its password.

    Same credentials as the pooled runtime URL, pointed at the owner's direct host and
    port. The rejection must come from pg_hba.conf (not a wrong password or a down
    server), and the owner must still get in directly.
    """
    direct = runtime_url.set(host=owner_url.host, port=owner_url.port)
    engine = engine_factory(direct)
    try:
        with pytest.raises(OperationalError) as excinfo, engine.connect():
            pass
    finally:
        engine.dispose()
    message = str(excinfo.value)
    assert "pg_hba.conf rejects connection" in message
    assert 'user "pebble_backend"' in message

    owner = engine_factory(owner_url)
    try:
        with owner.connect() as conn:
            assert conn.execute(text("SELECT session_user")).scalar_one() == "pebble_owner"
    finally:
        owner.dispose()


def test_runtime_role_timeouts_are_configured(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        config = conn.execute(
            text("SELECT rolconfig FROM pg_catalog.pg_roles WHERE rolname = 'pebble_backend'")
        ).scalar_one()
    assert sorted(config) == sorted(f"{k}={v}" for k, v in EXPECTED_TIMEOUTS.items())


def test_new_pooled_server_sessions_carry_the_runtime_timeouts(
    runtime_engine: Engine, pooler_restarted_at: str
) -> None:
    """Role defaults apply when a server session starts, so a session pooled before a
    role change would keep old values. The runner restarts PgBouncer before this suite;
    each sampled server session must have started after that restart."""
    restarted_at = dt.datetime.fromisoformat(pooler_restarted_at)
    seen_pids: set[int] = set()
    with runtime_engine.connect() as first, runtime_engine.connect() as second:
        for conn in (first, second):  # two concurrent transactions: both server sessions
            row = conn.execute(
                text(
                    "SELECT pg_catalog.pg_backend_pid(), a.backend_start,"
                    " pg_catalog.current_setting('statement_timeout'),"
                    " pg_catalog.current_setting('lock_timeout'),"
                    " pg_catalog.current_setting('idle_in_transaction_session_timeout')"
                    " FROM pg_catalog.pg_stat_activity AS a"
                    " WHERE a.pid = pg_catalog.pg_backend_pid()"
                )
            ).one()
            pid, backend_start, statement, lock, idle = row
            seen_pids.add(pid)
            assert backend_start >= restarted_at
            assert {
                "statement_timeout": statement,
                "lock_timeout": lock,
                "idle_in_transaction_session_timeout": idle,
            } == EXPECTED_TIMEOUTS
        first.commit()
        second.commit()
    assert len(seen_pids) == 2


def test_owner_sessions_do_not_inherit_runtime_timeouts(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        assert conn.execute(text("SHOW statement_timeout")).scalar_one() == "0"
