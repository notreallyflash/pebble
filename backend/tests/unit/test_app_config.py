"""Application settings: runtime URL only, validated without ever echoing it (T2 Q5), and
the three independent authentication keys (T3 N5)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from app.config import (
    DEFAULT_CONNECT_TIMEOUT_SECONDS,
    DEFAULT_POOL_SIZE,
    DEFAULT_POOL_TIMEOUT_SECONDS,
    Settings,
    decode_key,
    load_settings,
)
from tests.settings_support import TEST_KEY_ENV, TEST_KEYS, make_settings

SENTINEL = "unit-test-password-must-never-appear-0123456789"
VALID = f"postgresql+psycopg://pebble_backend:{SENTINEL}@127.0.0.1:56433/pebble"


@pytest.fixture(autouse=True)
def _test_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    # Runs after the unit suite's autouse fixture has removed every PEBBLE_* variable.
    for name, value in TEST_KEY_ENV.items():
        monkeypatch.setenv(name, value)


def _error_text(excinfo: pytest.ExceptionInfo[ValidationError]) -> str:
    return str(excinfo.value)


def test_valid_runtime_url_and_approved_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PEBBLE_DATABASE_URL", VALID)
    settings = load_settings()
    assert settings.database_url.get_secret_value() == VALID
    assert (settings.db_pool_size, settings.db_pool_timeout_seconds) == (2, 5.0)
    assert (DEFAULT_POOL_SIZE, DEFAULT_POOL_TIMEOUT_SECONDS) == (2, 5.0)
    assert settings.db_connect_timeout_seconds == DEFAULT_CONNECT_TIMEOUT_SECONDS
    assert SENTINEL not in repr(settings)
    assert SENTINEL not in str(settings.model_dump())


def test_missing_database_url_is_refused() -> None:
    with pytest.raises(ValidationError) as excinfo:
        load_settings()
    assert "database_url" in _error_text(excinfo)
    assert "missing" in _error_text(excinfo)


@pytest.mark.parametrize(
    ("url", "message"),
    [
        (VALID.replace("postgresql+psycopg", "postgresql"), "driver"),
        (VALID.replace("postgresql+psycopg", "postgresql+asyncpg"), "driver"),
        (VALID.replace("postgresql+psycopg", "sqlite"), "driver"),
        (VALID.replace("pebble_backend", "pebble_owner"), "authenticate as pebble_backend"),
        (VALID.replace("pebble_backend", "postgres"), "authenticate as pebble_backend"),
        (VALID.replace("pebble_backend", "neondb_owner"), "authenticate as pebble_backend"),
        (VALID.replace(":56433", ":56432"), "not the direct PostgreSQL port 56432"),
        (f"postgresql+psycopg://pebble_backend:{SENTINEL}@127.0.0.1:56433", "must name a database"),
        (f"postgresql+psycopg://pebble_backend:{SENTINEL}@/pebble", "must name a host"),
        (f"not a url {SENTINEL}", "not a valid database URL"),
    ],
)
def test_invalid_runtime_urls_are_refused_without_echoing_them(
    monkeypatch: pytest.MonkeyPatch, url: str, message: str
) -> None:
    monkeypatch.setenv("PEBBLE_DATABASE_URL", url)
    with pytest.raises(ValidationError) as excinfo:
        load_settings()
    text = _error_text(excinfo)
    assert message in text
    assert SENTINEL not in text
    assert "127.0.0.1" not in text


def test_validation_errors_hide_the_input_even_for_direct_construction() -> None:
    with pytest.raises(ValidationError) as excinfo:
        make_settings(VALID.replace("pebble_backend", "pebble_owner"))
    assert SENTINEL not in _error_text(excinfo)
    assert "input_value" not in _error_text(excinfo)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PEBBLE_DB_POOL_SIZE", "0"),
        ("PEBBLE_DB_POOL_TIMEOUT_SECONDS", "0"),
        ("PEBBLE_DB_CONNECT_TIMEOUT_SECONDS", "0"),
    ],
)
def test_pool_bounds(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv("PEBBLE_DATABASE_URL", VALID)
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        load_settings()


def test_pool_values_are_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PEBBLE_DATABASE_URL", VALID)
    monkeypatch.setenv("PEBBLE_DB_POOL_SIZE", "4")
    monkeypatch.setenv("PEBBLE_DB_POOL_TIMEOUT_SECONDS", "1.5")
    settings = load_settings()
    assert (settings.db_pool_size, settings.db_pool_timeout_seconds) == (4, 1.5)


# ---------------------------------------------------------------- Q5: no owner URL


def test_settings_model_has_only_the_runtime_database_url() -> None:
    fields = set(Settings.model_fields)
    assert fields == {
        "database_url",
        "db_pool_size",
        "db_pool_timeout_seconds",
        "db_connect_timeout_seconds",
        "rate_limit_hmac_key",
        "email_token_key",
        "csrf_key",
        "hibp_enabled",
        "hibp_base_url",
        "web_origins",
        "smtp_host",
        "smtp_port",
        "smtp_security",
        "smtp_timeout_seconds",
        "mail_from",
        "web_base_url",
        "email_poll_interval_seconds",
        "maintenance_enabled",
        "maintenance_interval_seconds",
        "environment",
        "auth_worker_enabled",
    }
    assert not any("migration" in name or "owner" in name for name in fields)


def test_no_browser_origin_is_trusted_by_default() -> None:
    assert make_settings(VALID).web_origins == ()


def test_web_origins_are_read_comma_separated_and_deduplicated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PEBBLE_DATABASE_URL", VALID)
    monkeypatch.setenv(
        "PEBBLE_WEB_ORIGINS",
        "https://app.example.com, http://localhost:5173,https://app.example.com",
    )
    assert load_settings().web_origins == ("https://app.example.com", "http://localhost:5173")


@pytest.mark.parametrize(
    "origin",
    [
        "https://app.example.com",
        "https://app.example.com:8443",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://[::1]:5173",
    ],
)
def test_exact_origins_are_accepted(origin: str) -> None:
    assert make_settings(VALID, web_origins=(origin,)).web_origins == (origin,)


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "https://*.example.com",
        "https://app.example.com/",
        "https://app.example.com/path",
        "https://app.example.com?x=1",
        "https://user@app.example.com",
        "https://App.Example.com",
        "https://app.example.com:443",  # a browser never sends the default port
        "http://app.example.com",  # plain http only for loopback development
        "app.example.com",
        "null",
        "ftp://app.example.com",
        "https://app.example.com:99999",
    ],
)
def test_inexact_or_insecure_origins_are_refused(origin: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(VALID, web_origins=(origin,))


def test_migration_owner_url_in_the_environment_is_never_loaded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner_sentinel = "owner-secret-never-loaded-by-the-application-42"
    monkeypatch.setenv(
        "PEBBLE_MIGRATION_DATABASE_URL",
        f"postgresql+psycopg://pebble_owner:{owner_sentinel}@127.0.0.1:56432/pebble",
    )
    monkeypatch.setenv("PEBBLE_DATABASE_URL", VALID)
    settings = load_settings()
    dumped = settings.model_dump()
    assert owner_sentinel not in repr(dumped)
    assert not hasattr(settings, "migration_database_url")


def test_owner_url_cannot_be_passed_in_explicitly() -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate(
            {
                "database_url": VALID,
                "migration_database_url": (
                    "postgresql+psycopg://pebble_owner:x@127.0.0.1:56432/pebble"
                ),
            }
        )


def test_settings_never_read_a_dotenv_or_secrets_file() -> None:
    config = Settings.model_config
    assert config.get("env_file") is None
    assert config.get("secrets_dir") is None
    assert config.get("env_prefix") == "PEBBLE_"
    assert config.get("extra") == "forbid"


def test_settings_ignore_a_dotenv_file_in_the_working_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in (".env", ".env.local"):
        (tmp_path / name).write_text(f"PEBBLE_DATABASE_URL={VALID}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValidationError):
        load_settings()


@pytest.mark.parametrize(
    "query",
    [
        "port=56432",
        "host=127.0.0.1",
        "options=-c%20statement_timeout%3D0",
        "application_name=x",
        "user=pebble_owner",
        "sslmode=require&options=-c%20lock_timeout%3D0",
    ],
)
def test_url_query_cannot_redirect_or_reconfigure_the_connection(
    monkeypatch: pytest.MonkeyPatch, query: str
) -> None:
    monkeypatch.setenv("PEBBLE_DATABASE_URL", f"{VALID}?{query}")
    with pytest.raises(ValidationError) as excinfo:
        load_settings()
    assert "query may only set" in str(excinfo.value)
    assert SENTINEL not in str(excinfo.value)


def test_tls_query_options_are_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PEBBLE_DATABASE_URL", f"{VALID}?sslmode=require&channel_binding=require")
    assert load_settings().database_url.get_secret_value().endswith("channel_binding=require")


# ------------------------------------------------------------- N5: authentication keys

KEY_ENV_NAMES = ("PEBBLE_RATE_LIMIT_HMAC_KEY", "PEBBLE_EMAIL_TOKEN_KEY", "PEBBLE_CSRF_KEY")


def test_keys_load_from_the_environment_as_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PEBBLE_DATABASE_URL", VALID)
    settings = load_settings()
    for name in ("rate_limit_hmac_key", "email_token_key", "csrf_key"):
        value = getattr(settings, name)
        assert isinstance(value, SecretStr)
        assert len(decode_key(value)) == 32
        assert TEST_KEYS[name] not in repr(settings)
        assert TEST_KEYS[name] not in str(settings.model_dump())


@pytest.mark.parametrize("missing", KEY_ENV_NAMES)
def test_startup_fails_when_a_key_is_missing(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    monkeypatch.setenv("PEBBLE_DATABASE_URL", VALID)
    monkeypatch.delenv(missing)
    with pytest.raises(ValidationError) as excinfo:
        load_settings()
    assert missing.removeprefix("PEBBLE_").lower() in _error_text(excinfo)
    assert "missing" in _error_text(excinfo)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("c2hvcnQta2V5LW9ubHktMjMtYnl0ZXM", "at least 32 bytes"),  # 23 bytes
        ("A" * 43, "does not look random"),
        ("not base64! " + "x" * 40, "URL-safe base64"),
        ("abc+def/" * 6, "URL-safe base64"),  # standard alphabet, not URL-safe
        ("", "URL-safe base64"),
        ("Qd3m6-E6bmUUHkOdrEOpO0okgA5KGes5jmWtyCFu0R0\n", "URL-safe base64"),
    ],
)
@pytest.mark.parametrize("name", KEY_ENV_NAMES)
def test_short_or_malformed_keys_are_refused_without_echoing_them(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, message: str
) -> None:
    monkeypatch.setenv("PEBBLE_DATABASE_URL", VALID)
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError) as excinfo:
        load_settings()
    assert message in _error_text(excinfo)
    if value:
        assert value not in _error_text(excinfo)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("rate_limit_hmac_key", "email_token_key"),
        ("email_token_key", "csrf_key"),
        ("rate_limit_hmac_key", "csrf_key"),
    ],
)
def test_keys_must_be_independent(first: str, second: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        make_settings(VALID, **{second: SecretStr(TEST_KEYS[first])})
    assert "must all be different" in _error_text(excinfo)
    assert TEST_KEYS[first] not in _error_text(excinfo)


def test_padded_and_unpadded_keys_decode_identically() -> None:
    unpadded = TEST_KEYS["csrf_key"]
    padded = unpadded + "="
    assert decode_key(SecretStr(unpadded)) == decode_key(SecretStr(padded))
    assert len(decode_key(SecretStr(padded))) == 32


def test_breached_password_check_defaults_and_https_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PEBBLE_DATABASE_URL", VALID)
    settings = load_settings()
    assert settings.hibp_enabled is True
    assert settings.hibp_base_url == "https://api.pwnedpasswords.com"
    for bad in (
        "http://api.pwnedpasswords.com",
        "https://user:pw@api.pwnedpasswords.com",
        "https://api.pwnedpasswords.com/?x=1",
        "ftp://example.com",
    ):
        with pytest.raises(ValidationError):
            make_settings(VALID, hibp_base_url=bad)


# ------------------------------------------------------------------ B3: email settings


def test_email_is_disabled_without_an_smtp_host() -> None:
    settings = make_settings(VALID)
    assert settings.smtp_host is None
    assert settings.smtp_security == "starttls" and settings.smtp_port == 587


def test_mailpit_settings_are_accepted() -> None:
    settings = make_settings(
        VALID,
        smtp_host="127.0.0.1",
        smtp_port=56434,
        smtp_security="none",
        mail_from="no-reply@pebble.example.com",
        web_base_url="http://localhost:5173",
    )
    assert (settings.smtp_host, settings.smtp_port) == ("127.0.0.1", 56434)


@pytest.mark.parametrize(
    "overrides",
    [
        # An SMTP host needs both the sender and the Web origin for links.
        {
            "smtp_host": "127.0.0.1",
            "smtp_security": "none",
            "web_base_url": "http://localhost:5173",
        },
        {
            "smtp_host": "127.0.0.1",
            "smtp_security": "none",
            "mail_from": "no-reply@pebble.example.com",
        },
        # No TLS only for loopback.
        {
            "smtp_host": "smtp.example.com",
            "smtp_security": "none",
            "mail_from": "no-reply@pebble.example.com",
            "web_base_url": "https://app.example.com",
        },
        {"smtp_host": "smtp.example.com\r\nRCPT TO:x"},
        {"smtp_security": "plaintext"},
        {"mail_from": "Pebble <no-reply@pebble.example.com>"},
        {"mail_from": " no-reply@pebble.example.com"},
        # Links are built from an exact origin: no path, query, fragment or plain http.
        {"web_base_url": "https://app.example.com/path"},
        {"web_base_url": "https://app.example.com/?x=1"},
        {"web_base_url": "http://app.example.com"},
        {"web_base_url": "https://*.example.com"},
    ],
)
def test_invalid_email_settings_are_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make_settings(VALID, **overrides)


def test_maintenance_runs_by_default_but_not_in_test_settings() -> None:
    assert Settings.model_fields["maintenance_enabled"].default is True
    assert make_settings(VALID).maintenance_enabled is False


# ---------------------------------------------------------------- D3: background worker


def test_the_worker_setting_is_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PEBBLE_DATABASE_URL", VALID)
    assert load_settings().auth_worker_enabled is True
    monkeypatch.setenv("PEBBLE_AUTH_WORKER_ENABLED", "false")
    with pytest.raises(ValidationError, match="auth_worker_enabled"):
        load_settings()  # production by default: refused
    monkeypatch.setenv("PEBBLE_ENVIRONMENT", "test")
    settings = load_settings()
    assert (settings.environment, settings.auth_worker_enabled) == ("test", False)


def test_an_unknown_environment_is_refused() -> None:
    with pytest.raises(ValidationError):
        make_settings(VALID, environment="staging")
