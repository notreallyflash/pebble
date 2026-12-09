"""Application settings: runtime URL only, validated without ever echoing it (T2 Q5)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from app.config import (
    DEFAULT_CONNECT_TIMEOUT_SECONDS,
    DEFAULT_POOL_SIZE,
    DEFAULT_POOL_TIMEOUT_SECONDS,
    Settings,
    load_settings,
)

SENTINEL = "unit-test-password-must-never-appear-0123456789"
VALID = f"postgresql+psycopg://pebble_backend:{SENTINEL}@127.0.0.1:56433/pebble"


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
        Settings(database_url=SecretStr(VALID.replace("pebble_backend", "pebble_owner")))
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
    }
    assert not any("migration" in name or "owner" in name for name in fields)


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
