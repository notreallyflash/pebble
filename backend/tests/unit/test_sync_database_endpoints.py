"""Endpoints that use the synchronous request session must be plain ``def`` (decision O10)."""

from __future__ import annotations

from typing import Annotated

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.session import (
    AsyncDatabaseEndpointError,
    DbSession,
    assert_sync_database_endpoints,
    async_database_endpoints,
)
from app.main import create_app

# Module level, so FastAPI can resolve these names in the (postponed) annotations below.


def sync_dependency(session: DbSession) -> Session:
    return session


async def async_dependency(session: DbSession) -> Session:
    return session


class Repository:
    async def __call__(self, session: DbSession) -> Session:
        return session


def _dependency_calls(app: FastAPI, path: str) -> list[object]:
    """Prove FastAPI really wired the dependency (not a query parameter by mistake)."""
    from fastapi.routing import iter_route_contexts

    calls: list[object] = []

    def walk(dependant: object) -> None:
        calls.append(getattr(dependant, "call", None))
        for sub in getattr(dependant, "dependencies", []):
            walk(sub)

    for context in iter_route_contexts(app.routes):
        if context.path == path:
            walk(context.dependant)
    return calls


def test_the_application_as_shipped_has_no_async_database_endpoint() -> None:
    app = create_app()
    assert async_database_endpoints(app) == []
    assert_sync_database_endpoints(app)


def test_positive_control_a_sync_database_endpoint_is_valid() -> None:
    app = create_app()

    @app.get("/things")
    def things(session: DbSession) -> list[int]:
        return []

    @app.get("/via-dependency")
    def via(session: Annotated[Session, Depends(sync_dependency)]) -> list[int]:
        return []

    assert sync_dependency in _dependency_calls(app, "/via-dependency")

    @app.get("/async-without-database")
    async def no_database() -> dict[str, str]:
        return {"ok": "yes"}

    assert async_database_endpoints(app) == []


def test_an_async_endpoint_using_the_session_is_reported() -> None:
    app = create_app()

    @app.get("/bad")
    async def bad(session: DbSession) -> list[int]:
        return []

    assert async_database_endpoints(app) == [
        "GET /bad: test_an_async_endpoint_using_the_session_is_reported.<locals>.bad"
    ]
    with pytest.raises(AsyncDatabaseEndpointError, match="must be plain 'def'"):
        assert_sync_database_endpoints(app)


def test_an_async_dependency_using_the_session_is_reported_even_under_a_sync_endpoint() -> None:
    app = create_app()

    @app.get("/indirect")
    def indirect(session: Annotated[Session, Depends(async_dependency)]) -> list[int]:
        return []

    assert async_dependency in _dependency_calls(app, "/indirect")

    offenders = async_database_endpoints(app)
    assert len(offenders) == 1
    assert offenders[0].startswith("GET /indirect: ")
    assert offenders[0].endswith("async_dependency")


def test_async_callable_class_dependencies_and_included_routers_are_checked() -> None:
    router = APIRouter(prefix="/v1")

    @router.post("/items")
    def create(session: Annotated[Session, Depends(Repository())]) -> list[int]:
        return []

    @router.get("/items")
    async def listing(session: DbSession) -> list[int]:
        return []

    app = create_app()
    app.include_router(router)
    offenders = async_database_endpoints(app)
    assert len(offenders) == 2
    assert any(o.startswith("GET /v1/items: ") and o.endswith("listing") for o in offenders)
    assert any(o.startswith("POST /v1/items: ") for o in offenders)


def test_startup_is_refused_before_settings_or_database_are_touched() -> None:
    """No PEBBLE_* variables are set (unit conftest): reaching settings would fail differently."""
    app: FastAPI = create_app()

    @app.get("/bad")
    async def bad(session: DbSession) -> list[int]:
        return []

    with pytest.raises(AsyncDatabaseEndpointError), TestClient(app):
        pass
