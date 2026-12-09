"""Alembic environment for Pebble.

Policy (docs/architecture/architecture-transition-2026-12-08.md, O14):

* Online only, over the DIRECT PostgreSQL connection, authenticated as pebble_owner.
  Never through PgBouncer and never as the platform administrator or pebble_backend.
* The version table lives in the pebble_migrations schema, which the runtime role
  cannot use.
* One transaction per revision. Every revision sets its own ``SET LOCAL lock_timeout``.
* Forward-only: every ``downgrade()`` raises ``NotImplementedError``.
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection, create_engine, make_url, text
from sqlalchemy.pool import NullPool

MIGRATION_URL_ENV = "PEBBLE_MIGRATION_DATABASE_URL"
MIGRATION_ROLE = "pebble_owner"
VERSION_TABLE_SCHEMA = "pebble_migrations"
LOCAL_POOLER_PORT = 56433

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def _migration_url() -> str:
    raw = os.environ.get(MIGRATION_URL_ENV, "")
    if not raw:
        raise RuntimeError(
            f"{MIGRATION_URL_ENV} is not set. Run migrations with `npm run db:migrate`."
        )
    url = make_url(raw)
    if url.username != MIGRATION_ROLE:
        raise RuntimeError(f"migrations must authenticate as {MIGRATION_ROLE}")
    host = url.host or ""
    if url.port == LOCAL_POOLER_PORT or "-pooler" in host:
        raise RuntimeError("migrations must use the direct PostgreSQL URL, not a pooler")
    return raw


def _verify_session(connection: Connection) -> None:
    row = connection.execute(
        text(
            "SELECT current_user, session_user, r.rolsuper"
            " FROM pg_catalog.pg_roles AS r WHERE r.rolname = current_user"
        )
    ).one()
    if (row.current_user, row.session_user, row.rolsuper) != (
        MIGRATION_ROLE,
        MIGRATION_ROLE,
        False,
    ):
        raise RuntimeError(f"connected identity is not a non-superuser {MIGRATION_ROLE}")
    connection.rollback()


def run_migrations_offline() -> None:
    raise RuntimeError("Offline (--sql) migrations are not supported for Pebble.")


def run_migrations_online() -> None:
    engine = create_engine(
        _migration_url(),
        poolclass=NullPool,
        connect_args={"prepare_threshold": None, "application_name": "pebble-alembic"},
    )
    try:
        with engine.connect() as connection:
            _verify_session(connection)
            context.configure(
                connection=connection,
                target_metadata=None,
                version_table_schema=VERSION_TABLE_SCHEMA,
                transaction_per_migration=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
