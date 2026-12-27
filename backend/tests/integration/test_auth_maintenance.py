"""Maintenance pass against the real local stack (T3 B3, O20).

The pass runs as in production: the runtime role through PgBouncer on its own
one-connection engine. Rows that must look old are inserted with explicit timestamps (the
runtime role may insert any column). The pass is global by design; the local database holds
no ``app_auth`` rows except those of the running test, so every assertion names the rows the
test created, and everything a test created is deleted afterwards.
"""

from __future__ import annotations

import secrets
import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text

from app.auth import maintenance
from app.auth.maintenance import purge_batch, run_maintenance
from app.auth.sessions import lock_account
from app.auth.worker import BackgroundWorker
from app.db.engine import create_runtime_engine
from tests.auth_support import unique_email
from tests.b3_support import cleanup, insert_token
from tests.settings_support import TEST_KEYS

# Global passes here must never act on rows other tests or sessions left behind.
pytestmark = pytest.mark.usefixtures("foreign_rows_fenced")

DAY = 86400.0


@pytest.fixture
def worker_engine(app_database_url: str) -> Iterator[Engine]:
    engine = create_runtime_engine(
        app_database_url, pool_size=1, pool_timeout=5, connect_timeout=10
    )
    yield engine
    engine.dispose()


class Rows:
    def __init__(self, db: Engine) -> None:
        self.db = db
        self.emails: list[str] = []
        self.rate_subjects: list[bytes] = []

    def account(
        self, connection: Connection, *, age_days: float, verified: bool = False
    ) -> uuid.UUID:
        email = unique_email("maint")
        self.emails.append(email)
        account_id = uuid.uuid4()
        connection.execute(
            text(
                "INSERT INTO app_auth.accounts (id, email, status, email_verified_at, created_at,"
                " updated_at) VALUES (:id, :email, 'active',"
                " CASE WHEN :verified THEN now() ELSE NULL END,"
                " now() - make_interval(secs => :age), now())"
            ),
            {"id": account_id, "email": email, "verified": verified, "age": age_days * DAY},
        )
        connection.execute(
            text(
                "INSERT INTO app_auth.password_credentials (account_id, password_hash)"
                " VALUES (:id, '$argon2id$v=19$m=1024,t=1,p=1$c2FsdA$aGFzaA')"
            ),
            {"id": account_id},
        )
        return account_id

    def accounts(self, ids: list[uuid.UUID]) -> set[uuid.UUID]:
        with self.db.begin() as connection:
            return {
                row.id
                for row in connection.execute(
                    text("SELECT id FROM app_auth.accounts WHERE id = ANY(:ids)"), {"ids": ids}
                )
            }

    def count(self, sql: str, **values: Any) -> int:
        with self.db.begin() as connection:
            return int(connection.execute(text(sql), values).scalar_one())


@pytest.fixture
def rows(b3_db: Engine) -> Iterator[Rows]:
    built = Rows(b3_db)
    yield built
    with b3_db.begin() as connection:
        connection.execute(
            text("DELETE FROM app_auth.rate_limits WHERE subject_hmac = ANY(:s)"),
            {"s": built.rate_subjects},
        )
    from pydantic import SecretStr

    from app.config import decode_key

    cleanup(b3_db, decode_key(SecretStr(TEST_KEYS["rate_limit_hmac_key"])), built.emails, [])


KEY = b"m" * 32


def _outbox(
    connection: Connection,
    account_id: uuid.UUID,
    *,
    status: str,
    age_days: float,
    token_id: uuid.UUID | None = None,
    template: str = "account_exists",
) -> uuid.UUID:
    outbox_id = uuid.uuid4()
    connection.execute(
        text(
            "INSERT INTO app_auth.email_outbox (id, account_id, template, token_id, status,"
            " lease_until, created_at, sent_at) VALUES (:id, :account_id, :template, :token_id,"
            " :status, CASE WHEN :status = 'sending' THEN now() + interval '1 minute' END,"
            " now() - make_interval(secs => :age),"
            " CASE WHEN :status = 'sent' THEN now() END)"
        ),
        {
            "id": outbox_id,
            "account_id": account_id,
            "template": template,
            "token_id": token_id,
            "status": status,
            "age": age_days * DAY,
        },
    )
    return outbox_id


# ------------------------------------------------------------- unverified accounts


def test_unverified_accounts_older_than_seven_days_are_purged_with_their_rows(
    rows: Rows, worker_engine: Engine
) -> None:
    with rows.db.begin() as connection:
        old = rows.account(connection, age_days=8)
        young = rows.account(connection, age_days=6)
        verified_old = rows.account(connection, age_days=400, verified=True)
        token_id, _token = insert_token(
            connection,
            KEY,
            old,
            "email_verification",
            created_seconds_ago=8 * DAY,
            expires_in_seconds=-7 * DAY,
        )
        _outbox(
            connection,
            old,
            status="pending",
            age_days=8,
            token_id=token_id,
            template="verify_email",
        )
        _outbox(connection, old, status="sent", age_days=8)
    deleted = purge_batch(worker_engine, "unverified_accounts")
    assert deleted >= 1
    assert rows.accounts([old, young, verified_old]) == {young, verified_old}
    for table in ("password_credentials", "account_tokens", "email_outbox"):
        assert (
            rows.count(
                f"SELECT count(*) FROM app_auth.{table} WHERE account_id = :id",  # noqa: S608
                id=old,
            )
            == 0
        ), table
    assert (
        rows.count(
            "SELECT count(*) FROM app_auth.password_credentials WHERE account_id = :id", id=young
        )
        == 1
    )


def test_an_unverified_account_with_a_live_verification_link_is_kept(
    rows: Rows, worker_engine: Engine
) -> None:
    """Only a live, unexpired verification link keeps an account past the seven days: not an
    expired, superseded or consumed one, and not a password reset link."""
    with rows.db.begin() as connection:
        accounts = {
            name: rows.account(connection, age_days=8)
            for name in ("live", "expired", "superseded", "consumed", "reset", "none")
        }
        tokens = {
            name: insert_token(
                connection,
                KEY,
                accounts[name],
                "password_reset" if name == "reset" else "email_verification",
                created_seconds_ago=DAY,
                expires_in_seconds=-1 if name == "expired" else 3600,
            )[0]
            for name in accounts
            if name != "none"
        }
        for column in ("superseded", "consumed"):
            connection.execute(
                text(
                    f"UPDATE app_auth.account_tokens SET {column}_at = now()"  # noqa: S608
                    " WHERE id = :id"
                ),
                {"id": tokens[column]},
            )
    purge_batch(worker_engine, "unverified_accounts")
    assert rows.accounts(list(accounts.values())) == {accounts["live"]}
    # Once the link is no longer live, the ordinary rule applies again.
    with rows.db.begin() as connection:
        connection.execute(
            text("UPDATE app_auth.account_tokens SET superseded_at = now() WHERE id = :id"),
            {"id": tokens["live"]},
        )
    purge_batch(worker_engine, "unverified_accounts")
    assert rows.accounts([accounts["live"]]) == set()


def test_the_seven_day_boundary_is_strict(rows: Rows) -> None:
    """In one transaction ``now()`` is fixed: an account exactly seven days old is kept,
    one a microsecond older is deleted (``created_at < now() - 7 days``)."""
    with rows.db.connect() as connection, connection.begin() as transaction:
        exact = rows.account(connection, age_days=7)
        older = rows.account(connection, age_days=7 + 1 / DAY / 1_000_000)
        connection.execute(
            maintenance._PURGE_UNVERIFIED,
            {"retention": maintenance.UNVERIFIED_ACCOUNT_RETENTION.total_seconds(), "batch": 500},
        )
        remaining = {
            row.id
            for row in connection.execute(
                text("SELECT id FROM app_auth.accounts WHERE id = ANY(:ids)"),
                {"ids": [exact, older]},
            )
        }
        transaction.rollback()
    assert remaining == {exact}


def test_a_locked_account_is_skipped_without_waiting_and_purged_later(
    rows: Rows, worker_engine: Engine
) -> None:
    with rows.db.begin() as connection:
        held = rows.account(connection, age_days=10)
        free = rows.account(connection, age_days=10)
    with rows.db.connect() as other:
        transaction = other.begin()
        assert lock_account(other, held) is not None  # e.g. a verification in progress
        started = time.monotonic()
        purge_batch(worker_engine, "unverified_accounts")
        assert time.monotonic() - started < 2  # never waits for the lock
        assert rows.accounts([held, free]) == {held}
        transaction.rollback()
    purge_batch(worker_engine, "unverified_accounts")
    assert rows.accounts([held]) == set()


def test_a_verification_committed_under_the_lock_is_never_lost(
    rows: Rows, worker_engine: Engine
) -> None:
    with rows.db.begin() as connection:
        account = rows.account(connection, age_days=10)
    with rows.db.connect() as other:
        transaction = other.begin()
        assert lock_account(other, account) is not None
        other.execute(
            text("UPDATE app_auth.accounts SET email_verified_at = now() WHERE id = :id"),
            {"id": account},
        )
        purge_batch(worker_engine, "unverified_accounts")  # skips the locked row
        transaction.commit()
    purge_batch(worker_engine, "unverified_accounts")  # re-checks: now verified
    assert rows.accounts([account]) == {account}


def test_batches_are_bounded_and_so_is_the_number_of_passes(
    rows: Rows, worker_engine: Engine
) -> None:
    with rows.db.begin() as connection:
        ids = [rows.account(connection, age_days=9) for _ in range(5)]
    assert purge_batch(worker_engine, "unverified_accounts", batch_size=2) == 2
    assert len(rows.accounts(ids)) == 3
    report = run_maintenance(worker_engine, batch_size=1, max_batches=2)
    assert report.deleted["unverified_accounts"] == 2  # two passes of one row
    assert len(rows.accounts(ids)) == 1
    run_maintenance(worker_engine)
    assert rows.accounts(ids) == set()


def test_concurrent_passes_work_on_disjoint_rows(rows: Rows, app_database_url: str) -> None:
    with rows.db.begin() as connection:
        ids = [rows.account(connection, age_days=9) for _ in range(6)]
    engines = [
        create_runtime_engine(app_database_url, pool_size=1, pool_timeout=5, connect_timeout=10)
        for _ in range(2)
    ]
    barrier = threading.Barrier(2)

    def run(engine: Engine) -> int:
        barrier.wait(10)
        return purge_batch(engine, "unverified_accounts", batch_size=3)

    try:
        with ThreadPoolExecutor(2) as pool:
            counts = list(pool.map(run, engines))
    finally:
        for engine in engines:
            engine.dispose()
    assert sum(counts) == 6 and rows.accounts(ids) == set()


# ------------------------------------------------------------- rate limits


def _rate_limit(rows: Rows, connection: Connection, *, expired: bool) -> bytes:
    subject = secrets.token_bytes(32)
    rows.rate_subjects.append(subject)
    connection.execute(
        text(
            "INSERT INTO app_auth.rate_limits (action, subject_kind, subject_hmac,"
            " window_seconds, window_start, count, expires_at) VALUES ('sign_in', 'ip', :s,"
            " 3600, now() - interval '30 minutes' - CASE WHEN :expired THEN interval '2 hours'"
            " ELSE interval '0' END, 1, now() + interval '30 minutes'"
            " - CASE WHEN :expired THEN interval '2 hours' ELSE interval '0' END)"
        ),
        {"s": subject, "expired": expired},
    )
    return subject


def test_expired_rate_limit_windows_are_purged_in_bounded_batches(
    rows: Rows, worker_engine: Engine
) -> None:
    with rows.db.begin() as connection:
        expired = [_rate_limit(rows, connection, expired=True) for _ in range(3)]
        current = _rate_limit(rows, connection, expired=False)
    assert purge_batch(worker_engine, "rate_limits", batch_size=2) == 2
    remaining = rows.count(
        "SELECT count(*) FROM app_auth.rate_limits WHERE subject_hmac = ANY(:s)", s=expired
    )
    assert remaining == 1
    purge_batch(worker_engine, "rate_limits")
    assert (
        rows.count(
            "SELECT count(*) FROM app_auth.rate_limits WHERE subject_hmac = ANY(:s)",
            s=[*expired, current],
        )
        == 1
    )  # only the current window


# ------------------------------------------------------------- outbox


def test_only_old_finished_outbox_rows_are_purged(rows: Rows, worker_engine: Engine) -> None:
    with rows.db.begin() as connection:
        account = rows.account(connection, age_days=30, verified=True)
        old_sent = _outbox(connection, account, status="sent", age_days=8)
        old_dead = _outbox(connection, account, status="dead", age_days=8)
        recent_sent = _outbox(connection, account, status="sent", age_days=6)
        old_pending = _outbox(connection, account, status="pending", age_days=30)
        old_sending = _outbox(connection, account, status="sending", age_days=30)
    purge_batch(worker_engine, "outbox")
    with rows.db.begin() as connection:
        left = {
            row.id
            for row in connection.execute(
                text("SELECT id FROM app_auth.email_outbox WHERE account_id = :id"),
                {"id": account},
            )
        }
    assert left == {recent_sent, old_pending, old_sending}
    assert old_sent not in left and old_dead not in left


# ------------------------------------------------------------- tokens


def test_spent_tokens_are_purged_after_the_retention_and_live_ones_never(
    rows: Rows, worker_engine: Engine
) -> None:
    with rows.db.begin() as connection:
        account = rows.account(connection, age_days=30, verified=True)
        other = rows.account(connection, age_days=30, verified=True)
        third = rows.account(connection, age_days=30, verified=True)

        def token(
            owner: uuid.UUID, purpose: Any, age: float, ttl: float, state: str | None
        ) -> uuid.UUID:
            token_id, _t = insert_token(
                connection,
                KEY,
                owner,
                purpose,
                created_seconds_ago=age * DAY,
                expires_in_seconds=ttl * DAY,
            )
            if state is not None:
                connection.execute(
                    text(
                        f"UPDATE app_auth.account_tokens SET {state} = now()"  # noqa: S608
                        " WHERE id = :id"
                    ),
                    {"id": token_id},
                )
            return token_id

        consumed_old = token(account, "email_verification", 8, -7, "consumed_at")
        superseded_old = token(account, "password_reset", 8, -7, "superseded_at")
        expired_old = token(other, "email_verification", 8, -7, None)
        live_old = token(other, "password_reset", 8, 1, None)  # unexpired: never spent
        consumed_recent = token(third, "email_verification", 6, -5, "consumed_at")
        referencing = _outbox(
            connection,
            account,
            status="dead",
            age_days=1,
            token_id=consumed_old,
            template="verify_email",
        )
    purge_batch(worker_engine, "tokens")
    with rows.db.begin() as connection:
        left = {
            row.id
            for row in connection.execute(
                text("SELECT id FROM app_auth.account_tokens WHERE account_id = ANY(:ids)"),
                {"ids": [account, other, third]},
            )
        }
    assert left == {live_old, consumed_recent}
    assert {consumed_old, superseded_old, expired_old}.isdisjoint(left)
    # An outbox row referring to a purged token goes with it (it could never be sent).
    assert (
        rows.count("SELECT count(*) FROM app_auth.email_outbox WHERE id = :id", id=referencing) == 0
    )


# ------------------------------------------------------------- sessions


def test_only_long_ended_sessions_are_purged(rows: Rows, worker_engine: Engine) -> None:
    with rows.db.begin() as connection:
        account = rows.account(connection, age_days=200, verified=True)
        ids = {}
        for name, created, absolute, revoked in (
            ("revoked_long_ago", 40, 100, 31),
            ("expired_long_ago", 120, -31, None),
            ("revoked_recently", 40, 100, 29),
            ("expired_recently", 100, -29, None),
            ("active", 1, 6, None),
        ):
            session_id = uuid.uuid4()
            ids[name] = session_id
            connection.execute(
                text(
                    "INSERT INTO app_auth.sessions (id, token_hash, account_id, client_type,"
                    " created_at, last_seen_at, idle_expires_at, absolute_expires_at,"
                    " revoked_at, revoked_reason) VALUES (:id, :hash, :account, 'web',"
                    " now() - make_interval(secs => :created),"
                    " now() - make_interval(secs => :created),"
                    " now() + make_interval(secs => :absolute) - interval '1 hour',"
                    " now() + make_interval(secs => :absolute),"
                    " now() - make_interval(secs => :revoked),"
                    " CASE WHEN CAST(:revoked AS double precision) IS NULL THEN NULL"
                    " ELSE 'sign_out' END)"
                ),
                {
                    "id": session_id,
                    "hash": secrets.token_bytes(32),
                    "account": account,
                    "created": created * DAY,
                    "absolute": absolute * DAY,
                    "revoked": None if revoked is None else revoked * DAY,
                },
            )
    purge_batch(worker_engine, "sessions")
    with rows.db.begin() as connection:
        left = {
            row.id
            for row in connection.execute(
                text("SELECT id FROM app_auth.sessions WHERE account_id = :id"), {"id": account}
            )
        }
    assert left == {ids["revoked_recently"], ids["expired_recently"], ids["active"]}


# ------------------------------------------------------------- the worker


def test_the_background_worker_runs_the_maintenance_pass(rows: Rows, app_database_url: str) -> None:
    with rows.db.begin() as connection:
        old = rows.account(connection, age_days=8)
    engine = create_runtime_engine(
        app_database_url, pool_size=1, pool_timeout=5, connect_timeout=10
    )
    worker = BackgroundWorker(
        engine, intake=None, dispatcher=None, poll_interval=0.05, maintenance_interval=0.1
    )
    worker.start()
    try:
        deadline = time.monotonic() + 10
        while rows.accounts([old]) and time.monotonic() < deadline:
            time.sleep(0.05)
    finally:
        worker.stop(timeout=10)
    assert rows.accounts([old]) == set()
