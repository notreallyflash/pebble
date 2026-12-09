"""Problem details (RFC 9457), liveness, and the application lifecycle (no database)."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app import main
from app.api import health
from app.db.role_guard import RoleGuardError
from app.errors import PROBLEM_MEDIA_TYPE, Problem
from app.main import create_app
from app.money import Amount

SENTINEL = "submitted-secret-value-never-echoed-31337"


class FakeOrig(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(f"server text with {SENTINEL}")
        self.sqlstate = sqlstate


class Body(BaseModel):
    name: str = Field(max_length=5)
    amount: Amount


def client() -> TestClient:
    app = create_app()

    @app.post("/items")
    def items(body: Body) -> dict[str, str]:
        return {"name": body.name}

    @app.get("/http-error")
    def http_error() -> None:
        raise HTTPException(status_code=403, detail=f"internal {SENTINEL}", headers={"X-A": "1"})

    @app.get("/problem-money")
    def problem_money() -> None:
        raise Problem(
            409,
            "balance-conflict",
            "Conflict",
            extensions={"available": Decimal("12.3400"), "nested": [{"amount": Decimal("1E+2")}]},
        )

    @app.get("/db/{sqlstate}")
    def db_error(sqlstate: str) -> None:
        raise OperationalError(f"SELECT '{SENTINEL}'", {"p": SENTINEL}, FakeOrig(sqlstate))

    @app.get("/pool-timeout")
    def pool_timeout() -> None:
        raise PoolTimeoutError(f"QueuePool limit reached {SENTINEL}")

    @app.get("/crash")
    def crash() -> None:
        raise RuntimeError(f"traceback detail {SENTINEL}")

    return TestClient(app, raise_server_exceptions=False)


def assert_problem(response: Any, status: int, slug: str) -> dict[str, Any]:
    assert response.status_code == status
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    body: dict[str, Any] = response.json()
    assert body["type"] == f"urn:pebble:problem:{slug}"
    assert body["status"] == status
    assert isinstance(body["title"], str)
    assert "instance" not in body
    assert SENTINEL not in response.text
    return body


def test_unknown_route_is_a_404_problem_that_does_not_reflect_the_path() -> None:
    response = client().get(f"/v1/invitations/{SENTINEL}")
    assert_problem(response, 404, "not-found")


def test_405_preserves_the_allow_header() -> None:
    response = client().delete("/health")
    assert_problem(response, 405, "method-not-allowed")
    assert response.headers["allow"] == "GET"


def test_validation_errors_never_echo_submitted_values() -> None:
    response = client().post("/items", json={"name": SENTINEL, "amount": 1.5})
    body = assert_problem(response, 422, "validation-error")
    locations = sorted(tuple(error["location"]) for error in body["errors"])
    assert locations == [("body", "amount"), ("body", "name")]
    assert all(set(error) == {"location", "message"} for error in body["errors"])
    assert "1.5" not in response.text


def test_malformed_json_is_a_validation_problem_without_the_input() -> None:
    response = client().post(
        "/items", content=f'{{"name": "{SENTINEL}", ', headers={"content-type": "application/json"}
    )
    assert_problem(response, 422, "validation-error")


def test_http_exception_detail_is_not_echoed_but_headers_are_kept() -> None:
    response = client().get("/http-error")
    body = assert_problem(response, 403, "forbidden")
    assert "detail" not in body
    assert response.headers["x-a"] == "1"


def test_money_in_problem_extensions_is_a_decimal_string() -> None:
    body = assert_problem(client().get("/problem-money"), 409, "balance-conflict")
    assert body["available"] == "12.34"
    assert body["nested"] == [{"amount": "100"}]
    assert isinstance(body["available"], str)


@pytest.mark.parametrize("sqlstate", ["57014", "55P03"])
def test_statement_and_lock_timeouts_are_safe_503_problems(sqlstate: str) -> None:
    assert_problem(client().get(f"/db/{sqlstate}"), 503, "database-timeout")


@pytest.mark.parametrize("sqlstate", ["23505", "08006", "42501"])
def test_other_database_errors_are_bare_500_problems(sqlstate: str) -> None:
    body = assert_problem(client().get(f"/db/{sqlstate}"), 500, "internal-error")
    assert set(body) == {"type", "title", "status"}


def test_pool_checkout_timeout_is_a_safe_503_problem() -> None:
    assert_problem(client().get("/pool-timeout"), 503, "database-busy")


def test_unhandled_error_is_a_bare_500_problem() -> None:
    body = assert_problem(client().get("/crash"), 500, "internal-error")
    assert body == {
        "type": "urn:pebble:problem:internal-error",
        "title": "Internal server error",
        "status": 500,
    }


def test_problem_extensions_refuse_floats_and_reserved_members() -> None:
    with pytest.raises(TypeError, match="floats"):
        Problem(409, "x", "X", extensions={"amount": 1.5})
    with pytest.raises(TypeError, match="floats"):
        Problem(409, "x", "X", extensions={"nested": [{"amount": 0.1}]})
    with pytest.raises(ValueError, match="override"):
        Problem(409, "x", "X", extensions={"status": 200})
    with pytest.raises(TypeError, match="cannot contain"):
        Problem(409, "x", "X", extensions={"raw": object()})
    problem = Problem(409, "x", "X", extensions={"id": UUID(int=1), "ok": True, "n": 3})
    assert problem.body()["id"] == "00000000-0000-0000-0000-000000000001"


# --------------------------------------------------------------------------- health


class ExplodingFactory:
    def __call__(self) -> None:
        raise AssertionError("/health must never open a database session")


def test_health_is_liveness_only_and_needs_no_database() -> None:
    app = create_app()
    app.state.session_factory = ExplodingFactory()
    app.state.engine = None
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["content-type"] == "application/json"


def test_health_route_declares_no_dependencies() -> None:
    (route,) = health.router.routes
    assert route.path == "/health"  # type: ignore[attr-defined]
    assert route.dependant.dependencies == []  # type: ignore[attr-defined]
    assert route.dependant.query_params == []  # type: ignore[attr-defined]


# ------------------------------------------------------------------------ lifecycle


def test_create_app_needs_no_environment_secrets_or_database() -> None:
    app = create_app()
    assert app.state.engine is None
    assert app.state.session_factory is None
    schema = app.openapi()
    assert "/health" in schema["paths"]


def test_startup_without_a_runtime_url_is_refused() -> None:
    with pytest.raises(ValidationError, match="database_url"), TestClient(create_app()):
        pass


class FakeEngine:
    def __init__(self) -> None:
        self.disposed = 0

    def dispose(self) -> None:
        self.disposed += 1


def _settings() -> Any:
    from pydantic import SecretStr

    from app.config import Settings

    return Settings(
        database_url=SecretStr("postgresql+psycopg://pebble_backend:pw@127.0.0.1:56433/pebble")
    )


def test_startup_is_refused_when_the_role_guard_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = FakeEngine()
    monkeypatch.setattr(main, "engine_from_settings", lambda _s: engine)

    def failing_guard(_engine: Any) -> None:
        raise RoleGuardError(["attribute rolbypassrls: expected False, found True"])

    monkeypatch.setattr(main, "check_runtime_role", failing_guard)
    app = create_app(_settings())
    with pytest.raises(RoleGuardError, match="rolbypassrls"), TestClient(app):
        pass
    assert engine.disposed == 1
    assert app.state.engine is None
    assert app.state.session_factory is None


def test_successful_startup_publishes_state_and_shutdown_disposes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = FakeEngine()
    guarded: list[Any] = []
    monkeypatch.setattr(main, "engine_from_settings", lambda _s: engine)
    monkeypatch.setattr(main, "check_runtime_role", guarded.append)
    app = create_app(_settings())
    with TestClient(app):
        assert guarded == [engine]
        assert id(app.state.engine) == id(engine)
        assert app.state.session_factory is not None
        assert engine.disposed == 0
    assert engine.disposed == 1
    assert app.state.engine is None
    assert app.state.session_factory is None


@pytest.mark.parametrize("sqlstate", ["23505", "57014"])
def test_database_errors_are_logged_without_sql_values_or_server_text(
    sqlstate: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    client().get(f"/db/{sqlstate}")
    assert caplog.records
    logged = "\n".join(
        record.getMessage() + str(record.exc_info) + str(record.exc_text)
        for record in caplog.records
    )
    assert sqlstate in logged
    assert "/db/{sqlstate}" in logged  # the route template, not the raw path
    assert SENTINEL not in logged
    assert "SELECT" not in logged
    assert all(record.exc_info is None for record in caplog.records)
