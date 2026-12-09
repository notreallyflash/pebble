"""Request identity cannot leak through PgBouncer transaction pooling (§5.6).

All connections are real pebble_backend logins through PgBouncer. The pooler is
configured with max 2 server connections and LIFO reuse, and these tests assert actual
server-connection reuse via pg_backend_pid(): two separate direct PostgreSQL
connections would prove nothing about pooling.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DataError

USER_A = uuid.UUID("0b6f8a52-3c1e-4b8e-9f43-0d6a2f1c9e01")
USER_B = uuid.UUID("7d2c41e9-85a0-4f6b-b1d3-5e9a0c7f2b02")
POOL_SERVER_CONNECTIONS = 2


def _set_identity(conn: Connection, user_id: uuid.UUID) -> None:
    conn.execute(
        text("SELECT pg_catalog.set_config('pebble.user_id', :uid, true)"), {"uid": str(user_id)}
    )


def _identity_and_pid(conn: Connection) -> tuple[uuid.UUID | None, int]:
    row = conn.execute(text("SELECT app.current_user_id(), pg_catalog.pg_backend_pid()")).one()
    return row[0], row[1]


def test_identity_is_gone_after_commit(runtime_engine: Engine) -> None:
    with runtime_engine.connect() as conn:
        _set_identity(conn, USER_A)
        assert _identity_and_pid(conn)[0] == USER_A
        conn.commit()
        assert _identity_and_pid(conn)[0] is None


def test_identity_is_gone_after_rollback(runtime_engine: Engine) -> None:
    with runtime_engine.connect() as conn:
        _set_identity(conn, USER_A)
        assert _identity_and_pid(conn)[0] == USER_A
        conn.rollback()
        assert _identity_and_pid(conn)[0] is None


def test_identity_is_gone_after_a_failed_transaction(runtime_engine: Engine) -> None:
    with runtime_engine.connect() as conn:
        _set_identity(conn, USER_A)
        with pytest.raises(DataError):
            conn.execute(text("SELECT 1 / 0"))
        conn.rollback()
        assert _identity_and_pid(conn)[0] is None


def test_reusing_one_client_connection_never_retains_identity(runtime_engine: Engine) -> None:
    with runtime_engine.connect() as conn:
        for user in (USER_A, USER_B, USER_A, USER_B):
            assert _identity_and_pid(conn)[0] is None
            _set_identity(conn, user)
            assert _identity_and_pid(conn)[0] == user
            conn.commit()
        assert _identity_and_pid(conn)[0] is None


def test_server_connection_reused_by_another_client_carries_no_identity(
    runtime_engine: Engine,
) -> None:
    with runtime_engine.connect() as client_a:
        _set_identity(client_a, USER_A)
        identity, server_pid = _identity_and_pid(client_a)
        assert identity == USER_A
        client_a.commit()

    observed: list[tuple[uuid.UUID | None, int]] = []
    for _ in range(10):
        with runtime_engine.connect() as client_b:
            observed.append(_identity_and_pid(client_b))
            client_b.commit()
    # Real reuse happened: a later client got client A's server connection ...
    assert server_pid in {pid for _, pid in observed}
    # ... and no client ever saw an identity it did not set.
    assert all(identity is None for identity, _ in observed)


def test_interleaved_clients_cannot_observe_each_other(runtime_engine: Engine) -> None:
    with runtime_engine.connect() as client_a, runtime_engine.connect() as client_b:
        _set_identity(client_a, USER_A)
        _set_identity(client_b, USER_B)
        identity_a, pid_a = _identity_and_pid(client_a)
        identity_b, pid_b = _identity_and_pid(client_b)
        assert pid_a != pid_b  # both transactions hold a server connection at once
        assert (identity_a, identity_b) == (USER_A, USER_B)
        client_a.commit()
        assert _identity_and_pid(client_b)[0] == USER_B
        client_b.rollback()
        assert _identity_and_pid(client_a)[0] is None
        assert _identity_and_pid(client_b)[0] is None
        client_a.commit()
        client_b.commit()


def test_many_clients_share_a_tiny_server_pool_without_leaks(runtime_engine: Engine) -> None:
    server_pids: set[int] = set()
    for index in range(20):
        user = USER_A if index % 2 == 0 else USER_B
        with runtime_engine.connect() as conn:
            identity, pid = _identity_and_pid(conn)
            assert identity is None
            _set_identity(conn, user)
            assert _identity_and_pid(conn) == (user, pid)
            server_pids.add(pid)
            if index % 3 == 0:
                conn.rollback()
            else:
                conn.commit()
    # 20 client connections were served by at most the configured server connections.
    assert 1 <= len(server_pids) <= POOL_SERVER_CONNECTIONS
