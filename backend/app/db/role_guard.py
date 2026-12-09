"""Startup role guard for the runtime connection (transition record §5.1).

At startup the application proves that its database login is exactly the restricted runtime
role. Any failed check refuses startup. The checks mirror the T1 database suite
(``tests/database/test_roles.py`` and ``test_schema_privileges.py``) and use the same catalog
queries, evaluated from the runtime login itself:

* ``current_user`` and ``session_user`` are both ``pebble_backend``;
* attributes: LOGIN, NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOINHERIT, NOREPLICATION,
  NOBYPASSRLS, no connection limit, and exactly the approved role settings (§5.8 timeouts);
* no role memberships in either direction, and no direct or transitive path (MEMBER, USAGE
  or SET) to any other role;
* owns nothing in any database (``pg_shdepend`` owner dependencies cover every catalog);
* CONNECT on the database, but no CREATE and no TEMPORARY;
* no CREATE on any schema; USAGE on ``app`` and ``app_auth``; no USAGE on
  ``pebble_migrations``.

All queries run in ONE transaction that is explicitly rolled back. Failure messages name the
failed condition and the observed catalog values only: never a URL, password or verifier.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from sqlalchemy import Connection, Engine, text

from app.config import RUNTIME_ROLE

# Exactly the role settings applied by infra/db/bootstrap-roles.sql (§5.8). A unit test keeps
# this mapping identical to the bootstrap file.
EXPECTED_ROLE_SETTINGS: Final[Mapping[str, str]] = {
    "statement_timeout": "15s",
    "lock_timeout": "3s",
    "idle_in_transaction_session_timeout": "30s",
}
EXPECTED_ATTRIBUTES: Final[Mapping[str, bool | int]] = {
    "rolcanlogin": True,
    "rolsuper": False,
    "rolcreatedb": False,
    "rolcreaterole": False,
    "rolinherit": False,
    "rolreplication": False,
    "rolbypassrls": False,
    "rolconnlimit": -1,
}
REQUIRED_SCHEMA_USAGE: Final = ("app", "app_auth")
FORBIDDEN_SCHEMA_USAGE: Final = ("pebble_migrations",)
_MAX_LISTED: Final = 10


class RoleGuardError(RuntimeError):
    """The runtime login does not satisfy the §5.1 guard. Startup must not continue."""

    def __init__(self, failures: Sequence[str]) -> None:
        self.failures = tuple(failures)
        super().__init__(
            "runtime role guard failed; refusing to start:\n- " + "\n- ".join(self.failures)
        )


@dataclass(frozen=True, slots=True)
class RoleFacts:
    """What the runtime login can observe about itself, read from the system catalogs."""

    current_user: str
    session_user: str
    attributes: Mapping[str, bool | int] | None  # None: no pg_roles row for current_user
    role_settings: tuple[str, ...]
    # The values in force on the guard's own session. They differ from the role settings if
    # connection options (URL ``options``, ``PGOPTIONS``) or the pooler override them.
    effective_settings: Mapping[str, str]
    memberships: tuple[str, ...]  # "<granted role> -> <member>" in either direction
    reachable_roles: tuple[str, ...]  # roles reachable through MEMBER, USAGE or SET
    owned_objects: tuple[str, ...]
    database_privileges: Mapping[str, bool]  # CONNECT, CREATE, TEMPORARY
    schemas_with_create: tuple[str, ...]
    schema_usage: Mapping[str, bool]  # for every schema in REQUIRED/FORBIDDEN, if it exists


_IDENTITY_SQL = text("SELECT current_user, session_user")

_ATTRIBUTES_SQL = text(
    "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolinherit,"
    " rolreplication, rolbypassrls, rolconnlimit,"
    " COALESCE(rolconfig, CAST(ARRAY[] AS text[])) AS rolconfig"
    " FROM pg_catalog.pg_roles WHERE rolname = current_user"
)

_EFFECTIVE_SETTINGS_SQL = text(
    "SELECT name, setting || COALESCE(unit, '') FROM pg_catalog.pg_settings"
    " WHERE name IN ('statement_timeout', 'lock_timeout', 'idle_in_transaction_session_timeout')"
)

_MEMBERSHIPS_SQL = text(
    "SELECT pg_catalog.pg_get_userbyid(roleid) || ' -> ' || pg_catalog.pg_get_userbyid(member)"
    " FROM pg_catalog.pg_auth_members"
    " WHERE roleid = CAST(current_user AS pg_catalog.regrole)"
    "    OR member = CAST(current_user AS pg_catalog.regrole)"
    " ORDER BY 1"
)

# NOINHERIT does not stop SET ROLE through a membership; no path to any role may exist.
_REACHABLE_SQL = text(
    "SELECT r.rolname FROM pg_catalog.pg_roles AS r"
    " WHERE r.rolname <> current_user"
    "   AND (pg_catalog.pg_has_role(current_user, r.oid, 'MEMBER')"
    "     OR pg_catalog.pg_has_role(current_user, r.oid, 'USAGE')"
    "     OR pg_catalog.pg_has_role(current_user, r.oid, 'SET'))"
    " ORDER BY 1"
)

# Owner dependencies in pg_shdepend cover tables, schemas, functions, types, databases and
# every other owned object, in every database of the cluster. Objects in another database
# cannot be described from here, so they are reported by their database.
_OWNED_SQL = text(
    "SELECT CASE"
    "   WHEN d.dbid IN (0, (SELECT oid FROM pg_catalog.pg_database"
    "                       WHERE datname = pg_catalog.current_database()))"
    "   THEN pg_catalog.pg_describe_object(d.classid, d.objid, d.objsubid)"
    "   ELSE 'object in another database (oid ' || d.dbid || ')'"
    " END"
    " FROM pg_catalog.pg_shdepend AS d"
    " WHERE d.refobjid = CAST(current_user AS pg_catalog.regrole) AND d.deptype = 'o'"
    " ORDER BY 1"
)

_DATABASE_PRIVILEGES_SQL = text(
    "SELECT pg_catalog.has_database_privilege(d.datname, 'CONNECT') AS connect,"
    " pg_catalog.has_database_privilege(d.datname, 'CREATE') AS create,"
    " pg_catalog.has_database_privilege(d.datname, 'TEMPORARY') AS temporary"
    " FROM (SELECT pg_catalog.current_database() AS datname) AS d"
)

_SCHEMAS_WITH_CREATE_SQL = text(
    "SELECT n.nspname FROM pg_catalog.pg_namespace AS n"
    " WHERE pg_catalog.has_schema_privilege(n.oid, 'CREATE')"
    " ORDER BY 1"
)

_SCHEMA_USAGE_SQL = text(
    "SELECT n.nspname, pg_catalog.has_schema_privilege(n.oid, 'USAGE')"
    " FROM pg_catalog.pg_namespace AS n WHERE n.nspname = ANY(:names)"
)


def collect_role_facts(connection: Connection) -> RoleFacts:
    """Read every fact the guard needs. The caller owns (and rolls back) the transaction."""
    current_user, session_user = connection.execute(_IDENTITY_SQL).one()
    attributes_row = connection.execute(_ATTRIBUTES_SQL).one_or_none()
    attributes: dict[str, bool | int] | None = None
    role_settings: tuple[str, ...] = ()
    if attributes_row is not None:
        mapping = dict(attributes_row._mapping)
        role_settings = tuple(sorted(mapping.pop("rolconfig")))
        attributes = mapping
    database_row = connection.execute(_DATABASE_PRIVILEGES_SQL).one()
    return RoleFacts(
        current_user=current_user,
        session_user=session_user,
        attributes=attributes,
        role_settings=role_settings,
        effective_settings={
            name: _normalise_duration(value)
            for name, value in connection.execute(_EFFECTIVE_SETTINGS_SQL).tuples()
        },
        memberships=tuple(connection.execute(_MEMBERSHIPS_SQL).scalars()),
        reachable_roles=tuple(connection.execute(_REACHABLE_SQL).scalars()),
        owned_objects=tuple(connection.execute(_OWNED_SQL).scalars()),
        database_privileges=dict(database_row._mapping),
        schemas_with_create=tuple(connection.execute(_SCHEMAS_WITH_CREATE_SQL).scalars()),
        schema_usage={
            name: usage
            for name, usage in connection.execute(
                _SCHEMA_USAGE_SQL,
                {"names": [*REQUIRED_SCHEMA_USAGE, *FORBIDDEN_SCHEMA_USAGE]},
            ).tuples()
        },
    )


def _normalise_duration(value: str) -> str:
    """``pg_settings`` gives ``15000ms`` for 15s; express whole seconds as ``15s``."""
    if value.endswith("ms") and value[:-2].isdigit():
        millis = int(value[:-2])
        return f"{millis // 1000}s" if millis and millis % 1000 == 0 else value
    return value


def _listed(items: Sequence[str]) -> str:
    shown = ", ".join(items[:_MAX_LISTED])
    more = len(items) - _MAX_LISTED
    return f"{shown} (and {more} more)" if more > 0 else shown


def evaluate_role_facts(facts: RoleFacts) -> list[str]:
    """Return one message per failed condition; an empty list means the login is compliant."""
    failures: list[str] = []
    if (facts.current_user, facts.session_user) != (RUNTIME_ROLE, RUNTIME_ROLE):
        failures.append(
            f"identity: current_user={facts.current_user!r}, session_user="
            f"{facts.session_user!r}; both must be {RUNTIME_ROLE!r}"
        )
    if facts.attributes is None:
        failures.append("attributes: no pg_roles row for the connected role")
    else:
        for name, expected in EXPECTED_ATTRIBUTES.items():
            actual = facts.attributes.get(name)
            if actual != expected:
                failures.append(f"attribute {name}: expected {expected!r}, found {actual!r}")
    expected_settings = tuple(sorted(f"{k}={v}" for k, v in EXPECTED_ROLE_SETTINGS.items()))
    if facts.role_settings != expected_settings:
        failures.append(
            f"role settings: expected {list(expected_settings)}, found {list(facts.role_settings)}"
        )
    expected_effective = dict(EXPECTED_ROLE_SETTINGS)
    if dict(facts.effective_settings) != expected_effective:
        failures.append(
            f"effective settings on the runtime session: expected {expected_effective}, "
            f"found {dict(facts.effective_settings)}"
        )
    if facts.memberships:
        failures.append(f"role memberships must be none, found: {_listed(facts.memberships)}")
    if facts.reachable_roles:
        failures.append(
            "transitive role paths (MEMBER/USAGE/SET) must be none, found: "
            f"{_listed(facts.reachable_roles)}"
        )
    if facts.owned_objects:
        failures.append(f"ownership must be none, owns: {_listed(facts.owned_objects)}")
    privileges = facts.database_privileges
    if privileges.get("connect") is not True:
        failures.append("database privilege CONNECT: missing")
    for privilege in ("create", "temporary"):
        if privileges.get(privilege) is not False:
            failures.append(f"database privilege {privilege.upper()}: must not be held")
    if facts.schemas_with_create:
        failures.append(
            f"schema privilege CREATE must be held on no schema, found: "
            f"{_listed(facts.schemas_with_create)}"
        )
    for schema in REQUIRED_SCHEMA_USAGE:
        if facts.schema_usage.get(schema) is not True:
            failures.append(f"schema privilege USAGE on {schema}: missing")
    for schema in FORBIDDEN_SCHEMA_USAGE:
        if facts.schema_usage.get(schema, False) is not False:
            failures.append(f"schema privilege USAGE on {schema}: must not be held")
    return failures


def check_runtime_role(engine: Engine) -> RoleFacts:
    """Run the guard in one explicitly rolled-back transaction; raise ``RoleGuardError``."""
    with engine.connect() as connection:
        try:
            facts = collect_role_facts(connection)
        finally:
            connection.rollback()
    failures = evaluate_role_facts(facts)
    if failures:
        raise RoleGuardError(failures)
    return facts
