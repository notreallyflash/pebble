"""One error format for every response: problem details (RFC 9457), ``application/problem+json``.

Re-applied from the reviewed A3 module and adapted for T2:

* ``type`` is a stable URN per problem, ``urn:pebble:problem:<slug>``; clients branch on it.
* No ``instance`` member: request paths can carry secrets (invitation tokens), so they are
  never reflected into error bodies.
* Validation errors list locations and messages only, never the submitted values.
* Database statement and lock timeouts, and pool checkout timeouts, become fixed ``503``
  problems. Anything unexpected becomes a bare ``500``. Internal details (exceptions, SQL,
  parameters, URLs, credentials) never appear in a response.
* Extension members are made JSON-safe when the problem is created: ``Decimal`` becomes a
  decimal string (never a JSON number) and floats are refused.
* The A3 bearer-token ``401`` helper is not carried over: authentication is T3.
"""

from __future__ import annotations

import logging
import traceback
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final, Literal, NoReturn
from uuid import UUID

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from app.money import format_decimal

PROBLEM_MEDIA_TYPE: Final = "application/problem+json"
PROBLEM_TYPE_PREFIX: Final = "urn:pebble:problem:"

# SQLSTATEs raised by the runtime role's statement_timeout and lock_timeout (§5.8).
QUERY_CANCELED: Final = "57014"
LOCK_NOT_AVAILABLE: Final = "55P03"

logger = logging.getLogger("pebble.errors")


def problem_type(slug: str) -> str:
    return f"{PROBLEM_TYPE_PREFIX}{slug}"


def _json_safe(value: Any) -> Any:
    """Make an extension value JSON-safe without ever producing a float or JSON number money."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        raise TypeError("problem extensions must not contain floats; use Decimal")
    if isinstance(value, Decimal):
        return format_decimal(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        return [_json_safe(item) for item in value]
    raise TypeError(f"problem extensions cannot contain {type(value).__name__}")


_RESERVED_MEMBERS: Final = frozenset({"type", "title", "status", "detail", "instance"})


class Problem(Exception):
    """An expected error that becomes a problem-details response. Raise it; never return it."""

    def __init__(
        self,
        status: int,
        slug: str,
        title: str,
        detail: str | None = None,
        *,
        headers: Mapping[str, str] | None = None,
        extensions: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(title)
        clash = _RESERVED_MEMBERS.intersection(extensions or {})
        if clash:
            raise ValueError(f"extensions must not override {sorted(clash)}")
        self.status = status
        self.slug = slug
        self.title = title
        self.detail = detail
        self.headers = dict(headers or {})
        self.extensions: dict[str, Any] = _json_safe(dict(extensions or {}))

    def body(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "type": problem_type(self.slug),
            "title": self.title,
            "status": self.status,
        }
        if self.detail:
            body["detail"] = self.detail
        body.update(self.extensions)
        return body


class ProblemDetails(BaseModel):
    """OpenAPI description of every error response (RFC 9457)."""

    model_config = ConfigDict(extra="allow")

    type: str
    title: str
    status: int
    detail: str | None = None


VALIDATION_PROBLEM_TYPE: Final = "urn:pebble:problem:validation-error"


class ValidationIssue(BaseModel):
    """One invalid input: where it is and why it failed. Never the submitted value."""

    model_config = ConfigDict(extra="forbid")

    location: list[str]
    message: str


class ValidationProblemDetails(BaseModel):
    """The exact body of a 422 response. The handler builds the body from this model, and
    the OpenAPI document declares this model, so the two cannot disagree."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["urn:pebble:problem:validation-error"]
    title: Literal["Validation failed"]
    status: Literal[422]
    detail: Literal["The request is not valid."]
    errors: list[ValidationIssue]


def validation_problem(location: Sequence[str], message: str) -> Problem:
    """A 422 with the body of ``ValidationProblemDetails``, for a rule that needs stored state
    (for example an amount checked against the space's currency). Never pass the input."""
    return Problem(
        422,
        "validation-error",
        "Validation failed",
        "The request is not valid.",
        extensions={"errors": [{"location": list(location), "message": message}]},
    )


def problem_response(problem: Problem) -> JSONResponse:
    return JSONResponse(
        problem.body(),
        status_code=problem.status,
        headers=problem.headers,
        media_type=PROBLEM_MEDIA_TYPE,
    )


@dataclass(frozen=True, slots=True)
class _Status:
    slug: str
    title: str


_STATUS: Final[Mapping[int, _Status]] = {
    400: _Status("bad-request", "Bad request"),
    401: _Status("unauthorized", "Unauthorized"),
    403: _Status("forbidden", "Forbidden"),
    404: _Status("not-found", "Not found"),
    405: _Status("method-not-allowed", "Method not allowed"),
    406: _Status("not-acceptable", "Not acceptable"),
    409: _Status("conflict", "Conflict"),
    413: _Status("content-too-large", "Content too large"),
    415: _Status("unsupported-media-type", "Unsupported media type"),
    429: _Status("too-many-requests", "Too many requests"),
}


def internal_error() -> Problem:
    return Problem(500, "internal-error", "Internal server error")


def database_timeout() -> Problem:
    return Problem(
        503,
        "database-timeout",
        "Database timeout",
        "The request took too long in the database. Try again.",
    )


def database_busy() -> Problem:
    return Problem(
        503,
        "database-busy",
        "Database busy",
        "No database connection became available in time. Try again.",
    )


def _sqlstate(exc: DBAPIError) -> str | None:
    return getattr(exc.orig, "sqlstate", None)


_DATABASE_ERRORS: Final = (SQLAlchemyError, psycopg.Error)


def database_error_summary(exc: BaseException) -> str | None:
    """``"<class> (SQLSTATE <code>)"`` for the first database error in ``exc``'s chain.

    ``None`` when no database error is involved. Database exceptions (and tracebacks that
    contain them) carry SQL text, bound values unless hidden, and the server's DETAIL line,
    which can hold row values. Only this summary may be logged for them.
    """
    # Everything attached, not only what a formatter would print: both __cause__ and
    # __context__ (even when suppressed) and the members of exception groups. Cycle-safe.
    seen: set[int] = set()
    pending: list[BaseException] = [exc]
    while pending:
        current = pending.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, _DATABASE_ERRORS):
            origin = current.orig if isinstance(current, DBAPIError) else current
            sqlstate = getattr(origin, "sqlstate", None) or "-"
            return f"{type(origin).__name__} (SQLSTATE {sqlstate})"
        linked = [current.__cause__, current.__context__]
        if isinstance(current, BaseExceptionGroup):
            linked.extend(current.exceptions)
        pending.extend(link for link in linked if link is not None)
    return None


class UnchainedError(RuntimeError):
    """An error that must carry no exception chain. Raise it only with ``raise_unchained``."""


def raise_unchained(error: UnchainedError) -> NoReturn:
    """Raise ``error`` with no ``__cause__`` and no ``__context__``, physically.

    ``raise error from None`` sets ``__cause__`` to ``None`` and ``__suppress_context__``, which
    only stops formatters from *printing* the context: Python still stores the exception that
    was being handled (for example the request's database error) in ``error.__context__``,
    where any code could read it. Here the error is caught at once, its context is cleared
    (the real attribute, not a hidden copy) and it is re-raised with a bare ``raise``, which
    does not attach a new context. Nothing then references the original exception.
    """
    try:
        raise error from None
    except UnchainedError:
        error.__context__ = None
        raise


_MAX_FRAMES: Final = 12


class RedactedDatabaseError(UnchainedError):
    """Stands in for an application exception whose chain includes a database error.

    It has no ``__cause__`` or ``__context__`` and its message holds only exception class
    names, the SQLSTATE and code locations (file, line, function): never exception messages,
    SQL, parameters or source text.
    """


def _code_locations(exc: BaseException) -> str:
    frames = traceback.extract_tb(exc.__traceback__)[-_MAX_FRAMES:]
    return " <- ".join(
        f"{frame.filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{frame.lineno} in {frame.name}"
        for frame in reversed(frames)
    )


class DatabaseErrorRedactionMiddleware:
    """Keeps database-derived exception chains away from the ASGI server's error log.

    Starlette's ``ServerErrorMiddleware`` (the outermost layer) sends the 500 response from
    the catch-all handler and then deliberately re-raises the exception so the server can log
    it; uvicorn logs it with ``exc_info``, which prints the whole ``__cause__``/``__context__``
    chain. If that chain contains a database error, its text (SQL, DETAIL with row values)
    would reach the server log. This middleware sits just inside ``ServerErrorMiddleware``
    (Starlette places user middleware there) and replaces such an exception with a
    ``RedactedDatabaseError`` before it gets that far. The request still fails, the client
    still gets the generic 500 problem, and the server still logs the failure: only the
    sensitive chain is gone. Exceptions without a database error pass through unchanged, so
    programming errors keep their full traceback. Database errors handled by the database
    handlers in ``install_error_handlers`` never reach this point.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        except Exception as exc:
            summary = database_error_summary(exc)
            if summary is None:
                raise
            redacted = RedactedDatabaseError(
                f"{type(exc).__name__} caused by database error {summary}; "
                f"raised at {_code_locations(exc)}"
            )
        else:
            return
        # Outside the except block, and with no context at all: nothing leads back to exc.
        raise_unchained(redacted)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(Problem)
    async def _problem(_request: Request, exc: Problem) -> JSONResponse:
        return problem_response(exc)

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # Only where and why: never the submitted input (it may hold passwords or tokens).
        body = ValidationProblemDetails(
            type=VALIDATION_PROBLEM_TYPE,
            title="Validation failed",
            status=422,
            detail="The request is not valid.",
            errors=[
                ValidationIssue(
                    location=[str(part) for part in err.get("loc", ())],
                    message=str(err.get("msg", "")),
                )
                for err in exc.errors()
            ],
        )
        return JSONResponse(
            body.model_dump(mode="json"), status_code=422, media_type=PROBLEM_MEDIA_TYPE
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        status = _STATUS.get(exc.status_code, _Status("http-error", "HTTP error"))
        # Headers such as Allow (405) are preserved; the exception's detail text is not used.
        problem = Problem(exc.status_code, status.slug, status.title, headers=exc.headers)
        return problem_response(problem)

    @app.exception_handler(PoolTimeoutError)
    async def _pool_timeout(request: Request, _exc: PoolTimeoutError) -> JSONResponse:
        logger.warning("database pool checkout timed out on %s %s", request.method, _route(request))
        return problem_response(database_busy())

    @app.exception_handler(DBAPIError)
    async def _database(request: Request, exc: DBAPIError) -> JSONResponse:
        if _sqlstate(exc) in (QUERY_CANCELED, LOCK_NOT_AVAILABLE):
            logger.warning(
                "database timeout (SQLSTATE %s) on %s %s",
                _sqlstate(exc),
                request.method,
                _route(request),
            )
            return problem_response(database_timeout())
        # Class and SQLSTATE only: the exception text carries the SQL and the server's DETAIL
        # line, which can contain row values (for example "Key (email)=(...) already exists").
        logger.error(
            "database error %s on %s %s",
            database_error_summary(exc),
            request.method,
            _route(request),
        )
        return problem_response(internal_error())

    # Other SQLAlchemy errors (StatementError and friends include the SQL in their text) and
    # unwrapped psycopg errors. Handled here, not by the catch-all below, so Starlette does not
    # re-raise them to the server, which would log the full traceback.
    @app.exception_handler(SQLAlchemyError)
    @app.exception_handler(psycopg.Error)
    async def _other_database(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "database error %s on %s %s",
            database_error_summary(exc),
            request.method,
            _route(request),
        )
        return problem_response(internal_error())

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, RedactedDatabaseError):
            logger.error("unhandled error on %s %s: %s", request.method, _route(request), exc)
            return problem_response(internal_error())
        summary = database_error_summary(exc)
        if summary is not None:
            # Defence in depth: normally DatabaseErrorRedactionMiddleware has already replaced
            # such an exception before it reaches this handler.
            # An application error raised from a database error: its traceback would include
            # the database error's text, so log the classes only.
            logger.error(
                "unhandled error %s caused by database error %s on %s %s",
                type(exc).__name__,
                summary,
                request.method,
                _route(request),
            )
        else:
            logger.error("unhandled error on %s %s", request.method, _route(request), exc_info=exc)
        return problem_response(internal_error())


def _route(request: Request) -> str:
    """The matched route template (``/v1/spaces/{space_id}``), never the raw path."""
    route = request.scope.get("route")
    return str(getattr(route, "path", "<unmatched>"))
