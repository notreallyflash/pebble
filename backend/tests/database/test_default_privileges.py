"""Global default privileges for pebble_owner (transition record §5.2).

A NULL ACL means PostgreSQL's built-in defaults (PUBLIC EXECUTE on functions, PUBLIC
USAGE on types), so every ACL check here requires a NON-NULL ACL without PUBLIC.
Probe objects are created by pebble_owner inside a transaction that is rolled back.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text

OWNER = "pebble_owner"
RUNTIME = "pebble_backend"


@pytest.fixture
def owner_tx(owner_engine: Engine) -> Iterator[Connection]:
    """pebble_owner connection whose transaction is always rolled back."""
    with owner_engine.connect() as conn:
        conn.begin()
        try:
            yield conn
        finally:
            conn.rollback()


def test_global_default_acl_entries_exist_without_public(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT d.defaclobjtype, d.defaclacl IS NOT NULL,"
                " EXISTS (SELECT FROM pg_catalog.aclexplode(d.defaclacl) AS a WHERE a.grantee = 0)"
                " FROM pg_catalog.pg_default_acl AS d"
                " WHERE d.defaclrole = CAST(:owner AS pg_catalog.regrole)"
                "   AND d.defaclnamespace = 0"
                " ORDER BY d.defaclobjtype"
            ),
            {"owner": OWNER},
        ).all()
    assert [tuple(r) for r in rows] == [("T", True, False), ("f", True, False)]


def test_no_default_acl_entry_grants_anything_to_public(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        public_grants = conn.execute(
            text(
                "SELECT d.defaclobjtype, d.defaclnamespace::pg_catalog.regnamespace::text"
                " FROM pg_catalog.pg_default_acl AS d, pg_catalog.aclexplode(d.defaclacl) AS a"
                " WHERE a.grantee = 0"
            )
        ).all()
    assert public_grants == []


def _proc_acl(conn: Connection, signature: str) -> tuple[bool, bool, bool]:
    row = conn.execute(
        text(
            "SELECT p.proacl IS NOT NULL,"
            " EXISTS (SELECT FROM pg_catalog.aclexplode(p.proacl) AS a WHERE a.grantee = 0),"
            " pg_catalog.has_function_privilege(:runtime, p.oid, 'EXECUTE')"
            " FROM pg_catalog.pg_proc AS p"
            " WHERE p.oid = CAST(:signature AS pg_catalog.regprocedure)"
        ),
        {"runtime": RUNTIME, "signature": signature},
    ).one()
    return (row[0], row[1], row[2])


def _type_acl(conn: Connection, name: str) -> tuple[bool, bool, bool]:
    row = conn.execute(
        text(
            "SELECT t.typacl IS NOT NULL,"
            " EXISTS (SELECT FROM pg_catalog.aclexplode(t.typacl) AS a WHERE a.grantee = 0),"
            " pg_catalog.has_type_privilege(:runtime, t.oid, 'USAGE')"
            " FROM pg_catalog.pg_type AS t WHERE t.oid = CAST(:name AS pg_catalog.regtype)"
        ),
        {"runtime": RUNTIME, "name": name},
    ).one()
    return (row[0], row[1], row[2])


@pytest.mark.parametrize("schema", ["app", "app_auth"])
def test_new_owner_function_is_not_executable_until_explicitly_granted(
    owner_tx: Connection, schema: str
) -> None:
    owner_tx.execute(
        text(
            f"CREATE FUNCTION {schema}.t1_probe_fn() RETURNS integer"
            " LANGUAGE sql SET search_path = '' AS 'SELECT 1'"
        )
    )
    signature = f"{schema}.t1_probe_fn()"
    # Non-NULL ACL, no PUBLIC entry, and the runtime role (whose only route would be
    # PUBLIC) cannot execute it.
    assert _proc_acl(owner_tx, signature) == (True, False, False)
    owner_tx.execute(text(f"GRANT EXECUTE ON FUNCTION {signature} TO {RUNTIME}"))
    assert _proc_acl(owner_tx, signature) == (True, False, True)


@pytest.mark.parametrize(
    ("ddl", "type_name"),
    [
        ("CREATE TYPE app.t1_probe_enum AS ENUM ('a', 'b')", "app.t1_probe_enum"),
        ("CREATE DOMAIN app.t1_probe_domain AS integer CHECK (VALUE > 0)", "app.t1_probe_domain"),
        ("CREATE TYPE app_auth.t1_probe_composite AS (x integer)", "app_auth.t1_probe_composite"),
    ],
)
def test_new_owner_type_is_not_usable_until_explicitly_granted(
    owner_tx: Connection, ddl: str, type_name: str
) -> None:
    owner_tx.execute(text(ddl))
    assert _type_acl(owner_tx, type_name) == (True, False, False)
    owner_tx.execute(text(f"GRANT USAGE ON TYPE {type_name} TO {RUNTIME}"))
    assert _type_acl(owner_tx, type_name) == (True, False, True)


def test_no_application_function_is_executable_by_public(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        offenders = (
            conn.execute(
                text(
                    "SELECT p.oid::pg_catalog.regprocedure::text"
                    " FROM pg_catalog.pg_proc AS p"
                    " JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace"
                    " WHERE n.nspname IN ('app', 'app_auth')"
                    "   AND (p.proacl IS NULL OR EXISTS ("
                    "        SELECT FROM pg_catalog.aclexplode(p.proacl) AS a WHERE a.grantee = 0))"
                )
            )
            .scalars()
            .all()
        )
        count = conn.execute(
            text(
                "SELECT count(*) FROM pg_catalog.pg_proc AS p"
                " JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace"
                " WHERE n.nspname IN ('app', 'app_auth')"
            )
        ).scalar_one()
    assert offenders == []
    assert count >= 1  # app.current_user_id() exists, so the check is not vacuous


def test_no_application_type_is_usable_by_public(owner_engine: Engine) -> None:
    """Base, enum, domain, range and standalone composite types in app and app_auth.

    Array types follow their element type, and table row types follow the table, so
    those are excluded. There are none yet at T1; the check guards later phases.
    """
    with owner_engine.connect() as conn:
        offenders = (
            conn.execute(
                text(
                    "SELECT t.oid::pg_catalog.regtype::text"
                    " FROM pg_catalog.pg_type AS t"
                    " JOIN pg_catalog.pg_namespace AS n ON n.oid = t.typnamespace"
                    " LEFT JOIN pg_catalog.pg_class AS c ON c.oid = t.typrelid"
                    " WHERE n.nspname IN ('app', 'app_auth')"
                    "   AND NOT EXISTS ("
                    "        SELECT FROM pg_catalog.pg_type AS e WHERE e.typarray = t.oid)"
                    "   AND (t.typrelid = 0 OR c.relkind = 'c')"
                    "   AND (t.typacl IS NULL OR EXISTS ("
                    "        SELECT FROM pg_catalog.aclexplode(t.typacl) AS a WHERE a.grantee = 0))"
                )
            )
            .scalars()
            .all()
        )
    assert offenders == []


def test_every_application_function_has_a_fixed_search_path(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        missing = (
            conn.execute(
                text(
                    "SELECT p.oid::pg_catalog.regprocedure::text"
                    " FROM pg_catalog.pg_proc AS p"
                    " JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace"
                    " WHERE n.nspname IN ('app', 'app_auth')"
                    "   AND NOT EXISTS (SELECT FROM pg_catalog.unnest(p.proconfig) AS c"
                    "                   WHERE c LIKE 'search\\_path=%')"
                )
            )
            .scalars()
            .all()
        )
    assert missing == []


def test_rls_is_enabled_on_every_app_table(owner_engine: Engine) -> None:
    """Guard for later phases. At T1 there are no tables, so this passes vacuously;
    RLS policy behaviour tests start with the M4 identity and space foundation."""
    with owner_engine.connect() as conn:
        without_rls = (
            conn.execute(
                text(
                    "SELECT c.oid::pg_catalog.regclass::text FROM pg_catalog.pg_class AS c"
                    " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
                    " WHERE n.nspname = 'app' AND c.relkind IN ('r', 'p')"
                    "   AND NOT c.relrowsecurity"
                )
            )
            .scalars()
            .all()
        )
    assert without_rls == []
