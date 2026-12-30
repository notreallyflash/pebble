"""Startup role guard and runtime engine against the real local stack (read-only)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import URL, Engine, text

from app.config import Settings
from app.db.engine import UnsafeConnectionError, create_runtime_engine, engine_from_settings
from app.db.role_guard import (
    EXPECTED_ROLE_SETTINGS,
    RoleGuardError,
    check_runtime_role,
    collect_role_facts,
    evaluate_role_facts,
)
from app.main import create_app


def test_the_real_runtime_login_through_pgbouncer_passes_the_guard(settings: Settings) -> None:
    engine = engine_from_settings(settings)
    try:
        facts = check_runtime_role(engine)
    finally:
        engine.dispose()
    assert (facts.current_user, facts.session_user) == ("pebble_backend", "pebble_backend")
    assert facts.memberships == ()
    assert facts.reachable_roles == ()
    assert facts.owned_objects == ()
    assert facts.schemas_with_create == ()
    assert facts.schema_usage == {"app": True, "app_auth": True, "pebble_migrations": False}
    assert facts.database_privileges == {"connect": True, "create": False, "temporary": False}
    assert facts.role_settings == tuple(
        sorted(f"{k}={v}" for k, v in EXPECTED_ROLE_SETTINGS.items())
    )


def test_guard_leaves_no_open_transaction_or_session_state(
    settings: Settings, pgbouncer_address: str
) -> None:
    engine = engine_from_settings(settings)
    try:
        check_runtime_role(engine)
        # The guard returned its connection (rolled back) to the pool.
        assert engine.pool.checkedout() == 0  # type: ignore[attr-defined]
        assert engine.pool.checkedin() == 1  # type: ignore[attr-defined]
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT pg_catalog.current_setting('pebble.user_id', true),"
                    " pg_catalog.host(pg_catalog.inet_client_addr())"
                )
            ).one()
            conn.rollback()
    finally:
        engine.dispose()
    assert row[0] in (None, "")
    assert row[1] == pgbouncer_address  # the runtime path really is the pooler


def test_the_owner_login_fails_the_runtime_guard_on_identity_and_ownership(
    owner_engine: Engine,
) -> None:
    with owner_engine.connect() as conn:
        try:
            facts = collect_role_facts(conn)
        finally:
            conn.rollback()
    failures = "\n".join(evaluate_role_facts(facts))
    assert "identity: current_user='pebble_owner'" in failures
    assert "ownership must be none" in failures
    assert "schema app" in facts.owned_objects  # the message shortens a long list
    assert "schema privilege CREATE" in failures
    assert "USAGE on pebble_migrations: must not be held" in failures
    assert "role settings" in failures

    with pytest.raises(RoleGuardError, match="refusing to start"):
        check_runtime_role(owner_engine)


def test_runtime_engine_refuses_a_connection_that_is_not_pebble_backend(
    owner_url: URL,
) -> None:
    """Settings would refuse this URL; the engine's own connect check is a second barrier."""
    engine = create_runtime_engine(
        owner_url.render_as_string(hide_password=False),
        pool_size=1,
        pool_timeout=5,
        connect_timeout=10,
    )
    try:
        with pytest.raises(UnsafeConnectionError, match="current_user='pebble_owner'"):
            engine.connect()
        assert engine.pool.checkedout() == 0  # type: ignore[attr-defined]
    finally:
        engine.dispose()


def test_application_starts_with_the_real_runtime_role_and_disposes_on_shutdown(
    settings: Settings,
) -> None:
    app = create_app(settings)
    with TestClient(app) as client:
        engine = app.state.engine
        assert engine is not None
        assert client.get("/health").status_code == 200
    assert app.state.engine is None
    assert engine.pool.checkedin() == 0
