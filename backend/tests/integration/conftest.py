"""Fixtures for the application integration suite (T2).

Run with ``npm run db:test`` or ``npm run db:check`` (infra/local/dbctl.py), which hand the
URLs to pytest through the process environment only:

* ``PEBBLE_DATABASE_URL``   the application's own runtime setting: pebble_backend via PgBouncer;
* ``PEBBLE_TEST_OWNER_URL`` pebble_owner on the direct port, for negative guard tests and for
  observing commits from outside (LISTEN, advisory locks). It is in this test process's
  environment, but application code never reads it (no settings field; unit-tested).

These tests never create tables or run migrations in the ``pebble`` database
(``test_auth_migration_upgrade.py`` migrates a throwaway database of its own). The T2
lifecycle tests write nothing: commit versus rollback is observed with NOTIFY, which is
delivered only when the sending transaction commits and leaves nothing behind. The T3
authentication tests commit rows in ``app_auth`` as the runtime role (random
``@example.com`` accounts, their sessions, and rate-limit rows for random test IPs) and
delete exactly those rows afterwards.
"""

from __future__ import annotations

import os
import re
from collections.abc import Generator, Iterator

import pytest
from sqlalchemy import URL, Engine, create_engine, make_url
from sqlalchemy.pool import NullPool

from app.config import Settings
from tests.b3_support import (  # noqa: F401 - shared B3 fixtures
    b3,
    b3_db,
    captured,
    foreign_rows_fenced,
)
from tests.finance_support import server_today  # noqa: F401 - shared M5 fixture
from tests.settings_support import make_settings
from tests.spaces_support import people  # noqa: F401 - shared M4 fixture

APP_URL_ENV = "PEBBLE_DATABASE_URL"
OWNER_URL_ENV = "PEBBLE_TEST_OWNER_URL"
# PgBouncer's pinned address on the pebble-local network (compose.yaml, pg_hba.conf).
PGBOUNCER_ADDRESS = "10.213.88.10"


class SecretUrl(str):
    """A URL string holding a password: an ordinary ``str`` to the code under test, but
    redacted in ``repr()``, which is what pytest prints for a failing test's arguments."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "'<database URL redacted>'"


def pytest_assertrepr_compare(left: object, right: object) -> list[str] | None:
    """pytest explains a failed string comparison from the raw text, not from ``repr()``."""
    if isinstance(left, SecretUrl) or isinstance(right, SecretUrl):
        return ["comparison with a database URL (values redacted)"]
    return None


# Database credentials as drivers and SQLAlchemy render them: libpq connection strings,
# connect() keyword arguments, and URLs. Matching the form also covers shortened values.
_CREDENTIAL = re.compile(
    r"(user=pebble_\w+ password=|'user': 'pebble_\w+', 'password': '|://pebble_\w+:)[^\s'@]+"
)


def _redact(value: str) -> str:
    value = _CREDENTIAL.sub(r"\1***", value)
    for name in (APP_URL_ENV, OWNER_URL_ENV):
        raw = os.environ.get(name)
        password = make_url(raw).password if raw else None
        if password:
            value = value.replace(password, "***")
    return value


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport() -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Keep database passwords out of failure output. A failed connection puts them in the
    driver's own arguments, which no fixture can redact. A report that would show one
    becomes redacted plain text; every other report is left as it is."""
    report = yield
    shown = str(report.longrepr) if report.longrepr is not None else ""
    if _redact(shown) != shown:
        report.longrepr = _redact(shown)
    report.sections = [(title, _redact(content)) for title, content in report.sections]
    return report


def _required_env(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        pytest.fail(
            f"{name} is not set. Run the integration suite with `npm run db:test`.",
            pytrace=False,
        )
    return value


@pytest.fixture(scope="session")
def pgbouncer_address() -> str:
    return PGBOUNCER_ADDRESS


@pytest.fixture(scope="session")
def app_database_url() -> str:
    url = make_url(_required_env(APP_URL_ENV))
    assert url.username == "pebble_backend"
    return SecretUrl(url.render_as_string(hide_password=False))


@pytest.fixture(scope="session")
def owner_url() -> URL:
    url = make_url(_required_env(OWNER_URL_ENV))
    assert url.username == "pebble_owner"
    return url


@pytest.fixture
def settings(app_database_url: str) -> Settings:
    return make_settings(app_database_url)


@pytest.fixture
def owner_engine(owner_url: URL) -> Iterator[Engine]:
    engine = create_engine(
        owner_url,
        poolclass=NullPool,
        connect_args={"prepare_threshold": None, "connect_timeout": 10},
    )
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def _no_background_worker_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """An app built from the environment (``load_settings()``) must not start the worker:
    it would process every stored request and run the global maintenance pass on rows other
    tests own. Tests that need a pass run it themselves, restricted to their own rows."""
    monkeypatch.setenv("PEBBLE_ENVIRONMENT", "test")
    monkeypatch.setenv("PEBBLE_AUTH_WORKER_ENABLED", "false")
    monkeypatch.setenv("PEBBLE_MAINTENANCE_ENABLED", "false")
