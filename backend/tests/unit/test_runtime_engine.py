"""Runtime engine configuration (T2 Q1, Q2) and the new-connection identity check."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.pool import QueuePool

from app.config import Settings
from app.db import engine as engine_module
from app.db.engine import (
    UnsafeConnectionError,
    create_runtime_engine,
    engine_from_settings,
    verify_new_connection,
)

URL = "postgresql+psycopg://pebble_backend:unit-test-password@127.0.0.1:56433/pebble"


@pytest.fixture
def engine() -> Iterator[Engine]:
    settings = Settings(database_url=SecretStr(URL))
    built = engine_from_settings(settings)
    yield built
    built.dispose()


def test_engine_is_synchronous_psycopg(engine: Engine) -> None:
    assert engine.dialect.driver == "psycopg"
    assert engine.dialect.is_async is False
    assert engine.url.username == "pebble_backend"


def test_pool_is_bounded_with_the_approved_defaults(engine: Engine) -> None:
    pool = engine.pool
    assert isinstance(pool, QueuePool)
    assert pool.size() == 2
    assert pool._max_overflow == 0
    assert pool._timeout == 5.0
    assert pool._pre_ping is True


def test_returned_connections_are_reset_by_the_redacting_rollback_handler(engine: Engine) -> None:
    from sqlalchemy.pool.base import ResetStyle

    from app.db.engine import reset_connection

    # The built-in reset is off; the pool "reset" event performs the same ROLLBACK.
    assert engine.pool._reset_on_return is ResetStyle.reset_none
    assert event.contains(engine, "reset", reset_connection)
    assert list(engine.pool.dispatch.reset) == [reset_connection]  # registered exactly once


def test_exact_create_engine_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    real_create_engine = create_engine

    def spy(url: str, **kwargs: Any) -> Engine:
        captured.update(kwargs)
        return real_create_engine(url, **kwargs)

    monkeypatch.setattr("app.db.engine.create_engine", spy)
    built = engine_from_settings(Settings(database_url=SecretStr(URL)))
    built.dispose()
    assert captured == {
        "poolclass": QueuePool,
        "pool_size": 2,
        "max_overflow": 0,
        "pool_timeout": 5.0,
        "pool_pre_ping": True,
        "pool_reset_on_return": None,
        "hide_parameters": True,
        "connect_args": {
            "prepare_threshold": None,
            "application_name": "pebble-backend",
            "connect_timeout": 10,
        },
    }


def test_bound_parameters_are_hidden_in_errors(engine: Engine) -> None:
    assert engine.hide_parameters is True


def test_identity_check_is_registered_for_every_new_connection(engine: Engine) -> None:
    assert event.contains(engine, "connect", verify_new_connection)


def test_pool_size_and_timeout_follow_settings() -> None:
    built = create_runtime_engine(URL, pool_size=4, pool_timeout=1.5, connect_timeout=3)
    try:
        assert isinstance(built.pool, QueuePool)
        assert built.pool.size() == 4
        assert built.pool._timeout == 1.5
        assert built.pool._max_overflow == 0
    finally:
        built.dispose()


def test_engine_module_never_issues_discard_all_or_session_set() -> None:
    source = engine_module.__file__
    assert source is not None
    code = Path(source).read_text(encoding="utf-8").upper()
    assert 'DISCARD ALL"' not in code and "DISCARD ALL'" not in code
    assert '"SET ' not in code and "'SET " not in code


# ------------------------------------------------------------ connect-event check


class FakeCursor:
    def __init__(self, row: tuple[str, str] | None) -> None:
        self.row = row
        self.executed: list[str] = []
        self.closed = False

    def execute(self, query: str) -> None:
        self.executed.append(query)

    def fetchone(self) -> tuple[str, str] | None:
        return self.row

    def close(self) -> None:
        self.closed = True


class FakeDbapiConnection:
    def __init__(self, row: tuple[str, str] | None, *, fail: bool = False) -> None:
        self.cursor_obj = FakeCursor(row)
        self.fail = fail
        self.log: list[str] = []

    def cursor(self) -> FakeCursor:
        if self.fail:
            raise OSError("network down")
        return self.cursor_obj

    def rollback(self) -> None:
        self.log.append("rollback")

    def close(self) -> None:
        self.log.append("close")


def test_runtime_login_is_accepted_and_its_transaction_rolled_back() -> None:
    conn = FakeDbapiConnection(("pebble_backend", "pebble_backend"))
    verify_new_connection(conn, None)
    assert conn.cursor_obj.executed == ["SELECT current_user, session_user"]
    assert conn.cursor_obj.closed is True
    assert conn.log == ["rollback"]


@pytest.mark.parametrize(
    "row",
    [
        ("pebble_owner", "pebble_owner"),
        ("postgres", "postgres"),
        ("pebble_backend", "pebble_owner"),  # SET ROLE from another login
        ("pebble_owner", "pebble_backend"),
        None,
    ],
)
def test_any_other_identity_is_refused_rolled_back_and_closed(
    row: tuple[str, str] | None,
) -> None:
    conn = FakeDbapiConnection(row)
    with pytest.raises(UnsafeConnectionError, match="expected 'pebble_backend'"):
        verify_new_connection(conn, None)
    assert conn.log == ["rollback", "close"]


def test_a_failing_check_still_rolls_back() -> None:
    conn = FakeDbapiConnection(None, fail=True)
    with pytest.raises(OSError):
        verify_new_connection(conn, None)
    assert conn.log == ["rollback"]
