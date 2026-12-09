"""Database errors are logged as class and SQLSTATE only: never SQL, parameters, server text
(DETAIL can hold row values) or a traceback that would contain them. Clients get a bare 500.

Every captured record is rendered with a real ``logging.Formatter``, so the formatted
traceback (if any) is checked as well as the message.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError, OperationalError, StatementError

from app.db.session import _rollback_quietly
from app.errors import database_error_summary
from app.main import create_app

SENTINEL = "alice@example.test-row-value-31337"
SQL = "INSERT INTO app.t (email) VALUES (%(email)s) -- statement text must not be logged"
SERVER_TEXT = f"duplicate key value violates unique constraint\nDETAIL:  Key (email)=({SENTINEL})"


class FakePsycopgError(psycopg.errors.UniqueViolation):
    """A psycopg error with server text that contains a row value."""


def _unique_violation() -> IntegrityError:
    return IntegrityError(SQL, {"email": SENTINEL}, FakePsycopgError(SERVER_TEXT))


def _raise(error: BaseException) -> Callable[[], None]:
    def endpoint() -> None:
        raise error

    return endpoint


def _chained() -> None:
    try:
        raise _unique_violation()
    except IntegrityError as error:
        raise ValueError("could not create the item") from error


CASES: dict[str, Callable[[], None]] = {
    "dbapi-error": _raise(_unique_violation()),
    "dbapi-timeout": _raise(
        OperationalError(SQL, {"email": SENTINEL}, psycopg.errors.QueryCanceled(SERVER_TEXT))
    ),
    "statement-error": _raise(
        StatementError(f"bad parameter {SENTINEL}", SQL, {"p": SENTINEL}, ValueError(SENTINEL))
    ),
    "raw-psycopg-error": _raise(FakePsycopgError(SERVER_TEXT)),
    "app-error-chained-from-database": _chained,
}


def _logged(caplog: pytest.LogCaptureFixture) -> str:
    formatter = logging.Formatter("%(name)s %(levelname)s %(message)s")
    return "\n".join(formatter.format(record) for record in caplog.records)


@pytest.mark.parametrize("case", sorted(CASES))
def test_database_errors_never_reach_logs_or_responses(
    case: str, caplog: pytest.LogCaptureFixture
) -> None:
    app = create_app()
    app.get("/v1/items/{item_id}")(lambda item_id: CASES[case]())
    caplog.set_level(logging.DEBUG)

    response = TestClient(app, raise_server_exceptions=False).get("/v1/items/42")

    assert response.status_code in (500, 503)
    assert response.headers["content-type"] == "application/problem+json"
    assert set(response.json()) <= {"type", "title", "status", "detail"}  # fixed texts only
    assert SENTINEL not in response.text

    pebble = [r for r in caplog.records if r.name.startswith("pebble")]
    assert pebble, "the error must still be logged"
    assert all(r.exc_info is None and r.exc_text is None for r in pebble)
    text = _logged(caplog)
    assert SENTINEL not in text
    assert "INSERT" not in text and "DETAIL" not in text and "Traceback" not in text
    # Useful diagnostics remain: the route template (not the raw path) and the class.
    ours = " | ".join(r.getMessage() for r in pebble)
    assert "GET /v1/items/{item_id}" in ours
    assert "/v1/items/42" not in ours
    assert "SQLSTATE" in ours


def test_sqlstate_and_class_are_logged_for_a_database_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app()
    app.get("/x")(CASES["dbapi-error"])
    caplog.set_level(logging.DEBUG)
    TestClient(app, raise_server_exceptions=False).get("/x")
    assert "FakePsycopgError (SQLSTATE 23505)" in _logged(caplog)


def test_positive_control_ordinary_application_errors_keep_their_traceback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Logging is not suppressed: a non-database bug is still logged with its traceback."""
    app = create_app()
    app.get("/bug")(_raise(KeyError("missing-key")))
    caplog.set_level(logging.DEBUG)
    response = TestClient(app, raise_server_exceptions=False).get("/bug")
    assert response.status_code == 500
    assert "missing-key" not in response.text
    records = [r for r in caplog.records if r.name == "pebble.errors"]
    assert len(records) == 1 and records[0].exc_info is not None
    assert "Traceback" in _logged(caplog) and "missing-key" in _logged(caplog)


def test_a_failed_rollback_is_logged_without_its_database_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class FailingSession:
        def rollback(self) -> None:
            raise OperationalError(SQL, {"email": SENTINEL}, psycopg.OperationalError(SERVER_TEXT))

    caplog.set_level(logging.DEBUG)
    _rollback_quietly(FailingSession())  # type: ignore[arg-type]
    [record] = caplog.records
    assert record.exc_info is None
    text = _logged(caplog)
    assert SENTINEL not in text and "Traceback" not in text
    assert "OperationalError" in text


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (_unique_violation(), "FakePsycopgError (SQLSTATE 23505)"),
        (FakePsycopgError(SERVER_TEXT), "FakePsycopgError (SQLSTATE 23505)"),
        (StatementError("m", SQL, None, ValueError()), "StatementError (SQLSTATE -)"),
        (ValueError("plain"), None),
    ],
)
def test_database_error_summary(error: BaseException, expected: Any) -> None:
    assert database_error_summary(error) == expected
