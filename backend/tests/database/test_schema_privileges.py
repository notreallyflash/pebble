"""Schemas, the public schema, citext and the runtime role's effective access."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError

OWNER = "pebble_owner"
RUNTIME = "pebble_backend"
APP_SCHEMAS = ("app", "app_auth", "pebble_migrations")


def _sqlstate(exc: BaseException) -> str | None:
    return getattr(getattr(exc, "orig", None), "sqlstate", None)


def test_application_schemas_are_owned_by_pebble_owner(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        owners = {
            name: owner
            for name, owner in conn.execute(
                text(
                    "SELECT nspname, pg_catalog.pg_get_userbyid(nspowner)"
                    " FROM pg_catalog.pg_namespace WHERE nspname = ANY(:names)"
                ),
                {"names": list(APP_SCHEMAS)},
            ).tuples()
        }
    assert owners == dict.fromkeys(APP_SCHEMAS, OWNER)


@pytest.mark.parametrize("schema", APP_SCHEMAS)
def test_public_has_no_privileges_on_application_schemas(owner_engine: Engine, schema: str) -> None:
    with owner_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT n.nspacl IS NOT NULL,"
                " EXISTS (SELECT FROM pg_catalog.aclexplode(n.nspacl) AS a WHERE a.grantee = 0)"
                " FROM pg_catalog.pg_namespace AS n WHERE n.nspname = :schema"
            ),
            {"schema": schema},
        ).one()
    assert tuple(row) == (True, False)


@pytest.mark.parametrize(
    ("schema", "usage"),
    [("app", True), ("app_auth", True), ("pebble_migrations", False), ("public", True)],
)
def test_runtime_schema_privileges(owner_engine: Engine, schema: str, usage: bool) -> None:
    with owner_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT pg_catalog.has_schema_privilege(:role, :schema, 'USAGE'),"
                " pg_catalog.has_schema_privilege(:role, :schema, 'CREATE')"
            ),
            {"role": RUNTIME, "schema": schema},
        ).one()
    assert tuple(row) == (usage, False)


def test_runtime_role_has_create_on_no_schema_at_all(owner_engine: Engine) -> None:
    """§5.1 guard table: has_schema_privilege(..., 'CREATE') is false for EVERY schema."""
    with owner_engine.connect() as conn:
        creatable = (
            conn.execute(
                text(
                    "SELECT n.nspname FROM pg_catalog.pg_namespace AS n"
                    " WHERE pg_catalog.has_schema_privilege(:role, n.oid, 'CREATE')"
                ),
                {"role": RUNTIME},
            )
            .scalars()
            .all()
        )
        schema_count = conn.execute(
            text("SELECT count(*) FROM pg_catalog.pg_namespace")
        ).scalar_one()
    assert creatable == []
    assert schema_count >= 7  # pg_catalog, information_schema, public, app, app_auth, ...


def test_owner_has_no_create_on_public(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT pg_catalog.has_schema_privilege(:role, 'public', 'CREATE')"),
                {"role": OWNER},
            ).scalar_one()
            is False
        )


def test_public_has_no_create_on_public_schema(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT n.nspacl IS NOT NULL,"
                " EXISTS (SELECT FROM pg_catalog.aclexplode(n.nspacl) AS a"
                "         WHERE a.grantee = 0 AND a.privilege_type = 'CREATE')"
                " FROM pg_catalog.pg_namespace AS n WHERE n.nspname = 'public'"
            )
        ).one()
    assert tuple(row) == (True, False)


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE app.t1_probe (id integer)",
        "CREATE TABLE app_auth.t1_probe (id integer)",
        "CREATE TABLE public.t1_probe (id integer)",
        "CREATE TABLE pebble_migrations.t1_probe (id integer)",
        "CREATE FUNCTION app.t1_probe() RETURNS integer LANGUAGE sql AS 'SELECT 1'",
        "CREATE SCHEMA t1_probe",
        "CREATE TEMPORARY TABLE t1_probe (id integer)",
    ],
)
def test_runtime_login_cannot_create_anything(runtime_engine: Engine, statement: str) -> None:
    with runtime_engine.connect() as conn, pytest.raises(ProgrammingError) as excinfo:
        conn.execute(text(statement))
    assert _sqlstate(excinfo.value) == "42501"


def test_runtime_login_cannot_read_the_migration_version_table(runtime_engine: Engine) -> None:
    with runtime_engine.connect() as conn, pytest.raises(ProgrammingError) as excinfo:
        conn.execute(text("SELECT version_num FROM pebble_migrations.alembic_version"))
    assert _sqlstate(excinfo.value) == "42501"


def test_citext_is_installed_in_public(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        schema = conn.execute(
            text(
                "SELECT n.nspname FROM pg_catalog.pg_extension AS e"
                " JOIN pg_catalog.pg_namespace AS n ON n.oid = e.extnamespace"
                " WHERE e.extname = 'citext'"
            )
        ).scalar_one()
    assert schema == "public"


def test_runtime_login_can_use_citext_without_create(runtime_engine: Engine) -> None:
    with runtime_engine.connect() as conn:
        equal = conn.execute(
            text("SELECT CAST('Pebble@Example.org' AS public.citext) = 'pebble@example.org'")
        ).scalar_one()
    assert equal is True
