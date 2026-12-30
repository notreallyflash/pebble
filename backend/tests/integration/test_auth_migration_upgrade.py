"""Upgrading a database that already holds pending registrations (``7c1f0b9a52de``).

The suites otherwise only see revisions applied to an empty database. Here a throwaway
database is created next to ``pebble`` in the same local cluster, prepared with the real
bootstrap SQL and migrated by Alembic to ``3d86e34029a5`` (registration still took a
password). Rows as that version left them are committed, the upgrade is applied, and the
current services finish both registrations. The ``pebble`` database is never touched, and the
throwaway database is dropped afterwards.

Limit: ``pg_hba.conf`` and PgBouncer admit ``pebble_backend`` to ``pebble`` only, so the
services run here as ``pebble_owner`` over the direct port. The runtime role's privileges
after the upgrade are checked by the revision's own postconditions, and its behaviour at head
by the rest of the suites.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import secrets
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Connection, Engine, create_engine, text
from sqlalchemy.pool import NullPool

from app.auth.crypto import derive_email_token
from app.auth.registration import check_verification_link, create_password
from app.auth.runtime import AuthRuntime
from app.auth.sign_in import sign_in
from app.errors import Problem
from tests.auth_support import FAST_HASHER, PASSWORD, insert_account, unique_email
from tests.b3_support import NEW_PASSWORD, insert_token, new_ip, process_requests
from tests.settings_support import make_settings

REPO_ROOT = Path(__file__).resolve().parents[3]
BEFORE = "3d86e34029a5"
AFTER = "7c1f0b9a52de"
TABLES = (
    "accounts",
    "password_credentials",
    "sessions",
    "account_tokens",
    "rate_limits",
    "email_outbox",
    "auth_requests",
)


def _load_dbctl() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "pebble_dbctl_upgrade", REPO_ROOT / "infra" / "local" / "dbctl.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@dataclasses.dataclass(frozen=True)
class Scratch:
    """The throwaway database, reached as its owner."""

    url: URL
    engine: Engine

    def upgrade(self, revision: str) -> None:
        config = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
        config.attributes["configure_logger"] = False  # keep pytest's log capture
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv(
                "PEBBLE_MIGRATION_DATABASE_URL", self.url.render_as_string(hide_password=False)
            )
            command.upgrade(config, revision)

    def rows(self, sql: str, **values: Any) -> list[Any]:
        with self.engine.begin() as connection:
            return list(connection.execute(text(sql), values))

    def revision(self) -> str:
        ((version,),) = self.rows("SELECT version_num FROM pebble_migrations.alembic_version")
        return str(version)


@pytest.fixture
def scratch(owner_url: URL) -> Iterator[Scratch]:
    dbctl = _load_dbctl()
    name = f"pebble_upgrade_{secrets.token_hex(6)}"
    dbctl.psql_admin("-v", f"name={name}", stdin=b'CREATE DATABASE :"name";')
    try:
        # psql uses the last -d: the bootstrap runs in the new database.
        dbctl.psql_admin("-d", name, "-1", "-f", "-", stdin=dbctl.BOOTSTRAP_SQL.read_bytes())
        url = owner_url.set(database=name)
        engine = create_engine(
            url,
            poolclass=NullPool,
            hide_parameters=True,
            connect_args={"prepare_threshold": None, "connect_timeout": 10},
        )
        try:
            yield Scratch(url, engine)
        finally:
            engine.dispose()
    finally:
        dbctl.psql_admin("-v", f"name={name}", stdin=b'DROP DATABASE :"name" WITH (FORCE);')


@dataclasses.dataclass(frozen=True)
class Seeded:
    """What the previous version left behind when it was stopped."""

    db: Scratch
    runtime: AuthRuntime
    waiting_email: str  # a stored registration the worker had not processed: no account yet
    waiting_id: uuid.UUID
    linked_email: str  # a processed registration: unverified account with a live link
    linked_id: uuid.UUID
    token: str


def _insert_waiting(connection: Connection, email: str) -> uuid.UUID:
    request_id = uuid.uuid4()
    connection.execute(
        text(
            "INSERT INTO app_auth.auth_requests (id, kind, email, password_hash, expires_at)"
            " VALUES (:id, 'registration', :email, :hash, now() + interval '24 hours')"
        ),
        {"id": request_id, "email": email, "hash": FAST_HASHER.hash(PASSWORD)},
    )
    return request_id


@pytest.fixture
def seeded(scratch: Scratch, app_database_url: str) -> Seeded:
    scratch.upgrade(BEFORE)
    assert scratch.revision() == BEFORE
    runtime = AuthRuntime.from_settings(make_settings(app_database_url), hasher=FAST_HASHER)
    waiting_email, linked_email = unique_email("waiting"), unique_email("linked")
    with scratch.engine.begin() as connection:
        waiting_id = _insert_waiting(connection, waiting_email)
        # That version stored the submitted password with the unverified account.
        linked_id = insert_account(connection, email=linked_email, verified=False)
        token_id, token = insert_token(
            connection, runtime.email_token_key, linked_id, "email_verification"
        )
        connection.execute(
            text(
                "INSERT INTO app_auth.email_outbox (id, account_id, template, token_id)"
                " VALUES (:id, :account_id, 'verify_email', :token_id)"
            ),
            {"id": uuid.uuid4(), "account_id": linked_id, "token_id": token_id},
        )
    return Seeded(scratch, runtime, waiting_email, waiting_id, linked_email, linked_id, token)


def _snapshot(db: Scratch) -> dict[str, list[Any]]:
    """Every row of every table, without the column the upgrade removes."""
    result = {}
    for table in TABLES:
        removed = "password_hash" if table == "auth_requests" else ""
        result[table] = [
            row.data
            for row in db.rows(
                "SELECT to_jsonb(t) - CAST(:removed AS text) AS data"  # noqa: S608 - fixed names
                f" FROM app_auth.{table} AS t"
                " ORDER BY to_jsonb(t)::text",
                removed=removed,
            )
        ]
    return result


def _request_shape(db: Scratch) -> tuple[set[str], set[str]]:
    columns = db.rows(
        "SELECT attname::text FROM pg_catalog.pg_attribute"
        " WHERE attrelid = 'app_auth.auth_requests'::regclass"
        " AND attnum > 0 AND NOT attisdropped"
    )
    checks = db.rows(
        "SELECT conname::text FROM pg_catalog.pg_constraint"
        " WHERE conrelid = 'app_auth.auth_requests'::regclass AND contype = 'c'"
    )
    return {c for (c,) in columns}, {c for (c,) in checks}


def _assert_only_new_password_signs_in(state: Seeded, email: str, account_id: uuid.UUID) -> None:
    """The password submitted before the upgrade is refused; the one chosen now works."""
    engine, runtime = state.db.engine, state.runtime
    with pytest.raises(Problem) as refused:
        sign_in(engine, runtime, email=email, password=PASSWORD, ip=new_ip(), client_type="android")
    assert refused.value.status == 401
    result = sign_in(
        engine, runtime, email=email, password=NEW_PASSWORD, ip=new_ip(), client_type="android"
    )
    assert result.account_id == account_id


def test_upgrade_removes_only_the_stored_hash(seeded: Seeded) -> None:
    db = seeded.db
    columns, checks = _request_shape(db)
    assert "password_hash" in columns
    assert {"auth_requests_payload_check", "auth_requests_hash_check"} <= checks
    ((stored,),) = db.rows(
        "SELECT password_hash FROM app_auth.auth_requests WHERE id = :id", id=seeded.waiting_id
    )
    assert stored.startswith("$argon2id$")
    before = _snapshot(db)
    assert [len(before[t]) for t in ("accounts", "account_tokens", "auth_requests")] == [1, 1, 1]

    db.upgrade(AFTER)

    assert db.revision() == AFTER
    assert _request_shape(db) == (
        columns - {"password_hash"},
        checks - {"auth_requests_payload_check", "auth_requests_hash_check"},
    )
    assert _snapshot(db) == before


def test_a_registration_waiting_during_the_upgrade_can_be_completed(seeded: Seeded) -> None:
    db, runtime = seeded.db, seeded.runtime
    db.upgrade("heads")

    report = process_requests(db.engine, runtime.email_token_key, [seeded.waiting_id])
    assert (report.completed, report.retried, report.given_up) == (1, 0, 0)
    assert db.rows("SELECT id FROM app_auth.auth_requests") == []
    ((account_id, verified_at, credentials),) = db.rows(
        "SELECT a.id, a.email_verified_at, (SELECT count(*) FROM app_auth.password_credentials"
        " AS c WHERE c.account_id = a.id) FROM app_auth.accounts AS a"
        " WHERE a.email = CAST(:email AS public.citext)",
        email=seeded.waiting_email,
    )
    # The hash stored with the request reached no account.
    assert (verified_at, credentials) == (None, 0)

    # The link that will be emailed: re-derived from the queued message's token, as sending does.
    ((seed,),) = db.rows(
        "SELECT t.seed FROM app_auth.email_outbox AS o"
        " JOIN app_auth.account_tokens AS t ON t.id = o.token_id"
        " WHERE o.account_id = :id AND o.template = 'verify_email' AND o.status = 'pending'",
        id=account_id,
    )
    token = derive_email_token(runtime.email_token_key, "email_verification", bytes(seed))
    check_verification_link(db.engine, runtime, token=token, ip=new_ip())
    assert (
        create_password(db.engine, runtime, token=token, password=NEW_PASSWORD, ip=new_ip())
        == account_id
    )
    _assert_only_new_password_signs_in(seeded, seeded.waiting_email, account_id)


def test_a_link_sent_before_the_upgrade_still_verifies_and_sets_the_password(
    seeded: Seeded,
) -> None:
    db, runtime = seeded.db, seeded.runtime
    db.upgrade("heads")

    check_verification_link(db.engine, runtime, token=seeded.token, ip=new_ip())
    assert (
        create_password(db.engine, runtime, token=seeded.token, password=NEW_PASSWORD, ip=new_ip())
        == seeded.linked_id
    )
    ((verified_at, version, consumed_at),) = db.rows(
        "SELECT a.email_verified_at, c.version, t.consumed_at FROM app_auth.accounts AS a"
        " JOIN app_auth.password_credentials AS c ON c.account_id = a.id"
        " JOIN app_auth.account_tokens AS t ON t.account_id = a.id WHERE a.id = :id",
        id=seeded.linked_id,
    )
    assert verified_at is not None
    assert consumed_at is not None
    # Accounts older than M4 get their profile from the migration.
    ((profile,),) = db.rows("SELECT id FROM app.profiles")
    assert profile == seeded.linked_id
    assert version == 2  # the password stored before the address was proven is replaced
    _assert_only_new_password_signs_in(seeded, seeded.linked_email, seeded.linked_id)

    with pytest.raises(Problem) as reused:
        check_verification_link(db.engine, runtime, token=seeded.token, ip=new_ip())
    assert reused.value.slug == "invalid-token"
