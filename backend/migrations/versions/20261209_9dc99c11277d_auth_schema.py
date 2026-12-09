"""T3 authentication schema: six app_auth tables and their exact runtime grants.

Revision ID: 9dc99c11277d
Revises: 5766b14584e8
Create Date: 2026-12-09

Runs as pebble_owner over the direct connection (enforced by migrations/env.py), so every
object below is owned by pebble_owner. pebble_backend receives only the table and column
privileges listed in RUNTIME_GRANTS; PUBLIC receives nothing.

Source of truth: docs/architecture/architecture-transition-2026-12-08.md §6 and the T3
decisions of 2026-12-09 (O1, O6, O7, O19, O20, N1, N2, corrections B to D).

* No RLS on app_auth (O12): these tables are reached only by the backend.
* No raw secret is ever stored: session and email tokens are stored as SHA-256 digests
  (32-byte ``bytea``); email tokens are re-derived from ``seed`` with a backend key (N2);
  rate-limit subjects are HMAC digests.
* Expiry columns are compared with the database's ``now()``; defaults use it too.
* ON DELETE CASCADE exists only between app_auth tables, all hanging off
  ``app_auth.accounts``. Nothing in ``app`` references ``app_auth`` (profiles share the
  account ID without a foreign key, so the M4 profile tombstone and audit history can never
  be removed by a cascade from here). Account deletion is not implemented in T3.
* ``password_credentials.version`` increases on every password change. Sign-in re-checks it
  under the account row lock before creating a session (correction B).

Forward-only. Never edit this revision once it has been applied anywhere; correct it
with a new revision. The tables are new and empty, so their indexes are built with ordinary
transactional CREATE INDEX inside this revision's transaction.
"""

from collections.abc import Sequence
from typing import Final

from alembic import op
from sqlalchemy import Connection, text

revision: str = "9dc99c11277d"
down_revision: str | Sequence[str] | None = "5766b14584e8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER: Final = "pebble_owner"
RUNTIME: Final = "pebble_backend"

# table -> (table-level privileges, columns with UPDATE). Nothing else is granted.
RUNTIME_GRANTS: Final[dict[str, tuple[tuple[str, ...], tuple[str, ...]]]] = {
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

_TABLES: Final = (
    """
    CREATE TABLE app_auth.accounts (
        id uuid PRIMARY KEY,
        email public.citext NOT NULL,
        status text NOT NULL DEFAULT 'active',
        email_verified_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT accounts_email_key UNIQUE (email),
        CONSTRAINT accounts_email_check CHECK (
            pg_catalog.length(email::text) <= 254
            AND email::text ~ '^[^[:space:]@]+@[^[:space:]@]+$'
        ),
        CONSTRAINT accounts_status_check CHECK (status IN ('active', 'disabled'))
    )
    """,
    """
    CREATE TABLE app_auth.password_credentials (
        account_id uuid PRIMARY KEY
            REFERENCES app_auth.accounts (id) ON DELETE CASCADE,
        password_hash text NOT NULL,
        version integer NOT NULL DEFAULT 1,
        changed_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT password_credentials_hash_check CHECK (
            password_hash LIKE '$argon2id$%' AND pg_catalog.length(password_hash) <= 512
        ),
        CONSTRAINT password_credentials_version_check CHECK (version >= 1)
    )
    """,
    """
    CREATE TABLE app_auth.sessions (
        id uuid PRIMARY KEY,
        token_hash bytea NOT NULL,
        account_id uuid NOT NULL REFERENCES app_auth.accounts (id) ON DELETE CASCADE,
        client_type text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        last_seen_at timestamptz NOT NULL DEFAULT now(),
        idle_expires_at timestamptz NOT NULL,
        absolute_expires_at timestamptz NOT NULL,
        revoked_at timestamptz,
        revoked_reason text,
        CONSTRAINT sessions_token_hash_key UNIQUE (token_hash),
        CONSTRAINT sessions_token_hash_check CHECK (pg_catalog.octet_length(token_hash) = 32),
        CONSTRAINT sessions_client_type_check CHECK (client_type IN ('web', 'android')),
        CONSTRAINT sessions_expiry_check CHECK (
            absolute_expires_at > created_at AND idle_expires_at <= absolute_expires_at
        ),
        CONSTRAINT sessions_revocation_check CHECK (
            (revoked_at IS NULL) = (revoked_reason IS NULL)
            AND (revoked_reason IS NULL OR revoked_reason IN (
                'sign_out', 'other_sessions_revoked', 'password_reset', 'password_change',
                'session_cap'
            ))
        )
    )
    """,
    """
    CREATE TABLE app_auth.account_tokens (
        id uuid PRIMARY KEY,
        account_id uuid NOT NULL REFERENCES app_auth.accounts (id) ON DELETE CASCADE,
        purpose text NOT NULL,
        seed bytea NOT NULL,
        token_hash bytea NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz NOT NULL,
        consumed_at timestamptz,
        superseded_at timestamptz,
        CONSTRAINT account_tokens_token_hash_key UNIQUE (token_hash),
        CONSTRAINT account_tokens_purpose_check CHECK (
            purpose IN ('email_verification', 'password_reset')
        ),
        CONSTRAINT account_tokens_seed_check CHECK (pg_catalog.octet_length(seed) = 32),
        CONSTRAINT account_tokens_token_hash_check CHECK (
            pg_catalog.octet_length(token_hash) = 32
        ),
        CONSTRAINT account_tokens_expiry_check CHECK (expires_at > created_at),
        CONSTRAINT account_tokens_single_outcome_check CHECK (
            consumed_at IS NULL OR superseded_at IS NULL
        )
    )
    """,
    """
    CREATE TABLE app_auth.rate_limits (
        action text NOT NULL,
        subject_kind text NOT NULL,
        subject_hmac bytea NOT NULL,
        window_seconds integer NOT NULL,
        window_start timestamptz NOT NULL,
        count integer NOT NULL,
        expires_at timestamptz NOT NULL,
        CONSTRAINT rate_limits_pkey PRIMARY KEY (
            action, subject_kind, subject_hmac, window_seconds, window_start
        ),
        CONSTRAINT rate_limits_action_check CHECK (action IN (
            'sign_in', 'registration', 'verification_resend', 'password_reset_request',
            'password_reset_completion', 'email_verification', 'password_change'
        )),
        CONSTRAINT rate_limits_subject_kind_check CHECK (
            subject_kind IN ('email', 'ip', 'email_ip', 'account')
        ),
        CONSTRAINT rate_limits_subject_hmac_check CHECK (
            pg_catalog.octet_length(subject_hmac) = 32
        ),
        CONSTRAINT rate_limits_window_check CHECK (
            window_seconds > 0 AND expires_at > window_start
        ),
        CONSTRAINT rate_limits_count_check CHECK (count > 0)
    )
    """,
    """
    CREATE TABLE app_auth.email_outbox (
        id uuid PRIMARY KEY,
        account_id uuid NOT NULL REFERENCES app_auth.accounts (id) ON DELETE CASCADE,
        template text NOT NULL,
        token_id uuid REFERENCES app_auth.account_tokens (id) ON DELETE CASCADE,
        status text NOT NULL DEFAULT 'pending',
        attempts integer NOT NULL DEFAULT 0,
        next_attempt_at timestamptz NOT NULL DEFAULT now(),
        lease_until timestamptz,
        last_error_class text,
        created_at timestamptz NOT NULL DEFAULT now(),
        sent_at timestamptz,
        CONSTRAINT email_outbox_template_check CHECK (template IN (
            'verify_email', 'reset_password', 'account_exists', 'password_changed'
        )),
        CONSTRAINT email_outbox_token_check CHECK (
            (template IN ('verify_email', 'reset_password')) = (token_id IS NOT NULL)
        ),
        CONSTRAINT email_outbox_status_check CHECK (
            status IN ('pending', 'sending', 'sent', 'dead')
        ),
        CONSTRAINT email_outbox_attempts_check CHECK (attempts >= 0),
        CONSTRAINT email_outbox_sent_check CHECK ((status = 'sent') = (sent_at IS NOT NULL)),
        CONSTRAINT email_outbox_error_class_check CHECK (
            last_error_class IS NULL OR last_error_class ~ '^[A-Za-z_][A-Za-z0-9_.]{0,127}$'
        )
    )
    """,
)

_INDEXES: Final = (
    # O20 purge of unverified accounts.
    "CREATE INDEX accounts_unverified_created_idx ON app_auth.accounts (created_at)"
    " WHERE email_verified_at IS NULL",
    # Active sessions per account: session cap (O1), revoke-all, revoke-others.
    "CREATE INDEX sessions_account_active_idx ON app_auth.sessions (account_id, created_at)"
    " WHERE revoked_at IS NULL",
    "CREATE INDEX sessions_absolute_expires_idx ON app_auth.sessions (absolute_expires_at)",
    # At most one live token per account and purpose (O6). Issuance supersedes the live
    # token first; a concurrent second issuance fails on this index.
    "CREATE UNIQUE INDEX account_tokens_live_key ON app_auth.account_tokens"
    " (account_id, purpose) WHERE consumed_at IS NULL AND superseded_at IS NULL",
    "CREATE INDEX account_tokens_expires_idx ON app_auth.account_tokens (expires_at)",
    "CREATE INDEX rate_limits_expires_idx ON app_auth.rate_limits (expires_at)",
    "CREATE INDEX email_outbox_due_idx ON app_auth.email_outbox (next_attempt_at)"
    " WHERE status IN ('pending', 'sending')",
    "CREATE INDEX email_outbox_account_idx ON app_auth.email_outbox (account_id)",
    "CREATE INDEX email_outbox_token_idx ON app_auth.email_outbox (token_id)",
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    _assert_preconditions(bind)

    for statement in _TABLES:
        op.execute(statement)
    for statement in _INDEXES:
        op.execute(statement)

    for table, (privileges, update_columns) in RUNTIME_GRANTS.items():
        op.execute(f"REVOKE ALL ON TABLE app_auth.{table} FROM PUBLIC")
        op.execute(f"REVOKE ALL ON TABLE app_auth.{table} FROM {RUNTIME}")
        op.execute(f"GRANT {', '.join(privileges)} ON TABLE app_auth.{table} TO {RUNTIME}")
        op.execute(
            f"GRANT UPDATE ({', '.join(update_columns)}) ON TABLE app_auth.{table} TO {RUNTIME}"
        )

    _assert_postconditions(bind)


def downgrade() -> None:
    raise NotImplementedError("Pebble migrations are forward-only; write a new revision.")


def _assert_preconditions(bind: Connection) -> None:
    identity = bind.execute(text("SELECT current_user, session_user")).one()
    if tuple(identity) != (OWNER, OWNER):
        raise RuntimeError(f"this revision must run as {OWNER}, not {tuple(identity)}")
    existing = bind.execute(
        text(
            "SELECT pg_catalog.count(*) FROM pg_catalog.pg_class AS c"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'app_auth'"
        )
    ).scalar_one()
    if existing:
        raise RuntimeError(f"app_auth must be empty before this revision (found {existing})")


def _assert_postconditions(bind: Connection) -> None:
    # Table-level privileges of every grantee other than the owner.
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
        for table, (privileges, _columns) in RUNTIME_GRANTS.items()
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
        for table, (_privileges, columns) in RUNTIME_GRANTS.items()
        for column in columns
    }
    if column_acl != expected_column_acl:
        raise RuntimeError(f"app_auth column privileges not as approved: {sorted(column_acl)}")

    tables = bind.execute(
        text(
            "SELECT c.relname, pg_catalog.pg_get_userbyid(c.relowner), c.relrowsecurity"
            " FROM pg_catalog.pg_class AS c"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'app_auth' AND c.relkind = 'r'"
        )
    ).tuples()
    found = {name: (owner, rls) for name, owner, rls in tables}
    if found != dict.fromkeys(RUNTIME_GRANTS, (OWNER, False)):
        raise RuntimeError(f"app_auth tables not owned by {OWNER} without RLS: {found}")
