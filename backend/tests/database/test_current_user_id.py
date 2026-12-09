"""app.current_user_id() (transition record §5.5).

Behaviour is exercised as the real pebble_backend login through PgBouncer; definition
properties are read from the catalog as pebble_owner.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DataError

USER_A = uuid.UUID("0b6f8a52-3c1e-4b8e-9f43-0d6a2f1c9e01")


def test_definition_has_the_approved_properties(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT pg_catalog.pg_get_userbyid(p.proowner) AS owner,"
                " l.lanname AS language, p.prosecdef AS security_definer,"
                " p.provolatile AS volatility, p.proconfig AS config,"
                " p.prorettype::pg_catalog.regtype::text AS returns, p.pronargs AS nargs,"
                " p.prosrc AS body"
                " FROM pg_catalog.pg_proc AS p"
                " JOIN pg_catalog.pg_language AS l ON l.oid = p.prolang"
                " WHERE p.oid = CAST('app.current_user_id()' AS pg_catalog.regprocedure)"
            )
        ).one()
    assert row.owner == "pebble_owner"
    assert row.language == "sql"
    assert row.security_definer is False  # SECURITY INVOKER
    assert row.volatility == "s"  # STABLE
    assert row.config == ['search_path=""']  # fixed, empty search_path
    assert row.returns == "uuid"
    assert row.nargs == 0
    body = " ".join(row.body.split())
    assert "pg_catalog.current_setting('pebble.user_id', true)" in body
    assert "NULLIF(" in body
    assert "pg_catalog.nullif" not in body.lower()  # NULLIF is SQL syntax


def test_execute_privilege_is_runtime_only(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        grantees = (
            conn.execute(
                text(
                    "SELECT CASE a.grantee WHEN 0 THEN 'PUBLIC'"
                    " ELSE pg_catalog.pg_get_userbyid(a.grantee) END"
                    " FROM pg_catalog.pg_proc AS p, pg_catalog.aclexplode(p.proacl) AS a"
                    " WHERE p.oid = CAST('app.current_user_id()' AS pg_catalog.regprocedure)"
                    "   AND a.privilege_type = 'EXECUTE'"
                )
            )
            .scalars()
            .all()
        )
    assert sorted(grantees) == ["pebble_backend", "pebble_owner"]


def test_absent_setting_returns_null(runtime_engine: Engine) -> None:
    with runtime_engine.connect() as conn:
        assert conn.execute(text("SELECT app.current_user_id()")).scalar_one() is None


def test_empty_setting_returns_null(runtime_engine: Engine) -> None:
    with runtime_engine.connect() as conn:
        conn.execute(text("SELECT pg_catalog.set_config('pebble.user_id', '', true)"))
        assert conn.execute(text("SELECT app.current_user_id()")).scalar_one() is None


def test_valid_uuid_is_returned(runtime_engine: Engine) -> None:
    with runtime_engine.connect() as conn:
        conn.execute(
            text("SELECT pg_catalog.set_config('pebble.user_id', :uid, true)"),
            {"uid": str(USER_A)},
        )
        assert conn.execute(text("SELECT app.current_user_id()")).scalar_one() == USER_A


@pytest.mark.parametrize("bad", ["not-a-uuid", "0b6f8a52", "' OR true --", " "])
def test_malformed_uuid_fails_closed(runtime_engine: Engine, bad: str) -> None:
    with runtime_engine.connect() as conn:
        conn.execute(
            text("SELECT pg_catalog.set_config('pebble.user_id', :uid, true)"), {"uid": bad}
        )
        with pytest.raises(DataError) as excinfo:
            conn.execute(text("SELECT app.current_user_id()"))
        assert getattr(excinfo.value.orig, "sqlstate", None) == "22P02"
        conn.rollback()
        # The failed transaction left no identity behind.
        assert conn.execute(text("SELECT app.current_user_id()")).scalar_one() is None
