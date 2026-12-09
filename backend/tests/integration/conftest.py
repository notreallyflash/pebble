"""Fixtures for the application integration suite (T2).

Run with ``npm run db:test`` or ``npm run db:check`` (infra/local/dbctl.py), which hand the
URLs to pytest through the process environment only:

* ``PEBBLE_DATABASE_URL``   the application's own runtime setting: pebble_backend via PgBouncer;
* ``PEBBLE_TEST_OWNER_URL`` pebble_owner on the direct port, for negative guard tests and for
  observing commits from outside (LISTEN, advisory locks). It is in this test process's
  environment, but application code never reads it (no settings field; unit-tested).

These tests never create tables or run migrations. The T2 lifecycle tests write nothing:
commit versus rollback is observed with NOTIFY, which is delivered only when the sending
transaction commits and leaves nothing behind. The T3 authentication tests commit rows in
``app_auth`` as the runtime role (random ``@example.com`` accounts, their sessions, and
rate-limit rows for random test IPs) and delete exactly those rows afterwards.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import URL, Engine, create_engine, make_url
from sqlalchemy.pool import NullPool

from app.config import Settings
from tests.settings_support import make_settings

APP_URL_ENV = "PEBBLE_DATABASE_URL"
OWNER_URL_ENV = "PEBBLE_TEST_OWNER_URL"
# PgBouncer's pinned address on the pebble-local network (compose.yaml, pg_hba.conf).
PGBOUNCER_ADDRESS = "10.213.88.10"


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
    return url.render_as_string(hide_password=False)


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
