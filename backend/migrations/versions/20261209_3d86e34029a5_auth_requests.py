"""T3 B3: durable intake of registration, verification resend and password reset requests.

Revision ID: 3d86e34029a5
Revises: 9dc99c11277d
Create Date: 2026-12-09

Runs as pebble_owner over the direct connection (enforced by migrations/env.py). Adds one
table, ``app_auth.auth_requests``, owned by pebble_owner, without RLS (O12), with exactly
the runtime privileges in ``NEW_TABLE_GRANTS``. The six tables of 9dc99c11277d are not
changed; the postconditions re-check the complete ``app_auth`` privilege set and the new
table's columns, constraints and indexes.

Why (T3 B3 durable-intake decisions D1 to D4, 2026-12-09): the request path of
registration, verification resend and password reset must not depend on whether the
address has an account (§6.6, timing), yet a ``202`` may be returned only for a request
that is durably stored. The request transaction therefore inserts one row here, the same
for every address; the background worker does the account-dependent work later, in one
transaction that also deletes the row.

* **Pending only.** A row exists only while its request is pending. A processed request
  is deleted in the transaction that did its work; a request that exhausts its attempts or
  expires is deleted too (D1: "delete dead records immediately"), recorded by an
  ``auth.request.failed`` event and a log line carrying its kind, attempt count and error
  class, never its address or hash. No dead state, so no sensitive value can outlive its
  request and nothing needs erasing in place.
* **Least privilege.** The runtime may UPDATE only ``attempts``, ``next_attempt_at`` and
  ``last_error_class`` (claims, leases, retries). It can never change ``email`` or
  ``password_hash`` (nor ``id``, ``kind``, ``created_at``, ``expires_at``) of a stored
  request. It holds INSERT and DELETE because intake and completion need them.
* **Sensitive values:** ``email`` (the canonical address) and, for a registration only,
  ``password_hash`` (the Argon2id hash; ``auth_requests_payload_check``).
* No foreign key to ``accounts`` (the account may not exist), no unique constraint and no
  index on ``email`` (no lookup by address; duplicate requests are legitimate and are
  bounded by the rate limits). No column for an IP address or anything derived from one
  (D4).

Forward-only. Never edit this revision once it has been applied anywhere; correct it with
a new revision. The table is new and empty, so its indexes are built with ordinary
transactional CREATE INDEX inside this revision's transaction. An application version
older than this revision ignores the table (rolling the application back leaves pending
requests unprocessed until a version that processes them runs again, within their 24-hour
expiry).
"""

from collections.abc import Sequence
from typing import Final

from alembic import op
from sqlalchemy import Connection, text

revision: str = "3d86e34029a5"
down_revision: str | Sequence[str] | None = "9dc99c11277d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER: Final = "pebble_owner"
RUNTIME: Final = "pebble_backend"
TABLE: Final = "auth_requests"

# The approved runtime privileges of the six tables of 9dc99c11277d, unchanged.
EXISTING_GRANTS: Final[dict[str, tuple[tuple[str, ...], tuple[str, ...]]]] = {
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
}

NEW_TABLE_GRANTS: Final[tuple[tuple[str, ...], tuple[str, ...]]] = (
    ("SELECT", "INSERT", "DELETE"),
    ("attempts", "next_attempt_at", "last_error_class"),
)

NEW_TABLE_COLUMNS: Final = {
    "id": "uuid",
    "kind": "text",
    "email": "citext",
    "password_hash": "text",
    "attempts": "int4",
    "next_attempt_at": "timestamptz",
    "last_error_class": "text",
    "created_at": "timestamptz",
    "expires_at": "timestamptz",
}

NEW_TABLE_CONSTRAINTS: Final = {
    "auth_requests_pkey": "p",
    "auth_requests_kind_check": "c",
    "auth_requests_payload_check": "c",
    "auth_requests_email_check": "c",
    "auth_requests_hash_check": "c",
    "auth_requests_attempts_check": "c",
    "auth_requests_expiry_check": "c",
    "auth_requests_error_class_check": "c",
}

# name: (method, unique, whole table (no predicate), ordered columns)
NEW_TABLE_INDEXES: Final = {
    "auth_requests_pkey": ("btree", True, True, ("id",)),
    "auth_requests_due_idx": ("btree", False, True, ("next_attempt_at", "id")),
    "auth_requests_expires_idx": ("btree", False, True, ("expires_at",)),
}

_CREATE_TABLE: Final = """
    CREATE TABLE app_auth.auth_requests (
        id uuid PRIMARY KEY,
        kind text NOT NULL,
        email public.citext NOT NULL,
        password_hash text,
        attempts integer NOT NULL DEFAULT 0,
        next_attempt_at timestamptz NOT NULL DEFAULT now(),
        last_error_class text,
        created_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz NOT NULL,
        CONSTRAINT auth_requests_kind_check CHECK (
            kind IN ('registration', 'verification_resend', 'password_reset')
        ),
        CONSTRAINT auth_requests_payload_check CHECK (
            (kind = 'registration') = (password_hash IS NOT NULL)
        ),
        CONSTRAINT auth_requests_email_check CHECK (
            pg_catalog.length(email::text) <= 254
            AND email::text ~ '^[^[:space:]@]+@[^[:space:]@]+$'
        ),
        CONSTRAINT auth_requests_hash_check CHECK (
            password_hash IS NULL OR (
                password_hash LIKE '$argon2id$%' AND pg_catalog.length(password_hash) <= 512
            )
        ),
        CONSTRAINT auth_requests_attempts_check CHECK (attempts >= 0),
        CONSTRAINT auth_requests_expiry_check CHECK (expires_at > created_at),
        CONSTRAINT auth_requests_error_class_check CHECK (
            last_error_class IS NULL OR last_error_class ~ '^[A-Za-z_][A-Za-z0-9_.]{0,127}$'
        )
    )
"""

_INDEXES: Final = (
    # The worker's claim: due requests in order.
    "CREATE INDEX auth_requests_due_idx ON app_auth.auth_requests (next_attempt_at, id)",
    # Maintenance: requests past their expiry.
    "CREATE INDEX auth_requests_expires_idx ON app_auth.auth_requests (expires_at)",
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    _assert_preconditions(bind)

    op.execute(_CREATE_TABLE)
    for statement in _INDEXES:
        op.execute(statement)

    privileges, update_columns = NEW_TABLE_GRANTS
    op.execute(f"REVOKE ALL ON TABLE app_auth.{TABLE} FROM PUBLIC")
    op.execute(f"REVOKE ALL ON TABLE app_auth.{TABLE} FROM {RUNTIME}")
    op.execute(f"GRANT {', '.join(privileges)} ON TABLE app_auth.{TABLE} TO {RUNTIME}")
    op.execute(f"GRANT UPDATE ({', '.join(update_columns)}) ON TABLE app_auth.{TABLE} TO {RUNTIME}")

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
    if found != dict.fromkeys(EXISTING_GRANTS, (OWNER, False)):
        raise RuntimeError(f"app_auth must hold exactly the six 9dc99c11277d tables: {found}")


def _assert_postconditions(bind: Connection) -> None:
    expected = {**EXISTING_GRANTS, TABLE: NEW_TABLE_GRANTS}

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
        for table, (privileges, _columns) in expected.items()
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
        for table, (_privileges, columns) in expected.items()
        for column in columns
    }
    if column_acl != expected_column_acl:
        raise RuntimeError(f"app_auth column privileges not as approved: {sorted(column_acl)}")

    found = _tables(bind)
    if found != dict.fromkeys(expected, (OWNER, False)):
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
    if columns != NEW_TABLE_COLUMNS:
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
    if constraints != NEW_TABLE_CONSTRAINTS:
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
    if indexes != NEW_TABLE_INDEXES:
        raise RuntimeError(f"auth_requests indexes not as approved: {indexes}")
