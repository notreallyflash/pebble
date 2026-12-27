"""T3 B3: stored registration requests no longer carry a password hash.

Revision ID: 7c1f0b9a52de
Revises: 3d86e34029a5
Create Date: 2026-12-27

Runs as pebble_owner over the direct connection (enforced by migrations/env.py). Changes one
table, ``app_auth.auth_requests``: drops ``auth_requests_payload_check`` (a registration
needed a hash), ``auth_requests_hash_check`` and the column ``password_hash``. No other
table, column, constraint, index or privilege changes; the postconditions re-check the
complete ``app_auth`` privilege set and the table's columns, constraints and indexes.

Why: registration is email-only. An account's first password is chosen through the emailed
verification link, so nobody can register another person's address with a password of their
own and have the owner's click activate it (account pre-hijacking). Without the column, a
password chosen before control of the address is proven cannot be stored with a request at
all.

Data: a registration still pending when this runs keeps its row and loses its hash; it is
then processed like any email-only registration. No row of any table is deleted, and no
account, credential, token or email is changed. A credential that an unverified account
already has is replaced when its password is created through the link.

Forward-only. Never edit this revision once it has been applied anywhere; correct it with a
new revision. Application versions older than this revision name the dropped column when
they store or process a request, so stop them before upgrading.
"""

from collections.abc import Sequence
from typing import Final

from alembic import op
from sqlalchemy import Connection, text

revision: str = "7c1f0b9a52de"
down_revision: str | Sequence[str] | None = "3d86e34029a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER: Final = "pebble_owner"
RUNTIME: Final = "pebble_backend"

# The approved runtime privileges of the seven tables, unchanged by this revision.
GRANTS: Final[dict[str, tuple[tuple[str, ...], tuple[str, ...]]]] = {
    "accounts": (("SELECT", "INSERT", "DELETE"), ("status", "email_verified_at", "updated_at")),
    "password_credentials": (("SELECT", "INSERT"), ("password_hash", "version", "changed_at")),
    "sessions": (
        ("SELECT", "INSERT", "DELETE"),
        ("last_seen_at", "idle_expires_at", "revoked_at", "revoked_reason"),
    ),
    "account_tokens": (("SELECT", "INSERT", "DELETE"), ("consumed_at", "superseded_at")),
    "rate_limits": (("SELECT", "INSERT", "DELETE"), ("count",)),
    "email_outbox": (
        ("SELECT", "INSERT", "DELETE"),
        ("status", "attempts", "next_attempt_at", "lease_until", "last_error_class", "sent_at"),
    ),
    "auth_requests": (
        ("SELECT", "INSERT", "DELETE"),
        ("attempts", "next_attempt_at", "last_error_class"),
    ),
}

COLUMNS: Final = {
    "id": "uuid",
    "kind": "text",
    "email": "citext",
    "attempts": "int4",
    "next_attempt_at": "timestamptz",
    "last_error_class": "text",
    "created_at": "timestamptz",
    "expires_at": "timestamptz",
}

CONSTRAINTS: Final = {
    "auth_requests_pkey": "p",
    "auth_requests_kind_check": "c",
    "auth_requests_email_check": "c",
    "auth_requests_attempts_check": "c",
    "auth_requests_expiry_check": "c",
    "auth_requests_error_class_check": "c",
}

# name: (method, unique, whole table (no predicate), ordered columns)
INDEXES: Final = {
    "auth_requests_pkey": ("btree", True, True, ("id",)),
    "auth_requests_due_idx": ("btree", False, True, ("next_attempt_at", "id")),
    "auth_requests_expires_idx": ("btree", False, True, ("expires_at",)),
}


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    _assert_preconditions(bind)

    # One statement, one short exclusive lock. The constraints are named (dropping the column
    # would drop them silently), so an unexpected table state fails here.
    op.execute(
        "ALTER TABLE app_auth.auth_requests"
        " DROP CONSTRAINT auth_requests_payload_check,"
        " DROP CONSTRAINT auth_requests_hash_check,"
        " DROP COLUMN password_hash"
    )

    _assert_postconditions(bind)


def downgrade() -> None:
    raise NotImplementedError("Pebble migrations are forward-only; write a new revision.")


def _tables(bind: Connection) -> dict[str, tuple[str, bool]]:
    rows = bind.execute(
        text(
            "SELECT c.relname, pg_catalog.pg_get_userbyid(c.relowner), c.relrowsecurity"
            " FROM pg_catalog.pg_class AS c"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'app_auth' AND c.relkind = 'r'"
        )
    ).tuples()
    return {name: (owner, rls) for name, owner, rls in rows}


def _assert_preconditions(bind: Connection) -> None:
    identity = bind.execute(text("SELECT current_user, session_user")).one()
    if tuple(identity) != (OWNER, OWNER):
        raise RuntimeError(f"this revision must run as {OWNER}, not {tuple(identity)}")
    found = _tables(bind)
    if found != dict.fromkeys(GRANTS, (OWNER, False)):
        raise RuntimeError(f"app_auth must hold exactly the seven approved tables: {found}")


def _assert_postconditions(bind: Connection) -> None:
    table_acl = {
        (table, grantee, privilege)
        for table, grantee, privilege in bind.execute(
            text(
                "SELECT c.relname,"
                " CASE WHEN a.grantee = 0 THEN 'PUBLIC'"
                " ELSE pg_catalog.pg_get_userbyid(a.grantee) END, a.privilege_type"
                " FROM pg_catalog.pg_class AS c"
                " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
                " CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) AS a"
                " WHERE n.nspname = 'app_auth' AND c.relkind = 'r' AND a.grantee <> c.relowner"
            )
        ).tuples()
    }
    expected_table_acl = {
        (table, RUNTIME, privilege)
        for table, (privileges, _columns) in GRANTS.items()
        for privilege in privileges
    }
    if table_acl != expected_table_acl:
        raise RuntimeError(f"app_auth table privileges not as approved: {sorted(table_acl)}")

    column_acl = {
        (table, column, grantee, privilege)
        for table, column, grantee, privilege in bind.execute(
            text(
                "SELECT c.relname, att.attname,"
                " CASE WHEN a.grantee = 0 THEN 'PUBLIC'"
                " ELSE pg_catalog.pg_get_userbyid(a.grantee) END, a.privilege_type"
                " FROM pg_catalog.pg_attribute AS att"
                " JOIN pg_catalog.pg_class AS c ON c.oid = att.attrelid"
                " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
                " CROSS JOIN LATERAL pg_catalog.aclexplode(att.attacl) AS a"
                " WHERE n.nspname = 'app_auth' AND c.relkind = 'r' AND a.grantee <> c.relowner"
            )
        ).tuples()
    }
    expected_column_acl = {
        (table, column, RUNTIME, "UPDATE")
        for table, (_privileges, columns) in GRANTS.items()
        for column in columns
    }
    if column_acl != expected_column_acl:
        raise RuntimeError(f"app_auth column privileges not as approved: {sorted(column_acl)}")

    found = _tables(bind)
    if found != dict.fromkeys(GRANTS, (OWNER, False)):
        raise RuntimeError(f"app_auth tables not owned by {OWNER} without RLS: {found}")

    # Comprehensions, not dict(result): a Result has keys() (its column names), so dict()
    # would take it for a mapping and fail.
    columns = {
        column: type_name
        for column, type_name in bind.execute(
            text(
                "SELECT a.attname, t.typname FROM pg_catalog.pg_attribute AS a"
                " JOIN pg_catalog.pg_type AS t ON t.oid = a.atttypid"
                " WHERE a.attrelid = 'app_auth.auth_requests'::regclass"
                " AND a.attnum > 0 AND NOT a.attisdropped"
            )
        ).tuples()
    }
    if columns != COLUMNS:
        raise RuntimeError(f"auth_requests columns not as approved: {columns}")
    constraints = {
        name: kind
        for name, kind in bind.execute(
            text(
                "SELECT conname, contype::text FROM pg_catalog.pg_constraint"
                " WHERE conrelid = 'app_auth.auth_requests'::regclass"
                " AND contype <> 'n'"  # PostgreSQL 18 records NOT NULL here
            )
        ).tuples()
    }
    if constraints != CONSTRAINTS:
        raise RuntimeError(f"auth_requests constraints not as approved: {constraints}")
    indexes = {
        name: (method, unique, whole, tuple(index_columns))
        for name, method, unique, whole, index_columns in bind.execute(
            text(
                "SELECT c.relname, am.amname, i.indisunique, i.indpred IS NULL,"
                " array_agg(a.attname::text ORDER BY k.n)"
                " FROM pg_catalog.pg_index AS i"
                " JOIN pg_catalog.pg_class AS c ON c.oid = i.indexrelid"
                " JOIN pg_catalog.pg_am AS am ON am.oid = c.relam"
                " CROSS JOIN LATERAL pg_catalog.unnest(i.indkey::int2[])"
                " WITH ORDINALITY AS k(attnum, n)"
                " JOIN pg_catalog.pg_attribute AS a"
                " ON a.attrelid = i.indrelid AND a.attnum = k.attnum"
                " WHERE i.indrelid = 'app_auth.auth_requests'::regclass"
                " GROUP BY c.relname, am.amname, i.indisunique, i.indpred IS NULL"
            )
        ).tuples()
    }
    if indexes != INDEXES:
        raise RuntimeError(f"auth_requests indexes not as approved: {indexes}")
