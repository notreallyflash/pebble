"""The runtime engine: synchronous SQLAlchemy 2.x over psycopg 3, through the pooler.

Transition record §5.4, §5.9 and the T2 decisions Q1 and Q2 (approved 2026-12-09):

* Synchronous SQLAlchemy with the psycopg 3 driver. No async engine.
* ``prepare_threshold=None``: no server-side prepared statements on the transaction-pooled
  path.
* A small, bounded client pool: ``pool_size`` (local default 2, matching PgBouncer's two
  server connections), ``max_overflow=0``, a checkout timeout (default 5 s) and pre-ping.
* Returned connections are reset with ROLLBACK by ``reset_connection`` (SQLAlchemy's custom
  reset scheme: ``pool_reset_on_return=None`` plus the pool ``reset`` event). It does exactly
  what the built-in rollback reset does, but if the ROLLBACK fails it raises a
  ``PoolResetError`` that carries only the error class and SQLSTATE and no exception chain.
  SQLAlchemy then logs the failure (``"Exception during reset or similar"``) and invalidates
  the connection as before, but its logged traceback cannot include the database error's SQL
  or DETAIL text, or the request's own database error that was being handled when the
  connection was returned. ``DISCARD ALL`` is never issued, and no
  session-level ``SET`` is ever used: request identity is transaction-local only
  (``app.db.identity``).
* Every newly established DBAPI connection is checked to be logged in as ``pebble_backend``
  (both ``current_user`` and ``session_user``) before the pool hands it out. The check's
  implicit transaction is rolled back, so it leaves no state and holds no pooled server
  connection. The full role guard runs once at startup (``app.db.role_guard``).
"""

from __future__ import annotations

from typing import Any, Final

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.pool import ConnectionPoolEntry, PoolResetState, QueuePool

from app.config import RUNTIME_ROLE, Settings
from app.errors import UnchainedError, database_error_summary, raise_unchained

APPLICATION_NAME: Final = "pebble-backend"
MAX_OVERFLOW: Final = 0
# None: the built-in reset is replaced by reset_connection (same ROLLBACK, redacted failure).
POOL_RESET_ON_RETURN: Final = None

_IDENTITY_QUERY: Final = "SELECT current_user, session_user"


class UnsafeConnectionError(RuntimeError):
    """A newly established connection is not logged in as the runtime role."""


class PoolResetError(UnchainedError):
    """ROLLBACK on return to the pool failed. Carries the error class and SQLSTATE only."""


def reset_connection(
    dbapi_connection: Any, _record: ConnectionPoolEntry | None, reset_state: PoolResetState
) -> None:
    """Pool ``reset`` event: ROLLBACK a returned connection, exactly like the built-in
    ``reset_on_return="rollback"`` in the installed SQLAlchemy (2.0.59, ``_ConnectionFairy._reset``
    and ``DefaultDialect.do_rollback``), with a redacted failure:

    * skipped when ``transaction_was_reset`` (the ``Connection`` already rolled back) or when
      the connection is not ``asyncio_safe`` (never the case for psycopg's sync driver);
    * otherwise ``dbapi_connection.rollback()``, also when ``terminate_only`` is set (the
      connection is being closed or detached): the built-in reset rolls back then too;
    * on failure the pool logs this error and invalidates the connection, as it would with the
      built-in reset.
    """
    if reset_state.transaction_was_reset or not reset_state.asyncio_safe:
        return
    try:
        dbapi_connection.rollback()
    except Exception as error:
        summary = database_error_summary(error) or type(error).__name__
    else:
        return
    # No cause and no context (raise_unchained): the error SQLAlchemy logs references neither
    # the rollback error nor whatever exception was being handled at check-in.
    raise_unchained(PoolResetError(f"rollback on return to the pool failed: {summary}"))


def verify_new_connection(dbapi_connection: Any, _record: ConnectionPoolEntry | None) -> None:
    """``connect`` event: refuse any connection that is not ``pebble_backend``.

    Runs on the raw psycopg connection before SQLAlchemy uses it. The query opens an implicit
    transaction, which is always rolled back; a refused connection is closed here so the
    pool never keeps it.
    """
    try:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(_IDENTITY_QUERY)
            row = cursor.fetchone()
        finally:
            cursor.close()
    finally:
        dbapi_connection.rollback()
    if row is None or tuple(row) != (RUNTIME_ROLE, RUNTIME_ROLE):
        current, session = (row[0], row[1]) if row is not None else (None, None)
        dbapi_connection.close()
        raise UnsafeConnectionError(
            f"runtime connection refused: current_user={current!r}, session_user={session!r}, "
            f"expected {RUNTIME_ROLE!r} for both"
        )


def create_runtime_engine(
    url: str,
    *,
    pool_size: int,
    pool_timeout: float,
    connect_timeout: int,
) -> Engine:
    """Build the runtime engine. Callers pass a URL that ``Settings`` already validated."""
    engine = create_engine(
        url,
        poolclass=QueuePool,
        pool_size=pool_size,
        max_overflow=MAX_OVERFLOW,
        pool_timeout=pool_timeout,
        pool_pre_ping=True,
        pool_reset_on_return=POOL_RESET_ON_RETURN,
        # Bound parameters (such as the request identity) never appear in error messages.
        hide_parameters=True,
        connect_args={
            "prepare_threshold": None,
            "application_name": APPLICATION_NAME,
            "connect_timeout": connect_timeout,
        },
    )
    event.listen(engine, "connect", verify_new_connection)
    event.listen(engine, "reset", reset_connection)
    return engine


def engine_from_settings(settings: Settings) -> Engine:
    return create_runtime_engine(
        settings.database_url.get_secret_value(),
        pool_size=settings.db_pool_size,
        pool_timeout=settings.db_pool_timeout_seconds,
        connect_timeout=settings.db_connect_timeout_seconds,
    )
