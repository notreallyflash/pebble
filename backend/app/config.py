"""Application settings, read only from ``PEBBLE_*`` environment variables.

Rules (docs/architecture/architecture-transition-2026-12-08.md §5.1, §7, T2 decisions):

* The application holds ONE database URL: the runtime URL, which must authenticate as
  ``pebble_backend`` through the pooler. It never holds, loads or exposes the migration
  owner's URL (``PEBBLE_MIGRATION_DATABASE_URL``); Alembic reads that one itself.
* No ``env_file``: settings never come from a dotenv file. In particular
  ``backend/.env.local`` holds retired Supabase credentials and must never be read.
* No credentials and no hosted defaults in code. ``database_url`` is required.
* Validation errors never echo the URL (``SecretStr`` plus ``hide_input_in_errors``).
"""

from __future__ import annotations

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import make_url
from sqlalchemy.exc import ArgumentError

RUNTIME_ROLE = "pebble_backend"
RUNTIME_DRIVER = "postgresql+psycopg"
# The local stack's direct PostgreSQL port (infra/local/dbctl.py, compose.yaml). The runtime
# role is refused there by pg_hba.conf as well; the settings refuse it first.
LOCAL_DIRECT_PORT = 56432

# Q2 (approved 2026-12-09): the local default matches PgBouncer's two server connections.
DEFAULT_POOL_SIZE = 2
DEFAULT_POOL_TIMEOUT_SECONDS = 5.0
DEFAULT_CONNECT_TIMEOUT_SECONDS = 10
# Only TLS options may appear in the URL's query. Others (``host``, ``port``, ``options``,
# ``application_name``, ...) could redirect the connection past the pooler or override the
# role's timeouts, so they are refused.
ALLOWED_URL_QUERY = frozenset({"sslmode", "sslrootcert", "channel_binding"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PEBBLE_",
        env_file=None,
        secrets_dir=None,
        extra="forbid",
        hide_input_in_errors=True,
        frozen=True,
    )

    # Runtime URL: postgresql+psycopg://pebble_backend:...@<pooler>/<database>
    database_url: SecretStr
    db_pool_size: int = Field(default=DEFAULT_POOL_SIZE, ge=1, le=100)
    db_pool_timeout_seconds: float = Field(default=DEFAULT_POOL_TIMEOUT_SECONDS, gt=0, le=60)
    db_connect_timeout_seconds: int = Field(default=DEFAULT_CONNECT_TIMEOUT_SECONDS, ge=1, le=60)

    @field_validator("database_url")
    @classmethod
    def _runtime_url_only(cls, value: SecretStr) -> SecretStr:
        # Messages name the rule that failed and never include the URL.
        try:
            url = make_url(value.get_secret_value())
        except ArgumentError:
            raise ValueError("database_url is not a valid database URL") from None
        if url.drivername != RUNTIME_DRIVER:
            raise ValueError(f"database_url must use the {RUNTIME_DRIVER} driver")
        if url.username != RUNTIME_ROLE:
            raise ValueError(f"database_url must authenticate as {RUNTIME_ROLE}")
        if not url.host:
            raise ValueError("database_url must name a host")
        if not url.database:
            raise ValueError("database_url must name a database")
        unexpected = sorted(set(url.query) - ALLOWED_URL_QUERY)
        if unexpected:
            raise ValueError(
                f"database_url query may only set {sorted(ALLOWED_URL_QUERY)}; "
                f"refused: {unexpected}"
            )
        if url.port == LOCAL_DIRECT_PORT:
            raise ValueError(
                f"database_url must use the pooler, not the direct PostgreSQL port "
                f"{LOCAL_DIRECT_PORT}"
            )
        return value


def load_settings() -> Settings:
    """Read the settings from ``PEBBLE_*`` environment variables (the only source)."""
    # database_url is supplied by the environment, which mypy cannot see.
    return Settings()  # type: ignore[call-arg]
