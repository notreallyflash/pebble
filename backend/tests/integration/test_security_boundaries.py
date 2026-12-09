"""Security boundaries of the running application against the real local stack.

Every statement here is read-only or is refused by PostgreSQL; nothing persists. RLS on
application tables is NOT tested in T2: there are no application tables yet. Policy tests
start with the M4 identity and space foundation.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import URL, Engine, make_url, text

from app.config import load_settings
from app.db.session import DbSession
from app.main import create_app


def test_the_test_process_never_inherits_the_migration_owner_url() -> None:
    """db:check exports it for Alembic in the runner; the runner drops it for pytest.

    The test process does hold the owner URL once, as ``PEBBLE_TEST_OWNER_URL`` for the owner
    fixtures (catalog checks, LISTEN). Application code never reads that name (a unit
    security regression enforces it), and its password appears in no other variable.
    """
    assert "PEBBLE_MIGRATION_DATABASE_URL" not in os.environ
    owner_password = make_url(os.environ["PEBBLE_TEST_OWNER_URL"]).password
    assert owner_password
    holders = sorted(name for name, value in os.environ.items() if owner_password in value)
    assert holders == ["PEBBLE_TEST_OWNER_URL"]


def test_application_settings_from_the_real_environment_hold_only_the_runtime_url(
    owner_url: URL,
) -> None:
    settings = load_settings()
    url = make_url(settings.database_url.get_secret_value())
    assert (url.drivername, url.username, url.port) == (
        "postgresql+psycopg",
        "pebble_backend",
        56433,
    )
    assert url.password != owner_url.password
    dumped = repr(settings) + str(settings.model_dump(mode="json"))
    assert str(owner_url.password) not in dumped
    assert str(url.password) not in dumped


def _app() -> FastAPI:
    app = create_app(load_settings())

    @app.get("/_probe/run/{case}")
    def run(case: str, session: DbSession) -> dict[str, str]:
        statements = {
            "migration-table": "SELECT version_num FROM pebble_migrations.alembic_version",
            "set-role": "SET LOCAL ROLE pebble_owner",
            "create-temp": "CREATE TEMPORARY TABLE t2_probe (id integer)",
            "create-table": "CREATE TABLE app.t2_probe (id integer)",
            "auth-schema-object": "CREATE FUNCTION app_auth.t2_probe() RETURNS int"
            " LANGUAGE sql AS 'SELECT 1'",
        }
        session.execute(text(statements[case]))
        return {"case": case}

    return app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(_app(), raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.mark.parametrize(
    "case", ["migration-table", "set-role", "create-temp", "create-table", "auth-schema-object"]
)
def test_privileged_statements_fail_as_bare_problems_without_database_details(
    client: TestClient, case: str
) -> None:
    response = client.get(f"/_probe/run/{case}")
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "urn:pebble:problem:internal-error",
        "title": "Internal server error",
        "status": 500,
    }
    for leaked in ("permission denied", "pebble_", "alembic", "42501", "SELECT", "CREATE"):
        assert leaked not in response.text


def test_refused_statements_left_nothing_behind(owner_engine: Engine) -> None:
    """No relation or function named by a probe exists anywhere, temporary schemas included."""
    with owner_engine.connect() as conn:
        relations = conn.execute(
            text("SELECT count(*) FROM pg_catalog.pg_class WHERE relname = 't2_probe'")
        ).scalar_one()
        functions = conn.execute(
            text("SELECT count(*) FROM pg_catalog.pg_proc WHERE proname = 't2_probe'")
        ).scalar_one()
        conn.rollback()
    assert (relations, functions) == (0, 0)


def test_the_pool_is_healthy_after_refused_statements(client: TestClient) -> None:
    for case in ("set-role", "create-temp"):
        assert client.get(f"/_probe/run/{case}").status_code == 500
    assert client.get("/health").status_code == 200
    # A refused SET ROLE left no role change behind on the pooled connection.
    app: FastAPI = client.app  # type: ignore[assignment]

    @app.get("/_probe/whoami")
    def whoami(session: DbSession) -> dict[str, str]:
        row = session.execute(text("SELECT current_user, session_user")).one()
        return {"current_user": row[0], "session_user": row[1]}

    for _ in range(4):
        assert client.get("/_probe/whoami").json() == {
            "current_user": "pebble_backend",
            "session_user": "pebble_backend",
        }
