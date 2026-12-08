"""Baseline: schema privileges, global default privileges and app.current_user_id().

Revision ID: 5766b14584e8
Revises:
Create Date: 2026-12-08

Runs as pebble_owner over the direct connection (enforced by migrations/env.py).
The platform administrator's bootstrap (infra/db/bootstrap-roles.sql) has already
created the roles, the three schemas owned by pebble_owner, and citext in public.

Source of truth: docs/architecture/architecture-transition-2026-12-08.md §5.2, §5.5.
No tables are created here: application and authentication tables start in the M4
identity and space foundation.

Forward-only. Never edit this revision once it has been applied anywhere; correct it
with a new revision.
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import Connection, text

revision: str = "5766b14584e8"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER = "pebble_owner"
RUNTIME = "pebble_backend"
SCHEMAS = ("app", "app_auth", "pebble_migrations")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    _assert_preconditions(bind)

    # Schema privileges: nothing for PUBLIC; runtime USAGE on app and app_auth only.
    op.execute("REVOKE ALL ON SCHEMA app, app_auth, pebble_migrations FROM PUBLIC")
    op.execute(f"REVOKE ALL ON SCHEMA app, app_auth, pebble_migrations FROM {RUNTIME}")
    op.execute(f"GRANT USAGE ON SCHEMA app, app_auth TO {RUNTIME}")

    # Global default privileges for every function and type pebble_owner creates from
    # now on, in any schema. pebble_owner sets its own defaults; no role membership is
    # granted to anyone for this. ON TYPES includes domains.
    op.execute(f"ALTER DEFAULT PRIVILEGES FOR ROLE {OWNER} REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC")
    op.execute(f"ALTER DEFAULT PRIVILEGES FOR ROLE {OWNER} REVOKE USAGE ON TYPES FROM PUBLIC")

    # Request identity helper (§5.5). Transaction-local identity set by the backend with
    # set_config('pebble.user_id', <uuid>, true). NULL when absent or empty; a malformed
    # value raises (fails closed). NULLIF is SQL syntax, not a pg_catalog function.
    op.execute(
        """
        CREATE FUNCTION app.current_user_id()
        RETURNS pg_catalog.uuid
        LANGUAGE sql
        STABLE
        SECURITY INVOKER
        SET search_path = ''
        AS $function$
            SELECT NULLIF(
                pg_catalog.current_setting('pebble.user_id', true),
                ''
            )::pg_catalog.uuid
        $function$
        """
    )
    op.execute(
        "COMMENT ON FUNCTION app.current_user_id() IS "
        "'Transaction-local request identity (pebble.user_id); NULL if absent or empty.'"
    )
    op.execute("REVOKE ALL ON FUNCTION app.current_user_id() FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION app.current_user_id() TO {RUNTIME}")

    _assert_postconditions(bind)


def downgrade() -> None:
    raise NotImplementedError("Pebble migrations are forward-only; write a new revision.")


def _assert_preconditions(bind: Connection) -> None:
    identity = bind.execute(text("SELECT current_user, session_user")).one()
    if tuple(identity) != (OWNER, OWNER):
        raise RuntimeError(f"the baseline must run as {OWNER}, not {tuple(identity)}")

    citext_schema = bind.execute(
        text(
            "SELECT n.nspname FROM pg_catalog.pg_extension AS e"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = e.extnamespace"
            " WHERE e.extname = 'citext'"
        )
    ).scalar_one_or_none()
    if citext_schema != "public":
        raise RuntimeError(
            f"citext must be installed in schema public by the bootstrap (found: {citext_schema})"
        )

    owners = {
        name: owner
        for name, owner in bind.execute(
            text(
                "SELECT n.nspname, pg_catalog.pg_get_userbyid(n.nspowner)"
                " FROM pg_catalog.pg_namespace AS n WHERE n.nspname = ANY(:names)"
            ),
            {"names": list(SCHEMAS)},
        ).tuples()
    }
    expected = dict.fromkeys(SCHEMAS, OWNER)
    if owners != expected:
        raise RuntimeError(f"schemas must exist and be owned by {OWNER}: found {owners}")


def _assert_postconditions(bind: Connection) -> None:
    default_acls = bind.execute(
        text(
            "SELECT d.defaclobjtype,"
            " EXISTS (SELECT FROM pg_catalog.aclexplode(d.defaclacl) AS a WHERE a.grantee = 0)"
            " FROM pg_catalog.pg_default_acl AS d"
            " WHERE d.defaclrole = CAST(:owner AS pg_catalog.regrole) AND d.defaclnamespace = 0"
        ),
        {"owner": OWNER},
    ).tuples()
    found = {objtype: public for objtype, public in default_acls}
    if found != {"f": False, "T": False}:
        raise RuntimeError(f"global default privileges not as approved: {found}")

    function = bind.execute(
        text(
            "SELECT p.prosecdef, p.provolatile, p.proconfig, p.proacl IS NOT NULL,"
            " EXISTS (SELECT FROM pg_catalog.aclexplode(p.proacl) AS a WHERE a.grantee = 0)"
            " FROM pg_catalog.pg_proc AS p"
            " WHERE p.oid = CAST('app.current_user_id()' AS pg_catalog.regprocedure)"
        )
    ).one()
    if tuple(function) != (False, "s", ['search_path=""'], True, False):
        raise RuntimeError(f"app.current_user_id() properties not as approved: {tuple(function)}")
