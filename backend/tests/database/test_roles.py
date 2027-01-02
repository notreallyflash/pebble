"""Three-tier role model (transition record §5.1): attributes, memberships, ownership."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError

OWNER = "pebble_owner"
RUNTIME = "pebble_backend"

APP_ROLES = (OWNER, RUNTIME)


@pytest.mark.parametrize("role", APP_ROLES)
def test_role_has_exact_approved_attributes(owner_engine: Engine, role: str) -> None:
    with owner_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolinherit,"
                " rolreplication, rolbypassrls, rolconnlimit"
                " FROM pg_catalog.pg_roles WHERE rolname = :role"
            ),
            {"role": role},
        ).one()
    assert row._asdict() == {
        "rolcanlogin": True,
        "rolsuper": False,
        "rolcreatedb": False,
        "rolcreaterole": False,
        "rolinherit": False,
        "rolreplication": False,
        "rolbypassrls": False,
        "rolconnlimit": -1,
    }


def test_application_roles_have_no_memberships_in_either_direction(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT pg_catalog.pg_get_userbyid(roleid), pg_catalog.pg_get_userbyid(member)"
                " FROM pg_catalog.pg_auth_members"
                " WHERE pg_catalog.pg_get_userbyid(roleid) = ANY(:roles)"
                "    OR pg_catalog.pg_get_userbyid(member) = ANY(:roles)"
            ),
            {"roles": list(APP_ROLES)},
        ).all()
    assert rows == []


@pytest.mark.parametrize("role", APP_ROLES)
def test_role_has_no_direct_or_transitive_path_to_any_other_role(
    owner_engine: Engine, role: str
) -> None:
    """NOINHERIT is not enough: SET ROLE works through membership. There must be none."""
    with owner_engine.connect() as conn:
        reachable = (
            conn.execute(
                text(
                    "SELECT r.rolname FROM pg_catalog.pg_roles AS r"
                    " WHERE r.rolname <> :role"
                    "   AND (pg_catalog.pg_has_role(:role, r.oid, 'MEMBER')"
                    "     OR pg_catalog.pg_has_role(:role, r.oid, 'USAGE')"
                    "     OR pg_catalog.pg_has_role(:role, r.oid, 'SET'))"
                ),
                {"role": role},
            )
            .scalars()
            .all()
        )
    assert reachable == []


@pytest.mark.parametrize("target", [OWNER, "postgres"])
def test_runtime_login_cannot_set_role(runtime_engine: Engine, target: str) -> None:
    with runtime_engine.connect() as conn, pytest.raises(ProgrammingError) as excinfo:
        conn.execute(text(f"SET LOCAL ROLE {target}"))
    assert getattr(excinfo.value.orig, "sqlstate", None) == "42501"


@pytest.mark.parametrize("target", [RUNTIME, "postgres"])
def test_owner_login_cannot_set_role(owner_engine: Engine, target: str) -> None:
    with owner_engine.connect() as conn, pytest.raises(ProgrammingError) as excinfo:
        conn.execute(text(f"SET LOCAL ROLE {target}"))
    assert getattr(excinfo.value.orig, "sqlstate", None) == "42501"


def test_runtime_role_owns_nothing_in_any_database(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        owned = (
            conn.execute(
                text(
                    "SELECT pg_catalog.pg_describe_object(classid, objid, objsubid)"
                    " FROM pg_catalog.pg_shdepend"
                    " WHERE refobjid = CAST(:role AS pg_catalog.regrole) AND deptype = 'o'"
                ),
                {"role": RUNTIME},
            )
            .scalars()
            .all()
        )
    assert owned == []


def test_runtime_role_holds_only_the_expected_grants(owner_engine: Engine) -> None:
    """Every privilege pebble_backend holds, from the shared dependency catalog."""
    with owner_engine.connect() as conn:
        granted = (
            conn.execute(
                text(
                    "SELECT pg_catalog.pg_describe_object(d.classid, d.objid, d.objsubid)"
                    " FROM pg_catalog.pg_shdepend AS d"
                    " WHERE d.refobjid = CAST(:role AS pg_catalog.regrole) AND d.deptype = 'a'"
                    "   AND d.dbid IN (0, (SELECT oid FROM pg_catalog.pg_database"
                    "                      WHERE datname = pg_catalog.current_database()))"
                ),
                {"role": RUNTIME},
            )
            .scalars()
            .all()
        )
    # T3 (revisions 9dc99c11277d, 3d86e34029a5 and 7c1f0b9a52de): the seven app_auth tables and
    # exactly the columns the runtime may UPDATE. Table-level privileges themselves are pinned in
    # test_auth_schema.py.
    auth_update_columns = {
        "accounts": ("status", "email_verified_at", "updated_at"),
        "password_credentials": ("password_hash", "version", "changed_at"),
        "sessions": ("last_seen_at", "idle_expires_at", "revoked_at", "revoked_reason"),
        "account_tokens": ("consumed_at", "superseded_at"),
        "rate_limits": ("count",),
        "email_outbox": (
            "status",
            "attempts",
            "next_attempt_at",
            "lease_until",
            "last_error_class",
            "sent_at",
        ),
        "auth_requests": ("attempts", "next_attempt_at", "last_error_class"),
    }
    # M4 (revisions b41c7d2e90fa and e2a96f4c81d7): the app tables and the functions its
    # policies and routes use.
    app_update_columns: dict[str, tuple[str, ...]] = {
        "profiles": ("display_name", "preferred_display_currency", "version", "updated_at"),
        "spaces": ("name", "primary_currency", "updated_by", "version", "updated_at"),
        "space_members": ("status", "joined_at", "ended_at", "ended_by"),
        "invitations": ("token_hash", "status", "responded_at", "accepted_profile_id"),
        "audit_log": (),
        # M5 slice 1 (revision a9d4c3f17b62).
        "wallets": (
            "name",
            "opening_balance",
            "opening_date",
            "updated_by",
            "version",
            "updated_at",
        ),
        # M5 slice 2 (revision c7e1a4d95b38).
        "categories": (
            "name",
            "archived_at",
            "archived_by",
            "updated_by",
            "version",
            "updated_at",
        ),
        "transactions": (),
        "transaction_receipts": (),
    }
    app_functions = (
        "is_active_member(uuid)",
        "member_role(uuid)",
        "is_new_own_space(uuid)",
        "is_invitee(citext)",
        "is_invited_to(uuid)",
        "may_join(uuid)",
        "list_space_members(uuid)",
        "invitation_exists(bytea)",
        "invitation_preview(uuid)",
        "register_profile(uuid)",
        "purge_unused_profiles(uuid[])",
        "lock_space_currency(uuid,text)",
        "wallet_balances(uuid)",
        "lock_wallet_for_record(uuid,uuid)",
    )
    assert sorted(granted) == sorted(
        [
            "database pebble",
            "schema public",
            "schema app",
            "schema app_auth",
            "function app.current_user_id()",
            *(f"table app_auth.{table}" for table in auth_update_columns),
            *(
                f"column {column} of table app_auth.{table}"
                for table, columns in auth_update_columns.items()
                for column in columns
            ),
            *(f"function app.{function}" for function in app_functions),
            *(f"table app.{table}" for table in app_update_columns),
            *(
                f"column {column} of table app.{table}"
                for table, columns in app_update_columns.items()
                for column in columns
            ),
        ]
    )


def test_application_objects_are_owned_by_pebble_owner(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        foreign = conn.execute(
            text(
                "SELECT c.relname, pg_catalog.pg_get_userbyid(c.relowner)"
                " FROM pg_catalog.pg_class AS c JOIN pg_catalog.pg_namespace AS n"
                "   ON n.oid = c.relnamespace"
                " WHERE n.nspname IN ('app', 'app_auth', 'pebble_migrations')"
                "   AND c.relowner <> CAST(:owner AS pg_catalog.regrole)"
                " UNION ALL"
                " SELECT p.proname, pg_catalog.pg_get_userbyid(p.proowner)"
                " FROM pg_catalog.pg_proc AS p JOIN pg_catalog.pg_namespace AS n"
                "   ON n.oid = p.pronamespace"
                " WHERE n.nspname IN ('app', 'app_auth', 'pebble_migrations')"
                "   AND p.proowner <> CAST(:owner AS pg_catalog.regrole)"
                " UNION ALL"
                " SELECT t.typname, pg_catalog.pg_get_userbyid(t.typowner)"
                " FROM pg_catalog.pg_type AS t JOIN pg_catalog.pg_namespace AS n"
                "   ON n.oid = t.typnamespace"
                " WHERE n.nspname IN ('app', 'app_auth', 'pebble_migrations')"
                "   AND t.typowner <> CAST(:owner AS pg_catalog.regrole)"
            ),
            {"owner": OWNER},
        ).all()
    assert foreign == []


@pytest.mark.parametrize("role", APP_ROLES)
def test_roles_have_connect_but_no_create_or_temp_on_the_database(
    owner_engine: Engine, role: str
) -> None:
    with owner_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT pg_catalog.has_database_privilege(:role, d.datname, 'CONNECT'),"
                " pg_catalog.has_database_privilege(:role, d.datname, 'CREATE'),"
                " pg_catalog.has_database_privilege(:role, d.datname, 'TEMPORARY')"
                " FROM (SELECT pg_catalog.current_database() AS datname) AS d"
            ),
            {"role": role},
        ).one()
    assert tuple(row) == (True, False, False)


def test_public_has_no_database_privileges(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT d.datacl IS NOT NULL,"
                " EXISTS (SELECT FROM pg_catalog.aclexplode(d.datacl) AS a WHERE a.grantee = 0)"
                " FROM pg_catalog.pg_database AS d"
                " WHERE d.datname = pg_catalog.current_database()"
            )
        ).one()
    # A NULL ACL would mean built-in defaults (PUBLIC CONNECT and TEMPORARY).
    assert tuple(row) == (True, False)
