"""Concurrency guarantees of sign-in on separate real connections (corrections B and C).

Every sign-in here is the production ``sign_in`` service, run in its own thread with its own
connections (runtime role through PgBouncer). Password resets arrive in B3; their database
effect is reproduced exactly as B3 must perform it: lock the account row first, then change
the credential (new hash, version + 1) and revoke every session, in one transaction.

Waits are on database facts (a lock wait visible in ``pg_locks`` for one specific
transaction), never on fixed sleeps.
"""

from __future__ import annotations

import dataclasses
import threading
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.pool import NullPool

from app.auth.crypto import subject_digest
from app.auth.passwords import PasswordHasher
from app.auth.runtime import AuthRuntime
from app.auth.sessions import MAX_ACTIVE_SESSIONS, lock_account, revoke_account_sessions
from app.auth.sign_in import SignInResult, sign_in
from app.errors import Problem
from tests.auth_support import (
    FAST_HASHER,
    PASSWORD,
    current_xid,
    delete_accounts,
    insert_account,
    issue_session,
    wait_for_lock_wait_on,
)
from tests.settings_support import make_settings


class GatedHasher:
    """Pauses a sign-in right after its password verification (on no connection)."""

    def __init__(self, inner: PasswordHasher) -> None:
        self.inner = inner
        self.verified = threading.Event()
        self.release = threading.Event()

    def verify(self, stored: str, password: str) -> bool:
        result = self.inner.verify(stored, password)
        self.verified.set()
        assert self.release.wait(20), "the test never released the sign-in"
        return result

    def verify_unknown_account(self, password: str) -> bool:
        return self.inner.verify_unknown_account(password)

    def hash(self, password: str) -> str:
        return self.inner.hash(password)

    def needs_rehash(self, stored: str) -> bool:
        return self.inner.needs_rehash(stored)


class BarrierHasher(GatedHasher):
    """Every verification waits until ``parties`` verifications have finished."""

    def __init__(self, inner: PasswordHasher, parties: int) -> None:
        super().__init__(inner)
        self.barrier = threading.Barrier(parties)

    def verify(self, stored: str, password: str) -> bool:
        result = self.inner.verify(stored, password)
        self.barrier.wait(20)
        return result


@pytest.fixture
def db(app_database_url: str) -> Iterator[Engine]:
    engine = create_engine(
        app_database_url, poolclass=NullPool, connect_args={"prepare_threshold": None}
    )
    yield engine
    engine.dispose()


@pytest.fixture
def runtime(app_database_url: str) -> AuthRuntime:
    return AuthRuntime.from_settings(make_settings(app_database_url), hasher=FAST_HASHER)


@pytest.fixture
def account(db: Engine, runtime: AuthRuntime) -> Iterator[tuple[uuid.UUID, str]]:
    email = f"race.{uuid.uuid4().hex[:12]}@example.com"
    with db.begin() as connection:
        account_id = insert_account(connection, email=email)
    yield account_id, email
    delete_accounts(db, [account_id])


def _ip() -> str:
    return f"198.19.{uuid.uuid4().int % 256}.{uuid.uuid4().int % 254 + 1}"


def _cleanup_limits(db: Engine, runtime: AuthRuntime, email: str, ips: list[str]) -> None:
    """Delete exactly the rate-limit rows of this test's subjects."""
    key = runtime.rate_limit_key
    folded = email.lower()
    subjects = [subject_digest(key, "email", folded)]
    for ip in ips:
        subjects += [
            subject_digest(key, "ip", ip),
            subject_digest(key, "email_ip", f"{folded}\n{ip}"),
        ]
    with db.begin() as connection:
        connection.execute(
            text("DELETE FROM app_auth.rate_limits WHERE subject_hmac = ANY(:s)"), {"s": subjects}
        )


def _sessions(db: Engine, account_id: uuid.UUID) -> list[Any]:
    with db.begin() as connection:
        return list(
            connection.execute(
                text(
                    "SELECT id, revoked_reason, revoked_at IS NULL AS active"
                    " FROM app_auth.sessions WHERE account_id = :id"
                ),
                {"id": account_id},
            )
        )


def _reset_password(connection: Connection, account_id: uuid.UUID) -> None:
    """The database effect of a password reset, in the approved lock order."""
    assert lock_account(connection, account_id) is not None
    connection.execute(
        text(
            "UPDATE app_auth.password_credentials SET password_hash = :hash,"
            " version = version + 1, changed_at = now() WHERE account_id = :id"
        ),
        {"hash": FAST_HASHER.hash("a completely new password"), "id": account_id},
    )
    revoke_account_sessions(connection, account_id, "password_reset")


def _run_sign_in(
    db: Engine, runtime: AuthRuntime, email: str, ip: str
) -> Callable[[], SignInResult | Problem]:
    def call() -> SignInResult | Problem:
        try:
            return sign_in(db, runtime, email=email, password=PASSWORD, ip=ip, client_type="web")
        except Problem as problem:
            return problem

    return call


# ---------------------------------------------------------------- session cap


@pytest.mark.parametrize(("existing", "concurrent"), [(10, 6), (9, 2), (0, 12)])
def test_concurrent_sign_ins_never_exceed_the_session_cap(
    db: Engine,
    runtime: AuthRuntime,
    account: tuple[uuid.UUID, str],
    existing: int,
    concurrent: int,
) -> None:
    account_id, email = account
    with db.begin() as connection:
        for _ in range(existing):
            issue_session(connection, account_id, "android")
    ips = [_ip() for _ in range(concurrent)]
    # Every sign-in verifies its password, then waits for all the others: they all enter
    # their final transaction together, so the account lock is what serialises them.
    together = BarrierHasher(FAST_HASHER, concurrent)
    gated = dataclasses.replace(runtime, hasher=together)  # type: ignore[arg-type]
    calls = [_run_sign_in(db, gated, email, ip) for ip in ips]
    try:
        with ThreadPoolExecutor(concurrent) as pool:
            results = list(pool.map(lambda call: call(), calls))
    finally:
        _cleanup_limits(db, runtime, email, ips)
    assert all(isinstance(r, SignInResult) for r in results), results
    rows = _sessions(db, account_id)
    active = [r for r in rows if r.active]
    assert len(active) == min(MAX_ACTIVE_SESSIONS, existing + concurrent)
    assert len(rows) == existing + concurrent
    evicted = [r for r in rows if not r.active]
    assert {r.revoked_reason for r in evicted} <= {"session_cap"}
    assert len(evicted) == max(0, existing + concurrent - MAX_ACTIVE_SESSIONS)


# ---------------------------------------------------------- reset versus sign-in


def test_a_reset_committed_after_verification_prevents_the_session(
    db: Engine, runtime: AuthRuntime, account: tuple[uuid.UUID, str]
) -> None:
    account_id, email = account
    gate = GatedHasher(FAST_HASHER)
    gated = AuthRuntime(
        runtime.rate_limit_key,
        runtime.email_token_key,
        runtime.csrf_key,
        (),
        gate,  # type: ignore[arg-type]
    )
    ip = _ip()
    try:
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(_run_sign_in(db, gated, email, ip))
            assert gate.verified.wait(10)  # the old password has been verified
            with db.begin() as connection:
                _reset_password(connection, account_id)
            gate.release.set()
            result = pending.result(20)
    finally:
        gate.release.set()
        _cleanup_limits(db, runtime, email, [ip])
    assert isinstance(result, Problem) and result.status == 401
    assert result.slug == "invalid-credentials"
    assert _sessions(db, account_id) == []


def test_a_reset_holding_the_account_lock_serialises_the_final_transaction(
    db: Engine, owner_engine: Engine, runtime: AuthRuntime, account: tuple[uuid.UUID, str]
) -> None:
    account_id, email = account
    gate = GatedHasher(FAST_HASHER)
    gated = AuthRuntime(
        runtime.rate_limit_key,
        runtime.email_token_key,
        runtime.csrf_key,
        (),
        gate,  # type: ignore[arg-type]
    )
    ip = _ip()
    try:
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(_run_sign_in(db, gated, email, ip))
            assert gate.verified.wait(10)
            with db.connect() as connection, connection.begin():
                assert lock_account(connection, account_id) is not None
                xid = current_xid(connection)
                gate.release.set()  # the sign-in now reaches its final transaction ...
                wait_for_lock_wait_on(owner_engine, xid)  # ... and waits for this lock
                _reset_password(connection, account_id)
            result = pending.result(20)
    finally:
        gate.release.set()
        _cleanup_limits(db, runtime, email, [ip])
    assert isinstance(result, Problem) and result.status == 401
    assert _sessions(db, account_id) == []


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE app_auth.accounts SET status = 'disabled' WHERE id = :id",
        "UPDATE app_auth.accounts SET email_verified_at = NULL WHERE id = :id",
    ],
    ids=["disabled", "unverified"],
)
def test_account_state_is_rechecked_in_the_final_transaction(
    db: Engine, runtime: AuthRuntime, account: tuple[uuid.UUID, str], change: str
) -> None:
    account_id, email = account
    gate = GatedHasher(FAST_HASHER)
    gated = AuthRuntime(
        runtime.rate_limit_key,
        runtime.email_token_key,
        runtime.csrf_key,
        (),
        gate,  # type: ignore[arg-type]
    )
    ip = _ip()
    try:
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(_run_sign_in(db, gated, email, ip))
            assert gate.verified.wait(10)
            with db.begin() as connection:
                connection.execute(text(change), {"id": account_id})
            gate.release.set()
            result = pending.result(20)
    finally:
        gate.release.set()
        _cleanup_limits(db, runtime, email, [ip])
    assert isinstance(result, Problem) and result.status == 401
    assert _sessions(db, account_id) == []


def test_without_a_concurrent_change_the_gated_sign_in_succeeds(
    db: Engine, runtime: AuthRuntime, account: tuple[uuid.UUID, str]
) -> None:
    """Control for the race tests: the gate itself does not make sign-in fail."""
    account_id, email = account
    gate = GatedHasher(FAST_HASHER)
    gated = AuthRuntime(
        runtime.rate_limit_key,
        runtime.email_token_key,
        runtime.csrf_key,
        (),
        gate,  # type: ignore[arg-type]
    )
    ip = _ip()
    try:
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(_run_sign_in(db, gated, email, ip))
            assert gate.verified.wait(10)
            gate.release.set()
            result = pending.result(20)
    finally:
        gate.release.set()
        _cleanup_limits(db, runtime, email, [ip])
    assert isinstance(result, SignInResult)
    assert [r.active for r in _sessions(db, account_id)] == [True]


def test_the_cap_never_overwrites_a_sign_out_that_commits_meanwhile(
    db: Engine, owner_engine: Engine, runtime: AuthRuntime, account: tuple[uuid.UUID, str]
) -> None:
    """The least recently used session is being signed out (row locked, not yet committed)
    when a sign-in enforces the cap. The cap waits for that row, then must see it revoked:
    it keeps reason ``sign_out``, and no other session is evicted."""
    account_id, email = account
    with db.begin() as connection:
        for _ in range(MAX_ACTIVE_SESSIONS):
            issue_session(connection, account_id, "android")
        oldest = connection.execute(
            text(
                "UPDATE app_auth.sessions SET last_seen_at = now() - interval '1 hour'"
                " WHERE id = (SELECT id FROM app_auth.sessions WHERE account_id = :id"
                " ORDER BY created_at LIMIT 1) RETURNING id"
            ),
            {"id": account_id},
        ).scalar_one()
    ip = _ip()
    try:
        with ThreadPoolExecutor(1) as pool, db.connect() as signing_out:
            with signing_out.begin():
                signing_out.execute(
                    text(
                        "UPDATE app_auth.sessions SET revoked_at = now(),"
                        " revoked_reason = 'sign_out' WHERE id = :id"
                    ),
                    {"id": oldest},
                )
                xid = current_xid(signing_out)
                pending = pool.submit(_run_sign_in(db, runtime, email, ip))
                wait_for_lock_wait_on(owner_engine, xid)  # the cap waits for this row
            result = pending.result(20)
    finally:
        _cleanup_limits(db, runtime, email, [ip])
    assert isinstance(result, SignInResult)
    rows = {r.id: r for r in _sessions(db, account_id)}
    assert rows[oldest].revoked_reason == "sign_out"
    assert sum(r.active for r in rows.values()) == MAX_ACTIVE_SESSIONS
    assert [r.revoked_reason for r in rows.values() if not r.active] == ["sign_out"]
