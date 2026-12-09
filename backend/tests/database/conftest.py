"""Fixtures for the database security suite.

Every test authenticates as a REAL login role over a real connection:

* ``owner_engine``   pebble_owner over the direct PostgreSQL port (catalog/owner checks).
* ``runtime_engine`` pebble_backend through PgBouncer (transaction pooling).

No test uses SET ROLE as a stand-in for logging in as pebble_backend. The URLs come from
``npm run db:test`` (infra/local/dbctl.py), which reads the Git-ignored local secrets and
hands them to pytest only through the process environment.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator

import pytest
from sqlalchemy import URL, Engine, create_engine, make_url
from sqlalchemy.pool import NullPool

OWNER_URL_ENV = "PEBBLE_TEST_OWNER_URL"
RUNTIME_URL_ENV = "PEBBLE_TEST_RUNTIME_URL"
POOLER_RESTARTED_ENV = "PEBBLE_TEST_POOLER_RESTARTED_AT"

OWNER = "pebble_owner"
RUNTIME = "pebble_backend"


def _required_env(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        pytest.fail(
            f"{name} is not set. Run the database suite with `npm run db:test`.",
            pytrace=False,
        )
    return value


def make_engine(url: URL | str) -> Engine:
    """Engine without client-side pooling: every connect() is a new client connection.

    prepare_threshold=None: no server-side prepared statements (transaction pooling).
    """
    return create_engine(
        url,
        poolclass=NullPool,
        connect_args={"prepare_threshold": None, "connect_timeout": 10},
    )


@pytest.fixture(scope="session")
def engine_factory() -> Callable[[URL], Engine]:
    return make_engine


@pytest.fixture(scope="session")
def owner_url() -> URL:
    url = make_url(_required_env(OWNER_URL_ENV))
    assert url.username == OWNER
    return url


@pytest.fixture(scope="session")
def runtime_url() -> URL:
    url = make_url(_required_env(RUNTIME_URL_ENV))
    assert url.username == RUNTIME
    return url


@pytest.fixture(scope="session")
def pooler_restarted_at() -> str:
    return _required_env(POOLER_RESTARTED_ENV)


@pytest.fixture(scope="session")
def owner_engine(owner_url: URL) -> Iterator[Engine]:
    engine = make_engine(owner_url)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def runtime_engine(runtime_url: URL) -> Iterator[Engine]:
    engine = make_engine(runtime_url)
    yield engine
    engine.dispose()
