"""Durable request intake (T3 B3; ``app.auth.intake``, ``app.auth.intake_worker``; D1 to D4).

Real PostgreSQL through PgBouncer, as ``pebble_backend``; no mocks of the database. Every
processor pass is restricted to this test's own rows (``only=``); the global statements
(the maintenance expiry and the real worker loop) run behind the test-isolation fence
(``foreign_rows_fenced``), so nothing here touches a row another test or an earlier run
left behind.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Connection, text

from app.auth.intake import MAX_ATTEMPTS, RequestOutcome, insert_request
from app.auth.intake_worker import HANDLERS, ClaimedRequest, IntakeProcessor, IntakeReport
from app.auth.maintenance import purge_batch
from app.auth.worker import BackgroundWorker
from app.db.engine import create_runtime_engine
from tests.auth_support import insert_account
from tests.b3_support import B3Stack, Captured

pytestmark = pytest.mark.usefixtures("foreign_rows_fenced")


@pytest.fixture
def owned(b3: B3Stack) -> Iterator[list[uuid.UUID]]:
    """IDs of request rows this test stored itself; whatever is left is deleted after."""
    ids: list[uuid.UUID] = []
    yield ids
    with b3.db.begin() as connection:
        connection.execute(
            text("DELETE FROM app_auth.auth_requests WHERE id = ANY(:ids)"), {"ids": ids}
        )


def _store(
    b3: B3Stack,
    owned: list[uuid.UUID],
    kind: Any = "password_reset",
    email: str | None = None,
    **columns: Any,
) -> uuid.UUID:
    """Store a request as the intake does; ``columns`` adjusts the runtime-updatable ones."""
    address = email or b3.email()
    with b3.db.begin() as connection:
        request_id = insert_request(connection, kind, address)
        for column, value in columns.items():
            connection.execute(
                text(f"UPDATE app_auth.auth_requests SET {column} = :v WHERE id = :id"),  # noqa: S608
                {"v": value, "id": request_id},
            )
    owned.append(request_id)
    return request_id


def _row(b3: B3Stack, request_id: uuid.UUID) -> Any:
    with b3.db.begin() as connection:
        return connection.execute(
            text(
                "SELECT attempts, email::text AS email, last_error_class,"
                " next_attempt_at > now() AS leased FROM app_auth.auth_requests WHERE id = :id"
            ),
            {"id": request_id},
        ).one_or_none()


def _processor(b3: B3Stack, **kwargs: Any) -> IntakeProcessor:
    return IntakeProcessor(engine=b3.engine, email_token_key=b3.runtime.email_token_key, **kwargs)


def _failing(_connection: Connection, *_args: Any) -> RequestOutcome:
    raise RuntimeError("simulated failure for victim@example.com")


def _account(b3: B3Stack, **kwargs: Any) -> tuple[uuid.UUID, str]:
    email = b3.email()
    with b3.db.begin() as connection:
        return insert_account(connection, email=email, password=None, **kwargs), email


# ------------------------------------------------------------------- atomicity


def test_processing_writes_the_outcome_and_completes_the_request_together(
    b3: B3Stack, owned: list[uuid.UUID], captured: Captured
) -> None:
    account, email = _account(b3)
    request_id = _store(b3, owned, "password_reset", email)
    report = _processor(b3).run_once(only=[request_id])
    assert (report.claimed, report.completed) == (1, 1)
    assert _row(b3, request_id) is None
    assert [row.template for row in b3.outbox(account)] == ["reset_password"]
    (event,) = [e for e in captured.events if e.get("request_id") == str(request_id)]
    assert event == {
        "event": "auth.reset.requested",
        "account_id": str(account),
        "reason": "token_issued",
        "request_id": str(request_id),
    }


def test_a_failure_after_the_account_write_rolls_back_everything(
    b3: B3Stack, owned: list[uuid.UUID]
) -> None:
    account, email = _account(b3)

    def write_then_fail(connection: Connection, key: bytes, canonical: str) -> Any:
        HANDLERS["password_reset"](connection, key, canonical)  # writes token + intent
        raise RuntimeError("after the writes")

    request_id = _store(b3, owned, "password_reset", email)
    processor = _processor(b3, handlers={"password_reset": write_then_fail})
    report = processor.run_once(only=[request_id])
    assert (report.completed, report.retried) == (0, 1)
    assert b3.tokens(account) == [] and b3.outbox(account) == []
    row = _row(b3, request_id)
    assert (row.attempts, row.last_error_class, row.email) == (1, "RuntimeError", email)
    assert row.leased  # backed off, not due again at once


# ------------------------------------------------- claims, leases and takeovers


def test_concurrent_claims_never_share_a_request(b3: B3Stack, owned: list[uuid.UUID]) -> None:
    ids = [_store(b3, owned) for _ in range(6)]
    barrier = threading.Barrier(3)
    claims: list[list[uuid.UUID]] = []

    def claim() -> None:
        barrier.wait(20)
        items = _processor(b3, batch_size=2).claim(IntakeReport(), only=ids)
        claims.append([item.id for item in items])

    threads = [threading.Thread(target=claim) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    flat = [request_id for claim in claims for request_id in claim]
    assert len(flat) == len(set(flat)) == 6
    assert all(len(claim) == 2 for claim in claims)


def test_a_claimed_request_is_not_claimed_again_until_its_lease_ends(
    b3: B3Stack, owned: list[uuid.UUID]
) -> None:
    request_id = _store(b3, owned)
    first = _processor(b3).claim(IntakeReport(), only=[request_id])
    assert [item.attempts for item in first] == [1]
    assert _processor(b3).claim(IntakeReport(), only=[request_id]) == []


def test_after_a_crash_the_request_is_recovered_and_the_stale_worker_cannot_interfere(
    b3: B3Stack, owned: list[uuid.UUID]
) -> None:
    """Restart recovery: a claim whose worker died becomes due when its lease ends; the old
    worker, if it comes back, can neither complete, retry nor give up the new claim."""
    account, email = _account(b3)
    request_id = _store(b3, owned, "password_reset", email)
    (stale,) = _processor(b3).claim(IntakeReport(), only=[request_id])  # then "crashes"
    _store_due_now(b3, request_id)  # its lease ends
    restarted = _processor(b3)
    (fresh,) = restarted.claim(IntakeReport(), only=[request_id])
    assert fresh.attempts == 2

    report = IntakeReport()
    _processor(b3).process(stale, report)  # the stale worker resumes
    assert (report.completed, report.skipped) == (0, 1)
    _processor(b3)._failed(stale, RuntimeError("late"), report)  # its retry is refused too
    # And so is giving up under an attempt count that is no longer current.
    _processor(b3)._failed(
        ClaimedRequest(stale.id, stale.kind, MAX_ATTEMPTS), RuntimeError("late"), report
    )
    assert report.skipped == 3
    row = _row(b3, request_id)
    assert row is not None and row.attempts == 2
    assert b3.tokens(account) == []  # the stale worker wrote nothing

    report = IntakeReport()
    restarted.process(fresh, report)
    assert report.completed == 1 and _row(b3, request_id) is None
    assert len(b3.tokens(account)) == 1


def _store_due_now(b3: B3Stack, request_id: uuid.UUID) -> None:
    with b3.db.begin() as connection:
        connection.execute(
            text("UPDATE app_auth.auth_requests SET next_attempt_at = now() WHERE id = :id"),
            {"id": request_id},
        )


def test_a_worker_slower_than_its_lease_is_overtaken_and_does_nothing(
    b3: B3Stack, owned: list[uuid.UUID]
) -> None:
    """A batch processed past its lease: another worker claims the request; the slower one
    then finds a different attempt count and skips it. The work is done exactly once."""
    account, email = _account(b3)
    request_id = _store(b3, owned, "password_reset", email)
    (slow,) = _processor(b3, lease_seconds=0.0).claim(IntakeReport(), only=[request_id])
    fast = _processor(b3)
    report = fast.run_once(only=[request_id])
    assert (report.claimed, report.completed) == (1, 1)
    late = IntakeReport()
    _processor(b3).process(slow, late)
    assert (late.completed, late.skipped) == (0, 1)
    assert [row.template for row in b3.outbox(account)] == ["reset_password"]


def test_no_claim_once_a_stop_is_requested(b3: B3Stack, owned: list[uuid.UUID]) -> None:
    request_id = _store(b3, owned)
    report = _processor(b3).run_once(lambda: True, only=[request_id])
    assert report == IntakeReport()
    row = _row(b3, request_id)
    assert (row.attempts, row.leased) == (0, False)


def test_stopping_mid_pass_releases_the_rest_at_once(b3: B3Stack, owned: list[uuid.UUID]) -> None:
    ids = [_store(b3, owned) for _ in range(3)]
    checks = iter([False, False, True])  # before the claim, before item 1, before item 2
    report = _processor(b3).run_once(lambda: next(checks), only=ids)
    assert (report.claimed, report.completed, report.released) == (3, 1, 2)
    remaining = [row for row in (_row(b3, i) for i in ids) if row is not None]
    assert len(remaining) == 2
    assert all((row.attempts, row.leased) == (0, False) for row in remaining)


# ---------------------------------------------------- retries and giving up


def test_the_last_failed_attempt_deletes_the_request_with_its_address(
    b3: B3Stack, owned: list[uuid.UUID], captured: Captured
) -> None:
    email = b3.email()
    request_id = _store(b3, owned, "registration", email, attempts=MAX_ATTEMPTS - 1)
    processor = _processor(b3, handlers={"registration": _failing})
    report = processor.run_once(only=[request_id])
    assert (report.claimed, report.given_up) == (1, 1)
    assert _row(b3, request_id) is None  # the address is gone with it
    assert b3.account(email) is None
    (event,) = [e for e in captured.events if e.get("request_id") == str(request_id)]
    assert event == {
        "event": "auth.request.failed",
        "reason": "attempts_exhausted",
        "request_id": str(request_id),
    }
    assert (
        f"stored registration request given up after {MAX_ATTEMPTS} attempts"
        " (last error: RuntimeError)"
    ) in captured.text()
    for secret in (email, "victim@example.com"):
        assert secret not in captured.text()


def test_a_claim_past_the_last_attempt_gives_up_without_running(
    b3: B3Stack, owned: list[uuid.UUID], captured: Captured
) -> None:
    """A request whose last attempt crashed the worker is given up at the next claim."""
    request_id = _store(b3, owned, attempts=MAX_ATTEMPTS, last_error_class="OperationalError.57P01")
    processor = _processor(b3, handlers={"password_reset": _failing})
    report = processor.run_once(only=[request_id])
    assert (report.claimed, report.given_up, report.completed) == (0, 1, 0)
    assert _row(b3, request_id) is None
    assert (
        f"stored password_reset request given up after {MAX_ATTEMPTS} attempts"
        " (last error: OperationalError.57P01)"
    ) in captured.text()


# ------------------------------------------------------------------ maintenance


def _expired(b3: B3Stack, owned: list[uuid.UUID]) -> uuid.UUID:
    request_id = uuid.uuid4()
    with b3.db.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO app_auth.auth_requests (id, kind, email,"
                " created_at, expires_at) VALUES (:id, 'registration', :email,"
                " now() - interval '25 hours', now() - interval '1 hour')"
            ),
            {"id": request_id, "email": b3.email()},
        )
    owned.append(request_id)
    return request_id


def test_expired_requests_are_deleted_with_an_event_never_silently(
    b3: B3Stack, owned: list[uuid.UUID], captured: Captured
) -> None:
    request_id = _expired(b3, owned)
    current = _store(b3, owned)
    assert _processor(b3).claim(IntakeReport(), only=[request_id]) == []  # never processed
    while purge_batch(b3.engine, "expired_requests"):
        pass
    assert _row(b3, request_id) is None
    assert _row(b3, current) is not None  # unexpired requests stay
    assert {
        "event": "auth.request.failed",
        "reason": "request_expired",
        "request_id": str(request_id),
    } in captured.events


def test_expiry_skips_a_request_a_worker_holds(b3: B3Stack, owned: list[uuid.UUID]) -> None:
    request_id = _expired(b3, owned)
    with b3.db.connect() as holder, holder.begin():
        holder.execute(
            text("SELECT 1 FROM app_auth.auth_requests WHERE id = :id FOR UPDATE"),
            {"id": request_id},
        )
        assert purge_batch(b3.engine, "expired_requests") == 0  # skipped, never waited for
    assert _row(b3, request_id) is not None
    assert purge_batch(b3.engine, "expired_requests") == 1


# ---------------------------------------------------------- the real worker loop


def test_the_worker_processes_requests_without_smtp_and_leaves_email_pending(
    b3: B3Stack, app_database_url: str
) -> None:
    """D3: no dispatcher configured; the request is processed, the intent stays pending."""
    email = b3.email()
    assert b3.register(email, process=False).status_code == 202
    engine = create_runtime_engine(
        app_database_url, pool_size=1, pool_timeout=10, connect_timeout=10
    )
    worker = BackgroundWorker(
        engine,
        intake=IntakeProcessor(engine=engine, email_token_key=b3.runtime.email_token_key),
        dispatcher=None,
        poll_interval=0.05,
        maintenance_interval=None,
    )
    worker.start()
    try:
        deadline = time.monotonic() + 15
        while b3.stored_requests(email) and time.monotonic() < deadline:
            time.sleep(0.05)
    finally:
        worker.stop(timeout=15)
    assert b3.stored_requests(email) == []
    account = b3.account(email)
    assert account is not None
    (intent,) = b3.outbox(account.id)
    assert (intent.template, intent.status, intent.attempts) == ("verify_email", "pending", 0)


# ------------------------------------------------------------------- the routes


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("/registrations", "registration"),
        ("/email-verifications/resend", "verification_resend"),
        ("/password-resets", "password_reset"),
    ],
)
def test_every_accepted_address_is_stored_without_reading_accounts(
    b3: B3Stack, path: str, kind: str
) -> None:
    _account_id, known = _account(b3, verified=False)
    unknown = b3.email()
    for address in (known, unknown):
        assert b3.post(path, {"email": address}, process=False).status_code == 202
    rows = b3.stored_requests()
    assert sorted((r.email, r.kind, r.attempts) for r in rows) == sorted(
        [(known, kind, 0), (unknown, kind, 0)]
    )
    assert b3.process_requests().completed == 2
    assert b3.stored_requests() == []


def test_an_invalid_address_is_answered_alike_and_stores_nothing(b3: B3Stack) -> None:
    response = b3.post("/password-resets", {"email": "not an address"}, process=False)
    assert response.status_code == 202
    assert b3.stored_requests("not an address") == []
