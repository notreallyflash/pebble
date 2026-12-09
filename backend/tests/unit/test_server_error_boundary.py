"""Database diagnostics never leave the process through the ASGI server or SQLAlchemy's pool.

Two framework behaviours would otherwise log a database error's full text:

* Starlette's ``ServerErrorMiddleware`` re-raises every exception that reaches the catch-all
  handler so the server can log it, and uvicorn logs it with ``exc_info`` (``uvicorn.error``,
  "Exception in ASGI application"), printing the whole ``__cause__``/``__context__`` chain;
* SQLAlchemy's pool logs a failed reset-on-return ROLLBACK with ``exc_info=True``, including
  whatever exception was being handled when the connection was returned.

The ASGI tests run the real application under a real uvicorn server (loopback, ephemeral
port, no lifespan, no database) and capture every logger through the root logger. The pool
tests use a real ``QueuePool`` with a fake DBAPI connection. Each has a negative control that
shows the leak without the safeguard, so the checks are known to see the real boundary.
"""

from __future__ import annotations

import logging
import socket
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import psycopg
import pytest
import uvicorn
from fastapi import FastAPI
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import QueuePool

from app.db.engine import PoolResetError, reset_connection
from app.errors import (
    DatabaseErrorRedactionMiddleware,
    RedactedDatabaseError,
    UnchainedError,
    raise_unchained,
)
from app.main import create_app

SENTINEL = "carol@example.test-row-value-90210"
SQL = "INSERT INTO app.member (email) VALUES (%(email)s) RETURNING id"
SERVER_TEXT = f"duplicate key value violates unique constraint\nDETAIL:  Key (email)=({SENTINEL})"
LEAK_MARKERS = (SENTINEL, "INSERT INTO", "DETAIL", "duplicate key")


class FakeUniqueViolation(psycopg.errors.UniqueViolation):
    """A psycopg error whose server text holds a row value."""


def _database_error() -> IntegrityError:
    return IntegrityError(SQL, {"email": SENTINEL}, FakeUniqueViolation(SERVER_TEXT))


def _render(record: logging.LogRecord) -> str:
    """The record as a handler would emit it, traceback and exception chain included."""
    return logging.Formatter("%(name)s %(levelname)s %(message)s").format(record)


def _chain(exc: BaseException | None) -> list[BaseException]:
    chain: list[BaseException] = []
    while exc is not None and exc not in chain:
        chain.append(exc)
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return chain


# ----------------------------------------------------------------- ASGI server boundary


def create_member() -> None:
    """An application error raised from a database error (Python exception chaining)."""
    try:
        raise _database_error()
    except IntegrityError as error:
        raise ValueError(f"could not create member: {error}") from error


def broken_endpoint() -> None:
    """An ordinary programming error: no database involved."""
    settings: dict[str, int] = {}
    settings["missing-configuration-key"] += 1


def _app(endpoint: Callable[[], None], *, redaction: bool = True) -> FastAPI:
    app = create_app()
    app.get("/v1/members/{member_id}")(lambda member_id: endpoint())
    if not redaction:  # negative control only
        app.user_middleware = [
            m for m in app.user_middleware if id(m.cls) != id(DatabaseErrorRedactionMiddleware)
        ]
    return app


@contextmanager
def _served(app: FastAPI) -> Iterator[str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    config = uvicorn.Config(app, log_config=None, lifespan="off", access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "uvicorn did not start"
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(10)
        sock.close()


def _request(app: FastAPI, caplog: pytest.LogCaptureFixture) -> tuple[httpx.Response, list[Any]]:
    caplog.set_level(logging.DEBUG)
    with _served(app) as base:
        response = httpx.get(f"{base}/v1/members/7", timeout=10)
        time.sleep(0.2)  # the server logs after the response has been sent
    return response, list(caplog.records)


def test_a_database_derived_chain_never_reaches_the_server_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    response, records = _request(_app(create_member), caplog)

    # The client gets the existing generic problem; the request still failed.
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "urn:pebble:problem:internal-error",
        "title": "Internal server error",
        "status": 500,
    }
    # The server did log the failure, so nothing was hidden.
    server = [r for r in records if r.name == "uvicorn.error" and r.exc_info]
    assert len(server) == 1
    assert server[0].getMessage().startswith("Exception in ASGI application")
    logged = server[0].exc_info[1] if server[0].exc_info else None
    assert isinstance(logged, RedactedDatabaseError)
    # No database exception is reachable from what the server logged: not printed, and not
    # referenced at all (the real __context__ field, no override, is empty).
    assert [type(e) for e in _chain(logged)] == [RedactedDatabaseError]
    assert logged.__cause__ is None and logged.__context__ is None
    # Every emitted diagnostic, from every logger, rendered with its traceback.
    rendered = "\n".join(_render(r) for r in records)
    for marker in LEAK_MARKERS:
        assert marker not in rendered, marker
    assert "could not create member" not in rendered  # app messages may embed DB text
    # Safe diagnostics remain: classes, SQLSTATE, route template and code location.
    assert "ValueError caused by database error FakeUniqueViolation (SQLSTATE 23505)" in rendered
    assert "in create_member" in rendered
    assert "GET /v1/members/{member_id}" in rendered
    pebble = [r for r in records if r.name.startswith("pebble")]
    assert pebble and all(r.exc_info is None for r in pebble)


def test_negative_control_without_the_safeguard_the_server_log_leaks(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Proves the test above observes the real server boundary."""
    response, records = _request(_app(create_member, redaction=False), caplog)
    assert response.status_code == 500
    assert SENTINEL not in response.text  # the response was always safe...
    server = "\n".join(_render(r) for r in records if r.name == "uvicorn.error")
    assert SENTINEL in server  # ...but the server log was not
    assert "INSERT INTO" in server


def test_positive_control_programming_errors_keep_full_diagnostics(
    caplog: pytest.LogCaptureFixture,
) -> None:
    response, records = _request(_app(broken_endpoint), caplog)
    assert response.status_code == 500
    assert "missing-configuration-key" not in response.text
    server = [r for r in records if r.name == "uvicorn.error" and r.exc_info]
    assert len(server) == 1
    assert server[0].exc_info is not None and isinstance(server[0].exc_info[1], KeyError)
    rendered = _render(server[0])
    assert "Traceback" in rendered
    assert "in broken_endpoint" in rendered
    assert "missing-configuration-key" in rendered
    pebble = [r for r in records if r.name == "pebble.errors"]
    assert len(pebble) == 1 and pebble[0].exc_info is not None


def test_a_database_error_itself_is_handled_without_reaching_the_server(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def endpoint() -> None:
        raise _database_error()

    response, records = _request(_app(endpoint), caplog)
    assert response.status_code == 500
    assert not [r for r in records if r.name == "uvicorn.error" and r.exc_info]
    rendered = "\n".join(_render(r) for r in records)
    for marker in LEAK_MARKERS:
        assert marker not in rendered, marker
    assert "FakeUniqueViolation (SQLSTATE 23505)" in rendered


# ------------------------------------------------------------------ pool reset on return


class FakeDBAPIConnection:
    def __init__(self, *, rollback_fails: bool) -> None:
        self.rollback_fails = rollback_fails
        self.rollbacks = 0
        self.closed = False

    def rollback(self) -> None:
        self.rollbacks += 1
        if self.rollback_fails:
            raise psycopg.OperationalError(f"server text during rollback: {SENTINEL}")

    def close(self) -> None:
        self.closed = True


def _pool(
    connection: FakeDBAPIConnection,
    *,
    builtin_reset: bool = False,
    created: list[FakeDBAPIConnection] | None = None,
) -> QueuePool:
    """The first connection is ``connection``; any replacement is a new, healthy one."""
    made = created if created is not None else []

    def creator() -> Any:  # a fake DBAPI connection
        made.append(connection if not made else FakeDBAPIConnection(rollback_fails=False))
        return made[-1]

    if builtin_reset:  # negative control: SQLAlchemy's own rollback reset
        return QueuePool(creator, pool_size=1, max_overflow=0)
    pool = QueuePool(creator, pool_size=1, max_overflow=0, reset_on_return=None)
    event.listen(pool, "reset", reset_connection)
    return pool


def _return_while_handling_a_database_error(pool: QueuePool) -> None:
    """The request session returns its connection inside its ``except`` block."""
    fairy = pool.connect()
    try:
        raise _database_error()
    except IntegrityError:
        fairy.close()


def test_a_successful_reset_rolls_back_and_keeps_the_connection() -> None:
    connection = FakeDBAPIConnection(rollback_fails=False)
    pool = _pool(connection)
    pool.connect().close()
    assert connection.rollbacks == 1
    assert not connection.closed
    pool.connect().close()  # reused, not replaced
    assert connection.rollbacks == 2


def test_a_failed_reset_is_logged_redacted_and_the_connection_is_invalidated(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    connection = FakeDBAPIConnection(rollback_fails=True)
    created: list[FakeDBAPIConnection] = []
    pool = _pool(connection, created=created)
    _return_while_handling_a_database_error(pool)

    assert connection.rollbacks == 1
    assert connection.closed  # invalidated, never handed out again
    failures = [r for r in caplog.records if r.getMessage() == "Exception during reset or similar"]
    assert len(failures) == 1
    assert failures[0].exc_info is not None
    logged = failures[0].exc_info[1]
    assert isinstance(logged, PoolResetError)
    # Nothing is attached: not the rollback error, not the request's database error.
    assert logged.__cause__ is None and logged.__context__ is None
    assert logged.__suppress_context__ is True
    assert [type(e) for e in _chain(logged)] == [PoolResetError]
    # Recovery: the next checkout gets a new, healthy connection, which is reset normally.
    fairy = pool.connect()
    assert id(fairy.dbapi_connection) == id(created[1]) and len(created) == 2
    fairy.close()
    assert created[1].rollbacks == 1 and not created[1].closed
    rendered = "\n".join(_render(r) for r in caplog.records)
    for marker in LEAK_MARKERS:
        assert marker not in rendered, marker
    assert "rollback on return to the pool failed: OperationalError (SQLSTATE -)" in rendered


def test_negative_control_the_builtin_reset_leaks_into_the_pool_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    connection = FakeDBAPIConnection(rollback_fails=True)
    _return_while_handling_a_database_error(_pool(connection, builtin_reset=True))
    rendered = "\n".join(_render(r) for r in caplog.records)
    assert SENTINEL in rendered
    assert "INSERT INTO" in rendered  # the request's own error, via the exception context
    assert connection.closed


@pytest.mark.parametrize(
    ("transaction_was_reset", "terminate_only", "asyncio_safe", "rolls_back"),
    [
        (False, False, True, True),  # normal check-in
        (True, False, True, False),  # the Connection already rolled back
        (False, True, True, True),  # closing or detaching: the built-in reset still rolls back
        (True, True, True, False),
        (False, False, False, False),  # not safe to use the connection (async only)
    ],
)
def test_reset_matches_the_builtin_rollback_rules(
    transaction_was_reset: bool, terminate_only: bool, asyncio_safe: bool, rolls_back: bool
) -> None:
    from sqlalchemy.pool import PoolResetState

    connection = FakeDBAPIConnection(rollback_fails=False)
    state = PoolResetState(
        transaction_was_reset=transaction_was_reset,
        terminate_only=terminate_only,
        asyncio_safe=asyncio_safe,
    )
    reset_connection(connection, None, state)
    assert connection.rollbacks == (1 if rolls_back else 0)


class _CountingSQLite:
    """A real in-memory SQLite DBAPI connection that records every ROLLBACK."""

    def __init__(self, log: list[str]) -> None:
        object.__setattr__(self, "_inner", sqlite3.connect(":memory:", check_same_thread=False))
        object.__setattr__(self, "_log", log)

    def rollback(self) -> None:
        self._log.append("rollback")
        self._inner.rollback()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._inner, name, value)


def _rollbacks_per_scenario(*, builtin: bool) -> dict[str, int]:
    log: list[str] = []
    engine = create_engine(
        "sqlite://",
        creator=lambda: _CountingSQLite(log),
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        pool_reset_on_return="rollback" if builtin else None,
    )
    if not builtin:
        event.listen(engine, "reset", reset_connection)

    def closed_connection() -> None:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    def committed_connection() -> None:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            connection.commit()

    def detached() -> None:
        raw = engine.raw_connection()
        raw.detach()
        raw.close()

    scenarios: dict[str, Callable[[], None]] = {
        "raw-checkin": lambda: engine.raw_connection().close(),  # transaction not yet reset
        "connection-closed": closed_connection,  # Connection rolled back: transaction_was_reset
        "connection-committed": committed_connection,
        "detached": detached,  # terminate_only
        "invalidated": lambda: engine.raw_connection().invalidate(),
    }
    closed_connection()  # warm-up: dialect initialisation on the first connection
    counts: dict[str, int] = {}
    for name, scenario in scenarios.items():
        log.clear()
        scenario()
        counts[name] = log.count("rollback")
    engine.dispose()
    return counts


def test_reset_rolls_back_exactly_when_the_installed_builtin_reset_does() -> None:
    """Upgrade guard through public API only: the same check-in scenarios run on an engine with
    SQLAlchemy's built-in ``reset_on_return="rollback"`` and on one with ``reset_connection``.
    Any SQLAlchemy release that changes when the built-in reset rolls back fails here.
    """
    builtin = _rollbacks_per_scenario(builtin=True)
    assert builtin == _rollbacks_per_scenario(builtin=False)
    assert builtin["raw-checkin"] == 1  # the case the reset exists for is really exercised


# ------------------------------------------------------------- middleware unit behaviour


def test_the_middleware_wraps_the_handlers_inside_every_layer_that_sees_exceptions() -> None:
    """Built stack (FastAPI 0.166): ServerErrorMiddleware -> ExceptionTelemetryMiddleware ->
    AppBodyLimitMiddleware -> DatabaseErrorRedactionMiddleware -> ExceptionMiddleware.

    Both outer layers that observe unhandled exceptions (the server re-raise and FastAPI's
    OpenTelemetry exception events) therefore only ever see the redacted exception.
    """
    from starlette.middleware.errors import ServerErrorMiddleware
    from starlette.middleware.exceptions import ExceptionMiddleware

    layers: list[Any] = []
    node: Any = create_app().build_middleware_stack()
    while node is not None and len(layers) < 10:
        layers.append(node)
        node = getattr(node, "app", None)
    names = [type(layer).__name__ for layer in layers]
    assert isinstance(layers[0], ServerErrorMiddleware)
    ours = next(
        i for i, layer in enumerate(layers) if isinstance(layer, DatabaseErrorRedactionMiddleware)
    )
    assert isinstance(layers[ours + 1], ExceptionMiddleware)
    assert names.index("ExceptionTelemetryMiddleware") < ours
    assert names.count("DatabaseErrorRedactionMiddleware") == 1


def _run_middleware(error: BaseException, scope_type: str = "http") -> BaseException | None:
    import asyncio

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        raise error

    async def call() -> None:
        await DatabaseErrorRedactionMiddleware(inner)({"type": scope_type}, None, None)  # type: ignore[arg-type]

    try:
        asyncio.run(call())
    except BaseException as raised:
        return raised
    return None


@pytest.mark.parametrize(
    "error",
    [KeyError("k"), ValueError("v"), KeyboardInterrupt(), SystemExit(3)],
    ids=["programming-error", "value-error", "keyboard-interrupt", "system-exit"],
)
def test_non_database_and_process_control_exceptions_pass_through_unchanged(
    error: BaseException,
) -> None:
    assert _run_middleware(error) is error


def test_cancellation_passes_through_unchanged() -> None:
    import asyncio

    error = asyncio.CancelledError()
    assert _run_middleware(error) is error


def test_non_http_scopes_are_not_touched() -> None:
    error = ValueError("lifespan")
    error.__cause__ = _database_error()
    assert _run_middleware(error, scope_type="lifespan") is error


def _with_database_context() -> ValueError:
    try:
        raise _database_error()
    except IntegrityError:
        try:
            raise ValueError("implicit context only")
        except ValueError as error:
            return error


@pytest.mark.parametrize(
    "build",
    [
        _with_database_context,
        lambda: ExceptionGroup("group", [KeyError("k"), _database_error()]),
        lambda: _cause_differs_from_context(),
    ],
    ids=["implicit-context", "exception-group", "context-hidden-behind-cause"],
)
def test_database_derived_exceptions_become_a_fresh_unchained_error(
    build: Callable[[], BaseException],
) -> None:
    raised = _run_middleware(build())
    assert isinstance(raised, RedactedDatabaseError)
    assert raised.__cause__ is None and raised.__context__ is None
    assert "FakeUniqueViolation (SQLSTATE 23505)" in str(raised)
    assert SENTINEL not in str(raised)


def _cause_differs_from_context() -> ValueError:
    """``raise X from Y`` while handling a database error: printers show only Y."""
    try:
        raise _database_error()
    except IntegrityError:
        try:
            raise ValueError("outer") from KeyError("unrelated")
        except ValueError as error:
            return error


def test_cyclic_chains_terminate() -> None:
    first, second = ValueError("a"), KeyError("b")
    first.__context__, second.__context__ = second, first
    assert _run_middleware(first) is first


def _raise_while_handling_a_database_error(raiser: Callable[[], None]) -> BaseException:
    try:
        raise _database_error()
    except IntegrityError:
        try:
            raiser()
        except BaseException as raised:  # the test inspects what escaped
            return raised
    raise AssertionError("nothing was raised")


def test_from_none_only_hides_the_context_but_raise_unchained_removes_it() -> None:
    """Negative control first: a plain ``raise ... from None`` keeps the database error."""

    def plain() -> None:
        raise RuntimeError("redacted") from None

    hidden = _raise_while_handling_a_database_error(plain)
    assert hidden.__suppress_context__ is True
    assert isinstance(hidden.__context__, IntegrityError)  # not printed, but still referenced

    error_types: tuple[type[UnchainedError], ...] = (RedactedDatabaseError, PoolResetError)
    for error_type in error_types:

        def raiser(error_type: type[UnchainedError] = error_type) -> None:
            raise_unchained(error_type("redacted"))

        removed = _raise_while_handling_a_database_error(raiser)
        assert type(removed) is error_type
        assert removed.__context__ is None and removed.__cause__ is None
        assert removed.__suppress_context__ is True
        # No descriptor override: __context__ is the ordinary BaseException attribute.
        assert "__context__" not in vars(error_type) and "__context__" not in vars(UnchainedError)


def test_the_context_stays_removed_when_outer_layers_catch_and_reraise() -> None:
    """Framework layers (telemetry, ServerErrorMiddleware) catch and re-raise the error."""

    def nested() -> None:
        try:
            raise_unchained(RedactedDatabaseError("redacted"))
        except RedactedDatabaseError as error:
            try:
                raise KeyError("framework bookkeeping")
            except KeyError:
                pass
            raise error  # explicit re-raise, as ServerErrorMiddleware does

    escaped = _raise_while_handling_a_database_error(nested)
    assert isinstance(escaped, RedactedDatabaseError)
    assert escaped.__context__ is None and escaped.__cause__ is None


def test_unchained_errors_keep_normal_exception_semantics() -> None:
    import io
    import pickle
    import traceback

    error = _raise_while_handling_a_database_error(
        lambda: raise_unchained(PoolResetError("rollback on return failed: X (SQLSTATE 08006)"))
    )
    # Ordinary handling: caught by its own class, its base classes and Exception.
    assert isinstance(error, PoolResetError | UnchainedError | RuntimeError | Exception)
    assert error.args == ("rollback on return failed: X (SQLSTATE 08006)",)
    assert error.__traceback__ is not None
    # Every standard rendering path shows the error and nothing else.
    rendered = [
        "".join(traceback.TracebackException.from_exception(error).format()),
        "".join(traceback.format_exception(error)),
    ]
    buffer = io.StringIO()
    traceback.print_exception(error, file=buffer)
    rendered.append(buffer.getvalue())
    record = logging.LogRecord(
        "t", logging.ERROR, __file__, 1, "msg", None, (type(error), error, error.__traceback__)
    )
    rendered.append(logging.Formatter().format(record))
    for output in rendered:
        assert "PoolResetError: rollback on return failed: X (SQLSTATE 08006)" in output
        assert "During handling" not in output and "direct cause" not in output
        for marker in LEAK_MARKERS:
            assert marker not in output
    assert traceback.TracebackException.from_exception(error).__context__ is None
    # Serialisation keeps class and message and carries no chain.
    restored = pickle.loads(pickle.dumps(error))  # noqa: S301 - round trip of our own object
    assert type(restored) is PoolResetError and restored.args == error.args
    assert restored.__context__ is None and restored.__cause__ is None
