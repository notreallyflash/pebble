"""Per-request SQLAlchemy session and transaction (transition record §5.4).

* One ``Session`` per request and one explicit transaction (``session.begin()``).
* ``expire_on_commit=False``: loaded objects are not expired at commit, so nothing reloads
  later in a new transaction without identity.
* ``autobegin=False``: any use of the session outside the request transaction (for example
  after commit) raises instead of silently starting a second transaction.
* Commit only when the endpoint, and the response it builds, complete successfully; roll back
  on any exception, including a raised ``Problem``. Errors are raised, never returned.
* The dependency is declared with ``scope="function"``. In the installed FastAPI (0.166) its
  exit code runs after the endpoint has returned and the response has been serialised, but
  BEFORE the response is sent. A failed commit therefore propagates to the exception
  handlers and the client receives an error, never a success. Tests prove this.
* No connection is checked out until the first statement; requests that never touch the
  database never use the pool.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Callable, Iterator
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request
from fastapi.dependencies.models import Dependant
from fastapi.routing import iter_route_contexts
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.identity import VerifiedIdentity, bind_identity, get_verified_identity
from app.errors import database_error_summary

logger = logging.getLogger("pebble.db")


class DatabaseNotReadyError(RuntimeError):
    """The application lifespan has not created the database session factory."""


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine,
        expire_on_commit=False,
        autobegin=False,
        autoflush=True,
    )


def _session_factory(request: Request) -> sessionmaker[Session]:
    factory: sessionmaker[Session] | None = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise DatabaseNotReadyError("the database is not initialised (lifespan not running)")
    return factory


def _rollback_quietly(session: Session) -> None:
    """Roll back without masking the exception that caused it."""
    try:
        session.rollback()
    except Exception as error:
        # Class and SQLSTATE only (no traceback): see app.errors.database_error_summary.
        logger.warning(
            "rollback after a failed request also failed: %s",
            database_error_summary(error) or type(error).__name__,
        )


def request_session(
    request: Request,
    identity: Annotated[VerifiedIdentity | None, Depends(get_verified_identity)],
) -> Iterator[Session]:
    session = _session_factory(request)()
    try:
        bind_identity(session, identity)
        session.begin()
        yield session
        session.commit()
    except BaseException:
        _rollback_quietly(session)
        raise
    finally:
        session.close()


DbSession = Annotated[Session, Depends(request_session, scope="function")]
"""The request's session. Use it as an endpoint parameter type: ``session: DbSession``.

Endpoints and dependencies that use it must be plain ``def`` (see
``assert_sync_database_endpoints``)."""


class AsyncDatabaseEndpointError(RuntimeError):
    """An ``async def`` endpoint or dependency uses the synchronous request session."""


def _is_async(call: Callable[..., Any] | None) -> bool:
    if call is None:
        return False
    target = call if inspect.isroutine(call) else getattr(call, "__call__", call)  # noqa: B004
    return inspect.iscoroutinefunction(target) or inspect.isasyncgenfunction(target)


def _uses_session(dependant: Dependant, offenders: list[str], route: str) -> bool:
    uses = dependant.call is request_session
    for sub in dependant.dependencies:
        if _uses_session(sub, offenders, route):
            uses = True
    if uses and dependant.call is not request_session and _is_async(dependant.call):
        name = getattr(dependant.call, "__qualname__", repr(dependant.call))
        offenders.append(f"{route}: {name}")
    return uses


def async_database_endpoints(app: FastAPI) -> list[str]:
    """Every ``async def`` endpoint or dependency whose dependency tree includes the session.

    SQLAlchemy and psycopg are synchronous here (decision O10). FastAPI runs ``def`` endpoints
    in a thread pool, but runs ``async def`` ones on the event loop, where each blocking query
    would stall every other request. A ``def`` endpoint is therefore the only safe form.
    """
    offenders: list[str] = []
    for context in iter_route_contexts(app.routes):
        dependant = getattr(context, "dependant", None)
        if isinstance(dependant, Dependant):
            methods = ",".join(sorted(getattr(context, "methods", None) or ()))
            _uses_session(dependant, offenders, f"{methods} {context.path}")
    return sorted(set(offenders))


def assert_sync_database_endpoints(app: FastAPI) -> None:
    """Refuse to start when any ``async def`` endpoint or dependency uses ``DbSession``."""
    offenders = async_database_endpoints(app)
    if offenders:
        raise AsyncDatabaseEndpointError(
            "endpoints and dependencies that use DbSession must be plain 'def' "
            "(synchronous SQLAlchemy would block the event loop): " + "; ".join(offenders)
        )
