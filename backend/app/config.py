"""Application settings, read only from ``PEBBLE_*`` environment variables.

Rules (docs/architecture/architecture-transition-2026-12-08.md §5.1, §7, T2 decisions):

* The application holds ONE database URL: the runtime URL, which must authenticate as
  ``pebble_backend`` through the pooler. It never holds, loads or exposes the migration
  owner's URL (``PEBBLE_MIGRATION_DATABASE_URL``); Alembic reads that one itself.
* No ``env_file``: settings never come from a dotenv file. In particular
  ``backend/.env.local`` holds retired Supabase credentials and must never be read.
* No credentials and no hosted defaults in code. ``database_url`` is required.
* Validation errors never echo the URL (``SecretStr`` plus ``hide_input_in_errors``).

Authentication keys (T3 decision N5): three independent secrets, each the URL-safe base64
encoding of at least 32 random bytes (``secrets.token_urlsafe(32)`` produces one):

* ``PEBBLE_RATE_LIMIT_HMAC_KEY`` pseudonymises rate-limit subjects (email, IP, account);
* ``PEBBLE_EMAIL_TOKEN_KEY`` derives email verification and reset tokens from stored seeds;
* ``PEBBLE_CSRF_KEY`` derives the per-session CSRF token.

All three are required: startup fails when one is missing, malformed, shorter than 32
bytes, or equal to another. They are never logged or echoed. Rotating a key invalidates
what it protects (outstanding email tokens, CSRF tokens, current rate-limit windows); there
is no rotation mechanism in the MVP.
"""

from __future__ import annotations

import base64
import binascii
import re
from typing import Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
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

# N5: minimum decoded length of each authentication key.
MIN_KEY_BYTES = 32
_URLSAFE_BASE64 = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")
KEY_FIELDS = ("rate_limit_hmac_key", "email_token_key", "csrf_key")
# O3: Have I Been Pwned Pwned Passwords range API (k-anonymity).
DEFAULT_HIBP_BASE_URL = "https://api.pwnedpasswords.com"


def decode_key(value: SecretStr) -> bytes:
    """The raw key bytes of an authentication key (validated by ``Settings``)."""
    text = value.get_secret_value()
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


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

    # N5: authentication keys (URL-safe base64, at least 32 bytes each, all different).
    rate_limit_hmac_key: SecretStr
    email_token_key: SecretStr
    csrf_key: SecretStr

    # O3: breached-password range check. Enabled by default; tests use a stub.
    hibp_enabled: bool = True
    hibp_base_url: str = DEFAULT_HIBP_BASE_URL

    @field_validator(*KEY_FIELDS)
    @classmethod
    def _key_is_long_and_random_looking(cls, value: SecretStr) -> SecretStr:
        # Messages never include the value.
        text = value.get_secret_value()
        if not _URLSAFE_BASE64.fullmatch(text):
            raise ValueError("must be URL-safe base64 (for example secrets.token_urlsafe(32))")
        try:
            raw = decode_key(value)
        except (binascii.Error, ValueError):
            raise ValueError("must be URL-safe base64") from None
        if len(raw) < MIN_KEY_BYTES:
            raise ValueError(f"must decode to at least {MIN_KEY_BYTES} bytes")
        if len(set(raw)) < 8:
            raise ValueError("does not look random")
        return value

    @field_validator("hibp_base_url")
    @classmethod
    def _hibp_https_only(cls, value: str) -> str:
        if _https_url_or_none(value) is None:
            raise ValueError("hibp_base_url must be an https:// URL without credentials")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _keys_are_independent(self) -> Self:
        raw = [decode_key(getattr(self, name)) for name in KEY_FIELDS]
        if len(set(raw)) != len(raw):
            raise ValueError("the authentication keys must all be different")
        return self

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


def _https_url_or_none(value: str) -> str | None:
    """``value`` if it is a plain https URL (no credentials, query or fragment), else None."""
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname:
        return None
    if parts.username or parts.password or parts.query or parts.fragment:
        return None
    return value


def load_settings() -> Settings:
    """Read the settings from ``PEBBLE_*`` environment variables (the only source)."""
    # The required fields come from the environment, which mypy cannot see.
    return Settings()  # type: ignore[call-arg]
