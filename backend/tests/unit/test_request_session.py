"""Per-request session lifecycle, commit timing and identity binding (no database).

The session is a real SQLAlchemy ``Session`` without a bind; it records begin, commit,
rollback and close, and can be told to fail at commit. FastAPI 0.166's ``scope="function"``
dependency is exercised end to end through the real application and exception handlers.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator
from typing import Any
from uuid import UUID

import fastapi
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, field_serializer
from sqlalchemy import create_engine, text
from sqlalchemy.exc import InvalidRequestError, OperationalError
from sqlalchemy.orm import Session

from app.db.identity import VerifiedIdentity, bind_identity, get_verified_identity
from app.db.session import DbSession, create_session_factory, request_session
from app.errors import PROBLEM_MEDIA_TYPE, Problem
from app.main import create_app

USER = UUID("6f1b3a52-9c1e-4a4e-9a7d-2f8c0e5d1b11")


class FakeOrig(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__("server message with internal detail")
        self.sqlstate = sqlstate


class RecordingSession(Session):
    def __init__(self, log: list[str], commit_error: BaseException | None) -> None:
        super().__init__(expire_on_commit=False, autobegin=False)
        self._log = log
        self._commit_error = commit_error

    def begin(self, nested: bool = False) -> Any:
        self._log.append("begin")
        return super().begin(nested=nested)

    def commit(self) -> None:
        self._log.append("commit")
        if self._commit_error is not None:
            raise self._commit_error
        super().commit()

    def rollback(self) -> None:
        self._log.append("rollback")
        super().rollback()

    def close(self) -> None:
        self._log.append("close")
        super().close()


class Factory:
    def __init__(self, commit_error: BaseException | None = None) -> None:
        self.log: list[str] = []
        self.sessions: list[RecordingSession] = []
        self.commit_error = commit_error

    def __call__(self) -> RecordingSession:
        session = RecordingSession(self.log, self.commit_error)
        self.sessions.append(session)
        return session


class Item(BaseModel):
    name: str

    @field_serializer("name")
    def _record(self, value: str) -> str:
        SERIALIZED.append("serialize")
        return value


SERIALIZED: list[str] = []


def build(factory: Factory) -> TestClient:
    app = create_app()
    app.state.session_factory = factory

    @app.get("/ok", response_model=Item)
    def ok(session: DbSession) -> Item:
        assert session.in_transaction()
        factory.log.append("endpoint")
        return Item(name="ok")

    @app.get("/serialized", response_model=Item)
    def serialized(session: DbSession) -> Item:
        factory.log.append("endpoint")
        return Item(name="x")

    @app.get("/problem")
    def problem(session: DbSession) -> None:
        raise Problem(409, "conflict", "Conflict")

    @app.get("/crash")
    def crash(session: DbSession) -> None:
        raise RuntimeError("internal detail: password=hunter2")

    @app.get("/bad-response", response_model=Item)
    def bad_response(session: DbSession) -> Any:
        return {"unexpected": "shape"}  # response validation fails after the endpoint

    @app.get("/no-session")
    def no_session() -> dict[str, str]:
        return {"status": "fine"}

    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def _reset_serialized() -> Iterator[None]:
    SERIALIZED.clear()
    yield
    SERIALIZED.clear()


def test_success_commits_once_after_the_endpoint_and_closes() -> None:
    factory = Factory()
    response = build(factory).get("/ok")
    assert response.status_code == 200
    assert factory.log == ["begin", "endpoint", "commit", "close"]


def test_serialisation_happens_before_commit_is_attempted() -> None:
    log: list[str] = []
    factory = Factory()
    factory.log = log

    original = RecordingSession.commit

    def commit_marker(self: RecordingSession) -> None:
        log.append(f"commit-after:{','.join(SERIALIZED)}")
        original(self)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(RecordingSession, "commit", commit_marker)
        assert build(factory).get("/serialized").status_code == 200
    assert "commit-after:serialize" in log


def test_raised_problem_rolls_back_and_never_commits() -> None:
    factory = Factory()
    response = build(factory).get("/problem")
    assert response.status_code == 409
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    assert "commit" not in factory.log
    assert factory.log == ["begin", "rollback", "close"]


def test_unhandled_exception_rolls_back_and_hides_internals() -> None:
    factory = Factory()
    response = build(factory).get("/crash")
    assert response.status_code == 500
    assert response.json() == {
        "type": "urn:pebble:problem:internal-error",
        "title": "Internal server error",
        "status": 500,
    }
    assert "hunter2" not in response.text
    assert factory.log == ["begin", "rollback", "close"]


def test_response_validation_failure_rolls_back_and_never_commits() -> None:
    factory = Factory()
    response = build(factory).get("/bad-response")
    assert response.status_code == 500
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    assert "commit" not in factory.log
    assert factory.log[-2:] == ["rollback", "close"]


@pytest.mark.parametrize(
    ("error", "status", "slug"),
    [
        (RuntimeError("commit failed"), 500, "internal-error"),
        (OperationalError("COMMIT", {}, FakeOrig("08006")), 500, "internal-error"),
        (OperationalError("COMMIT", {}, FakeOrig("40001")), 500, "internal-error"),
        (OperationalError("COMMIT", {}, FakeOrig("57014")), 503, "database-timeout"),
    ],
)
def test_a_failed_commit_never_produces_a_successful_response(
    error: BaseException, status: int, slug: str
) -> None:
    factory = Factory(commit_error=error)
    response = build(factory).get("/ok")
    assert response.status_code == status
    assert not 200 <= response.status_code < 300
    assert response.json()["type"] == f"urn:pebble:problem:{slug}"
    assert "internal detail" not in response.text
    assert factory.log == ["begin", "endpoint", "commit", "rollback", "close"]


def test_requests_without_a_session_never_touch_the_factory() -> None:
    factory = Factory()
    assert build(factory).get("/no-session").status_code == 200
    assert factory.log == []


def test_missing_lifespan_state_is_a_safe_500() -> None:
    app = create_app()

    @app.get("/needs-db")
    def needs_db(session: DbSession) -> None:
        return None

    response = TestClient(app, raise_server_exceptions=False).get("/needs-db")
    assert response.status_code == 500
    assert response.json()["type"] == "urn:pebble:problem:internal-error"


def test_session_dependency_uses_function_scope_in_the_installed_fastapi() -> None:
    assert fastapi.__version__.startswith("0.166.")
    metadata = DbSession.__metadata__[0]  # type: ignore[attr-defined]
    assert metadata.dependency is request_session
    assert metadata.scope == "function"


def test_sessions_are_configured_against_reloads_outside_the_transaction() -> None:
    # Bound to an engine that is never connected: the autobegin refusal comes first.
    engine = create_engine("postgresql+psycopg://pebble_backend@127.0.0.1:9/none")
    factory = create_session_factory(engine)
    session = factory()
    assert session.expire_on_commit is False
    assert session.autoflush is True
    session.begin()
    session.commit()
    with pytest.raises(InvalidRequestError, match=r"[Aa]utobegin"):
        session.execute(text("SELECT 1"))
    session.close()


# --------------------------------------------------------------------------- identity


class FakeConnection:
    def __init__(self) -> None:
        self.statements: list[tuple[str, dict[str, Any]]] = []

    def execute(self, statement: Any, params: dict[str, Any]) -> None:
        self.statements.append((str(statement), params))


def _fire_after_begin(session: Session) -> FakeConnection:
    connection = FakeConnection()
    session.dispatch.after_begin(session, None, connection)
    return connection


def test_verified_identity_is_set_transaction_locally_on_begin() -> None:
    session = Session()
    bind_identity(session, VerifiedIdentity(USER))
    connection = _fire_after_begin(session)
    assert connection.statements == [
        (
            "SELECT pg_catalog.set_config('pebble.user_id', :user_id, true)",
            {"user_id": str(USER)},
        )
    ]


def test_no_identity_sets_nothing() -> None:
    session = Session()
    bind_identity(session, None)
    assert _fire_after_begin(session).statements == []


def test_identity_is_bound_per_session_never_to_the_factory() -> None:
    factory = create_session_factory(None)  # type: ignore[arg-type]
    first, second = factory(), factory()
    bind_identity(first, VerifiedIdentity(USER))
    assert len(_fire_after_begin(first).statements) == 1
    assert _fire_after_begin(second).statements == []


@pytest.mark.parametrize("bad", [str(USER), USER.int, {"user_id": str(USER)}])
def test_only_a_typed_verified_identity_is_accepted(bad: Any) -> None:
    with pytest.raises(TypeError):
        bind_identity(Session(), bad)


@pytest.mark.parametrize("bad", [str(USER), None, 42])
def test_verified_identity_requires_a_uuid(bad: Any) -> None:
    with pytest.raises(TypeError):
        VerifiedIdentity(bad)


def test_t2_has_no_authentication_so_identity_is_none() -> None:
    assert get_verified_identity() is None
    # It reads nothing from the request: no header, cookie, query or body can supply a user.
    assert inspect.signature(get_verified_identity).parameters == {}


def test_identity_reaches_the_request_session_only_through_the_dependency() -> None:
    factory = Factory()
    client = build(factory)
    app: FastAPI = client.app  # type: ignore[assignment]
    seen: list[Callable[..., Any]] = []

    @app.get("/who")
    def who(session: DbSession) -> dict[str, int]:
        seen.append(session.dispatch.after_begin)
        return {"listeners": len(session.dispatch.after_begin)}

    # A user ID in headers or the query string is ignored: identity stays absent.
    response = client.get("/who", headers={"X-User-Id": str(USER)}, params={"user_id": str(USER)})
    assert response.json() == {"listeners": 0}

    app.dependency_overrides[get_verified_identity] = lambda: VerifiedIdentity(USER)
    assert client.get("/who").json() == {"listeners": 1}
    app.dependency_overrides.clear()
    # The next request gets a fresh session with no identity listener.
    assert client.get("/who").json() == {"listeners": 0}
