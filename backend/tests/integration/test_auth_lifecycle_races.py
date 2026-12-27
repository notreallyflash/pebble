"""Concurrency guarantees of the B3 flows on separate real connections (T3 B3).

Every operation is the production service, run in its own thread through the runtime role
and PgBouncer. Threads are lined up with barriers or gates inside the (connection-free)
hashing step, so the interesting interleavings happen on every run, not by chance.
"""

from __future__ import annotations

import dataclasses
import threading
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.auth.crypto import EmailTokenPurpose, derive_email_token, token_digest
from app.auth.email_tokens import issue_token
from app.auth.intake import accept_email_request
from app.auth.password_change import change_password
from app.auth.password_reset import complete_password_reset
from app.auth.passwords import PasswordHasher
from app.auth.registration import accept_registration, create_password
from app.auth.runtime import AuthRuntime
from app.auth.sessions import lock_account
from app.auth.sign_in import sign_in
from app.auth.transport import PresentedCredential
from app.db.engine import create_runtime_engine
from app.errors import Problem
from tests.auth_support import (
    FAST_HASHER,
    PASSWORD,
    current_xid,
    insert_account,
    issue_session,
    unique_email,
    wait_for_lock_wait_on,
)
from tests.b3_support import NEW_PASSWORD, cleanup, new_ip, process_requests
from tests.settings_support import make_settings

OTHER_PASSWORD = "another long passphrase here"  # noqa: S105 - a test password


class BarrierHasher:
    """Every ``hash`` waits until ``parties`` callers have computed theirs."""

    def __init__(self, parties: int, inner: PasswordHasher = FAST_HASHER) -> None:
        self.inner = inner
        self.barrier = threading.Barrier(parties)

    def hash(self, password: str) -> str:
        result = self.inner.hash(password)
        self.barrier.wait(20)
        return result

    def verify(self, stored: str, password: str) -> bool:
        return self.inner.verify(stored, password)

    def verify_unknown_account(self, password: str) -> bool:
        return self.inner.verify_unknown_account(password)

    def needs_rehash(self, stored: str) -> bool:
        return self.inner.needs_rehash(stored)


class GatedVerify(BarrierHasher):
    """``verify`` pauses after verifying until the test releases it."""

    def __init__(self) -> None:
        super().__init__(1)
        self.verified = threading.Event()
        self.release = threading.Event()

    def verify(self, stored: str, password: str) -> bool:
        result = self.inner.verify(stored, password)
        self.verified.set()
        assert self.release.wait(20), "never released"
        return result


@dataclasses.dataclass
class Race:
    engine: Engine
    runtime: AuthRuntime
    db: Engine
    emails: list[str] = dataclasses.field(default_factory=list)
    ips: list[str] = dataclasses.field(default_factory=list)

    def with_hasher(self, hasher: Any) -> AuthRuntime:
        return dataclasses.replace(self.runtime, hasher=hasher)

    def email(self) -> str:
        address = unique_email("race")
        self.emails.append(address)
        return address

    def ip(self) -> str:
        address = new_ip()
        self.ips.append(address)
        return address

    def account(self, **kwargs: Any) -> tuple[uuid.UUID, str]:
        email = self.email()
        with self.db.begin() as connection:
            return insert_account(connection, email=email, **kwargs), email

    def scalar(self, sql: str, **values: Any) -> Any:
        with self.db.begin() as connection:
            return connection.execute(text(sql), values).scalar_one()

    def credential(self, account_id: uuid.UUID) -> Any:
        with self.db.begin() as connection:
            return connection.execute(
                text(
                    "SELECT password_hash, version FROM app_auth.password_credentials"
                    " WHERE account_id = :id"
                ),
                {"id": account_id},
            ).one_or_none()

    def verified(self, account_id: uuid.UUID) -> bool:
        return bool(
            self.scalar(
                "SELECT email_verified_at IS NOT NULL FROM app_auth.accounts WHERE id = :id",
                id=account_id,
            )
        )

    def live_tokens(self, account_id: uuid.UUID) -> int:
        return int(
            self.scalar(
                "SELECT count(*) FROM app_auth.account_tokens WHERE account_id = :id"
                " AND consumed_at IS NULL AND superseded_at IS NULL",
                id=account_id,
            )
        )


@pytest.fixture
def race(app_database_url: str, b3_db: Engine) -> Iterator[Race]:
    engine = create_runtime_engine(
        app_database_url, pool_size=8, pool_timeout=30, connect_timeout=10
    )
    runtime = AuthRuntime.from_settings(make_settings(app_database_url), hasher=FAST_HASHER)
    built = Race(engine, runtime, b3_db)
    try:
        yield built
    finally:
        cleanup(b3_db, runtime.rate_limit_key, built.emails, built.ips)
        engine.dispose()


def _run_all(calls: list[Callable[[], Any]]) -> list[Any]:
    """Run every call in its own thread; return each result or the Problem it raised."""

    def wrap(call: Callable[[], Any]) -> Any:
        try:
            return call()
        except Problem as problem:
            return problem

    with ThreadPoolExecutor(len(calls)) as pool:
        return [f.result(60) for f in [pool.submit(wrap, call) for call in calls]]


def _slugs(results: list[Any]) -> list[str]:
    return sorted(r.slug if isinstance(r, Problem) else "ok" for r in results)


# ------------------------------------------------------------------ registration


def test_concurrent_registrations_of_one_address_create_exactly_one_account(race: Race) -> None:
    email = race.email()
    # Three requests accepted at once ...
    request_ids = _run_all(
        [
            partial(accept_registration, race.engine, race.runtime, email=v, ip=race.ip())
            for v in (email, email.upper(), email.capitalize())
        ]
    )
    assert all(isinstance(r, uuid.UUID) for r in request_ids), request_ids
    # ... then processed at once by three workers, each holding one stored request.
    barrier = threading.Barrier(3)

    def process(request_id: uuid.UUID) -> Any:
        barrier.wait(20)
        return process_requests(race.engine, race.runtime.email_token_key, [request_id])

    reports = _run_all([partial(process, r) for r in request_ids])
    assert all(not isinstance(r, Exception) for r in reports), reports
    assert sum(r.completed for r in reports) == 3
    account_id = race.scalar(  # exactly one row, or this fails
        "SELECT id FROM app_auth.accounts WHERE email = CAST(:e AS public.citext)", e=email
    )
    # One pending account without a credential; the later registrations re-sent its link.
    assert race.credential(account_id) is None
    templates = race.scalar(
        "SELECT array_agg(template) FROM app_auth.email_outbox WHERE account_id = :id",
        id=account_id,
    )
    assert templates == ["verify_email"] * 3
    assert race.live_tokens(account_id) == 1


# ------------------------------------------------------------------ password creation


class GatedHash(BarrierHasher):
    """``hash`` pauses after hashing (on no connection) until the test releases it."""

    def __init__(self) -> None:
        super().__init__(1)
        self.hashed = threading.Event()
        self.release = threading.Event()

    def hash(self, password: str) -> str:
        result = self.inner.hash(password)
        self.hashed.set()
        assert self.release.wait(20), "never released"
        return result


def _pending(race: Race) -> tuple[uuid.UUID, str, str]:
    """A pending registration (no credential): account ID, address and emailed token."""
    account_id, email = race.account(password=None, verified=False)
    with race.db.begin() as connection:
        assert lock_account(connection, account_id) is not None
        issue_token(connection, race.runtime.email_token_key, account_id, "email_verification")
    return account_id, email, _live_token(race, email, "email_verification")


def _create(race: Race, token: str, password: str = PASSWORD, hasher: Any = None) -> Any:
    runtime = race.runtime if hasher is None else race.with_hasher(hasher)
    return create_password(race.engine, runtime, token=token, password=password, ip=race.ip())


def _gated_creation(race: Race, token: str) -> tuple[Any, GatedHash]:
    """A password creation past its token read and hash, before its final transaction."""
    gate = GatedHash()

    def call() -> Any:
        try:
            return _create(race, token, hasher=gate)
        except Problem as problem:
            return problem

    pending = ThreadPoolExecutor(1).submit(call)
    assert gate.hashed.wait(20)
    return pending, gate


def _refused(result: Any) -> bool:
    return isinstance(result, Problem) and (result.status, result.slug) == (400, "invalid-token")


def _register(race: Race, email: str) -> int:
    request_id = accept_registration(race.engine, race.runtime, email=email, ip=race.ip())
    return process_requests(race.engine, race.runtime.email_token_key, [request_id]).completed


def _reset(race: Race, token: str) -> uuid.UUID:
    return complete_password_reset(
        race.engine, race.runtime, token=token, password=NEW_PASSWORD, ip=race.ip()
    )


def test_concurrent_password_creations_with_one_link_exactly_one_wins(race: Race) -> None:
    account_id, _email, token = _pending(race)
    passwords = [f"{PASSWORD} number {n}" for n in range(5)]
    hasher = BarrierHasher(5)  # all five pass the token read and hash together
    results = _run_all([partial(_create, race, token, p, hasher) for p in passwords])
    assert _slugs(results) == ["invalid-token"] * 4 + ["ok"]
    winner = next(p for p, r in zip(passwords, results, strict=True) if not isinstance(r, Problem))
    credential = race.credential(account_id)
    assert credential is not None and credential.version == 1
    assert [p for p in passwords if FAST_HASHER.verify(credential.password_hash, p)] == [winner]
    assert race.verified(account_id)


@pytest.mark.parametrize("other", ["resend", "registration"])
def test_a_new_link_issued_during_password_creation_defeats_the_old_one(
    race: Race, other: str
) -> None:
    account_id, email, token = _pending(race)
    pending, gate = _gated_creation(race, token)
    assert (_resend if other == "resend" else _register)(race, email) == 1
    gate.release.set()
    assert _refused(pending.result(30))
    assert race.credential(account_id) is None and not race.verified(account_id)
    _create(race, _live_token(race, email, "email_verification"))  # the newest link works
    assert race.verified(account_id)


@pytest.mark.parametrize("other", ["resend", "registration"])
def test_a_new_link_is_not_issued_once_the_password_exists(race: Race, other: str) -> None:
    """The other order: the request is accepted while pending and processed afterwards."""
    account_id, email, token = _pending(race)
    if other == "resend":
        request_id = accept_email_request(
            race.engine, race.runtime, "verification_resend", email=email, ip=race.ip()
        )
    else:
        request_id = accept_registration(race.engine, race.runtime, email=email, ip=race.ip())
    assert request_id is not None
    _create(race, token)
    before = race.credential(account_id)
    assert process_requests(race.engine, race.runtime.email_token_key, [request_id]).completed == 1
    assert race.live_tokens(account_id) == 0
    assert race.credential(account_id) == before
    notices = race.scalar(
        "SELECT count(*) FROM app_auth.email_outbox WHERE account_id = :id"
        " AND template = 'account_exists'",
        id=account_id,
    )
    assert notices == (1 if other == "registration" else 0)


def test_password_creation_rechecks_the_token_after_waiting_for_the_lock(
    race: Race, owner_engine: Engine
) -> None:
    """The final transaction is already waiting for the account lock when another one
    supersedes the token and commits: the token state read after the wait decides."""
    account_id, _email, token = _pending(race)
    pending, gate = _gated_creation(race, token)
    with race.db.connect() as connection:
        transaction = connection.begin()
        assert lock_account(connection, account_id) is not None
        issue_token(connection, race.runtime.email_token_key, account_id, "email_verification")
        xid = current_xid(connection)
        gate.release.set()
        wait_for_lock_wait_on(owner_engine, xid)
        transaction.commit()
    assert _refused(pending.result(30))
    assert race.credential(account_id) is None and not race.verified(account_id)


def test_a_reset_completed_during_password_creation_wins(race: Race) -> None:
    account_id, email, token = _pending(race)
    reset = _reset_token(race, email)
    pending, gate = _gated_creation(race, token)
    _reset(race, reset)
    credential = race.credential(account_id)
    gate.release.set()
    assert _refused(pending.result(30))
    assert race.credential(account_id) == credential and credential.version == 1
    assert race.verified(account_id) and race.live_tokens(account_id) == 0


def test_a_password_creation_completed_during_a_reset_wins(race: Race) -> None:
    account_id, email, token = _pending(race)
    reset = _reset_token(race, email)
    gate = GatedHash()

    def call() -> Any:
        try:
            return complete_password_reset(
                race.engine,
                race.with_hasher(gate),
                token=reset,
                password=NEW_PASSWORD,
                ip=race.ip(),
            )
        except Problem as problem:
            return problem

    pending = ThreadPoolExecutor(1).submit(call)
    assert gate.hashed.wait(20)
    _create(race, token)
    credential = race.credential(account_id)
    gate.release.set()
    assert _refused(pending.result(30))
    assert race.credential(account_id) == credential and credential.version == 1


def test_a_reset_requested_around_password_creation(race: Race) -> None:
    account_id, email, token = _pending(race)
    before = _reset_token(race, email)  # requested first: creation cancels its link
    _create(race, token)
    assert race.live_tokens(account_id) == 0
    with pytest.raises(Problem) as refused:
        _reset(race, before)
    assert _refused(refused.value)
    _reset(race, _reset_token(race, email))  # requested afterwards: an ordinary reset
    assert race.credential(account_id).version == 2


def test_an_account_deleted_during_password_creation_is_an_unusable_link(race: Race) -> None:
    """What the maintenance pass does to an abandoned registration."""
    account_id, email, token = _pending(race)
    pending, gate = _gated_creation(race, token)
    with race.db.begin() as connection:
        connection.execute(text("DELETE FROM app_auth.accounts WHERE id = :id"), {"id": account_id})
    gate.release.set()
    assert _refused(pending.result(30))
    assert _register(race, email) == 1  # registering again starts over
    _create(race, _live_token(race, email, "email_verification"))


# ------------------------------------------------------------------ token issuance


def test_concurrent_issuance_leaves_exactly_one_live_token(race: Race) -> None:
    account_id, email = race.account(verified=False)
    barrier = threading.Barrier(8)

    def issue() -> None:
        barrier.wait(20)
        with race.engine.begin() as connection:
            assert lock_account(connection, account_id) is not None
            issue_token(connection, race.runtime.email_token_key, account_id, "email_verification")

    results = _run_all([issue] * 8)
    assert results == [None] * 8  # no unique-index violation surfaced
    # And through the resend route's service (its per-email limit allows three): three
    # stored requests, processed concurrently.
    resend = _run_all([partial(_resend, race, email) for _ in range(3)])
    assert resend == [1, 1, 1]
    live = race.scalar(
        "SELECT count(*) FROM app_auth.account_tokens WHERE account_id = :id"
        " AND consumed_at IS NULL AND superseded_at IS NULL",
        id=account_id,
    )
    total = race.scalar(
        "SELECT count(*) FROM app_auth.account_tokens WHERE account_id = :id", id=account_id
    )
    assert (live, total) == (1, 11)


# ------------------------------------------------------------------ reset


def _resend(race: Race, email: str) -> int:
    request_id = accept_email_request(
        race.engine, race.runtime, "verification_resend", email=email, ip=race.ip()
    )
    assert request_id is not None
    return process_requests(race.engine, race.runtime.email_token_key, [request_id]).completed


def _reset_token(race: Race, email: str) -> str:
    request_id = accept_email_request(
        race.engine, race.runtime, "password_reset", email=email, ip=race.ip()
    )
    assert request_id is not None
    assert process_requests(race.engine, race.runtime.email_token_key, [request_id]).completed
    return _live_token(race, email, "password_reset")


def _live_token(race: Race, email: str, purpose: EmailTokenPurpose) -> str:
    """The token of the address's one live link of ``purpose``, as emailed."""
    with race.db.begin() as connection:
        seed = connection.execute(
            text(
                "SELECT t.seed FROM app_auth.account_tokens AS t"
                " JOIN app_auth.accounts AS a ON a.id = t.account_id"
                " WHERE a.email = CAST(:e AS public.citext) AND t.purpose = :purpose"
                " AND t.consumed_at IS NULL AND t.superseded_at IS NULL"
            ),
            {"e": email, "purpose": purpose},
        ).scalar_one()
    return derive_email_token(race.runtime.email_token_key, purpose, bytes(seed))


def test_two_completions_with_one_reset_token_cannot_both_succeed(race: Race) -> None:
    account_id, email = race.account()
    token = _reset_token(race, email)
    runtime = race.with_hasher(BarrierHasher(2))  # both pass the read and hash together
    results = _run_all(
        [
            partial(
                complete_password_reset, race.engine, runtime, token=token, password=p, ip=race.ip()
            )
            for p in (NEW_PASSWORD, OTHER_PASSWORD)
        ]
    )
    assert _slugs(results) == ["invalid-token", "ok"]
    assert (
        race.scalar(
            "SELECT version FROM app_auth.password_credentials WHERE account_id = :id",
            id=account_id,
        )
        == 2
    )


def _gated_sign_in(race: Race, email: str, password: str = PASSWORD) -> tuple[Any, GatedVerify]:
    gate = GatedVerify()
    runtime = race.with_hasher(gate)
    pool = ThreadPoolExecutor(1)

    def call() -> Any:
        try:
            return sign_in(
                race.engine,
                runtime,
                email=email,
                password=password,
                ip=race.ip(),
                client_type="web",
            )
        except Problem as problem:
            return problem

    return pool.submit(call), gate


def test_a_reset_completed_during_a_sign_in_defeats_the_old_password(race: Race) -> None:
    account_id, email = race.account()
    token = _reset_token(race, email)
    pending, gate = _gated_sign_in(race, email)
    assert gate.verified.wait(20)  # the old password has been verified, on no connection
    complete_password_reset(
        race.engine, race.runtime, token=token, password=NEW_PASSWORD, ip=race.ip()
    )
    gate.release.set()
    result = pending.result(30)
    assert isinstance(result, Problem) and result.slug == "invalid-credentials"
    assert (
        race.scalar(
            "SELECT count(*) FROM app_auth.sessions WHERE account_id = :id AND revoked_at IS NULL",
            id=account_id,
        )
        == 0
    )


# ------------------------------------------------------------------ change password


def _bearer(race: Race, account_id: uuid.UUID) -> PresentedCredential:
    with race.db.begin() as connection:
        token = issue_session(connection, account_id, "android")
    return PresentedCredential("bearer", token_digest(token))


def test_a_password_change_during_a_sign_in_defeats_the_old_password(race: Race) -> None:
    account_id, email = race.account()
    credential = _bearer(race, account_id)
    pending, gate = _gated_sign_in(race, email)
    assert gate.verified.wait(20)
    change_password(
        race.engine,
        race.runtime,
        credential,
        current_password=PASSWORD,
        new_password=NEW_PASSWORD,
        ip=race.ip(),
    )
    gate.release.set()
    result = pending.result(30)
    assert isinstance(result, Problem) and result.slug == "invalid-credentials"
    live = race.scalar(
        "SELECT count(*) FROM app_auth.sessions WHERE account_id = :id AND revoked_at IS NULL",
        id=account_id,
    )
    assert live == 1  # only the session that changed the password


def test_concurrent_password_changes_cannot_both_succeed(race: Race) -> None:
    account_id, _email = race.account()
    credentials = [_bearer(race, account_id), _bearer(race, account_id)]
    runtime = race.with_hasher(BarrierHasher(2))
    results = _run_all(
        [
            partial(
                change_password,
                race.engine,
                runtime,
                c,
                current_password=PASSWORD,
                new_password=p,
                ip=race.ip(),
            )
            for c, p in zip(credentials, (NEW_PASSWORD, OTHER_PASSWORD), strict=True)
        ]
    )
    outcomes = _slugs(results)
    assert outcomes.count("ok") == 1
    # The loser's session was revoked by the winner (401), or it lost on the version (409).
    assert set(outcomes) - {"ok"} <= {"unauthenticated", "credential-changed"}
    assert (
        race.scalar(
            "SELECT version FROM app_auth.password_credentials WHERE account_id = :id",
            id=account_id,
        )
        == 2
    )


def test_a_reset_and_a_change_racing_leave_one_consistent_credential(race: Race) -> None:
    account_id, email = race.account()
    token = _reset_token(race, email)
    credential = _bearer(race, account_id)
    runtime = race.with_hasher(BarrierHasher(2))
    results = _run_all(
        [
            lambda: complete_password_reset(
                race.engine, runtime, token=token, password=NEW_PASSWORD, ip=race.ip()
            ),
            lambda: change_password(
                race.engine,
                runtime,
                credential,
                current_password=PASSWORD,
                new_password=OTHER_PASSWORD,
                ip=race.ip(),
            ),
        ]
    )
    reset, change = results
    version = race.scalar(
        "SELECT version FROM app_auth.password_credentials WHERE account_id = :id", id=account_id
    )
    live = race.scalar(
        "SELECT count(*) FROM app_auth.sessions WHERE account_id = :id AND revoked_at IS NULL",
        id=account_id,
    )
    assert version == 2  # exactly one of them replaced the password
    if isinstance(change, Problem):
        # The reset won: it revoked every session, so the change's session is gone.
        assert not isinstance(reset, Problem)
        assert (change.slug, live) == ("unauthenticated", 0)
    else:
        # The change won: it superseded the outstanding reset token and kept its session.
        assert isinstance(reset, Problem)
        assert (reset.slug, live) == ("invalid-token", 1)


def test_the_cap_keeps_exactly_the_most_recently_used_sessions(race: Race) -> None:
    """Many sessions beyond the cap at once: the nine most recently used are kept (plus the
    new one). Pins the B2 cap statement, whose subquery PostgreSQL may re-run per row."""
    account_id, _email = race.account()
    with race.db.begin() as connection:
        for minutes in range(14):
            issue_session(connection, account_id, "web")
            connection.execute(
                text(
                    "UPDATE app_auth.sessions SET last_seen_at = now()"
                    " - make_interval(mins => :m) WHERE account_id = :id"
                    " AND last_seen_at = (SELECT max(last_seen_at) FROM app_auth.sessions"
                    " WHERE account_id = :id)"
                ),
                {"m": 100 - minutes, "id": account_id},
            )
    with race.db.begin() as connection:
        ranked = [
            row.id
            for row in connection.execute(
                text(
                    "SELECT id FROM app_auth.sessions WHERE account_id = :id AND revoked_at IS NULL"
                    " ORDER BY last_seen_at DESC"
                ),
                {"id": account_id},
            )
        ]
    assert len(ranked) == 10  # issue_session already enforced the cap along the way
    with race.db.begin() as connection:
        issue_session(connection, account_id, "web")
    with race.db.begin() as connection:
        live = {
            row.id
            for row in connection.execute(
                text(
                    "SELECT id FROM app_auth.sessions WHERE account_id = :id AND revoked_at IS NULL"
                ),
                {"id": account_id},
            )
        }
    assert len(live) == 10 and set(ranked[:9]) <= live and ranked[9] not in live
