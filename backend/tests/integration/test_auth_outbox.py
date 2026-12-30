"""Outbox dispatcher and Mailpit delivery against the real local stack (T3 B3).

The dispatcher runs as in production: its own engine (runtime role through PgBouncer, pool of
one). It claims every due row in the database, so assertions are always about the rows and
messages of the accounts a test created (the local database holds no other ``app_auth``
rows). Mailpit is the local stack's SMTP sink (``127.0.0.1:56434``; API on 56435); tests
search and delete only the messages addressed to their own random recipients.
"""

from __future__ import annotations

import re
import smtplib
import threading
import time
import uuid
from collections.abc import Iterator
from email.message import EmailMessage
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.auth.events import EVENT_FIELDS
from app.auth.mail import DeliveryError, SmtpSender
from app.auth.outbox import MAX_ATTEMPTS, Dispatcher
from app.db.engine import create_runtime_engine
from app.main import create_app
from tests.auth_support import insert_account
from tests.b3_support import (
    MAIL_FROM,
    MAILPIT_SMTP,
    NEW_PASSWORD,
    WEB,
    WEB_BASE_URL,
    WEB_ORIGIN,
    B3Stack,
    Captured,
    RecordingSender,
    cleanup,
    insert_token,
    mailpit_delete,
    mailpit_message,
    mailpit_messages,
    new_ip,
)
from tests.settings_support import make_settings

# Global passes here must never act on rows other tests or sessions left behind.
pytestmark = pytest.mark.usefixtures("foreign_rows_fenced")

LINK = re.compile(r"(http://localhost:5173/[a-z-]+)(#token=([A-Za-z0-9_-]{43}))?")


@pytest.fixture
def worker_engine(app_database_url: str) -> Iterator[Engine]:
    engine = create_runtime_engine(
        app_database_url, pool_size=1, pool_timeout=5, connect_timeout=10
    )
    yield engine
    engine.dispose()


def _dispatcher(b3: B3Stack, engine: Engine, sender: Any, **kwargs: Any) -> Dispatcher:
    return Dispatcher(
        engine=engine,
        email_token_key=b3.runtime.email_token_key,
        sender=sender,
        mail_from=MAIL_FROM,
        web_base_url=WEB_BASE_URL,
        **kwargs,
    )


def _registered(b3: B3Stack) -> tuple[uuid.UUID, str]:
    email = b3.email()
    assert b3.register(email).status_code == 202
    return b3.account_id(email), email


def _messages_to(sender: RecordingSender, email: str) -> list[EmailMessage]:
    return [m for m in sender.messages if m["To"] == email]


def _drain(dispatcher: Dispatcher) -> None:
    for _ in range(50):
        if dispatcher.run_once().claimed == 0:
            return
    raise AssertionError("the outbox never drained")


def _make_due(b3: B3Stack, outbox_id: uuid.UUID) -> None:
    with b3.db.begin() as connection:
        connection.execute(
            text("UPDATE app_auth.email_outbox SET next_attempt_at = now() WHERE id = :id"),
            {"id": outbox_id},
        )


# ------------------------------------------------------------------ delivery


def test_a_verification_email_is_sent_with_the_token_in_the_fragment(
    b3: B3Stack, worker_engine: Engine, captured: Captured
) -> None:
    account_id, email = _registered(b3)
    (intent,) = b3.outbox(account_id)
    sender = RecordingSender()
    _drain(_dispatcher(b3, worker_engine, sender))

    (message,) = _messages_to(sender, email)
    assert message["From"] == MAIL_FROM
    assert message["Subject"] == "Finish creating your Pebble account"
    assert message["Message-ID"] == f"<{intent.id}@pebble.example.com>"
    body = message.get_content()
    match = LINK.search(body)
    assert match is not None and match.group(1) == f"{WEB_BASE_URL}/verify-email"
    token = match.group(3)
    assert token == b3.live_token(account_id, "email_verification")
    assert "?" not in match.group(0)
    assert token not in str(message["Subject"])
    (row,) = b3.outbox(account_id)
    assert (row.status, row.attempts, row.lease_until) == ("sent", 1, None)
    assert row.sent_at is not None
    # The emailed link works, once.
    assert b3.create_password(token).status_code == 204
    # Events: only approved fields; logs: no address, token or link.
    sent = [e for e in captured.events if e["event"] == "auth.email.sent"]
    assert {"event": "auth.email.sent", "account_id": str(account_id)}.items() <= sent[0].items()
    assert all(set(e) <= EVENT_FIELDS for e in captured.events)
    for secret in (email, token, match.group(0)):
        assert secret not in captured.text()


def test_transient_failures_back_off_and_permanent_ones_are_dead(
    b3: B3Stack, worker_engine: Engine, captured: Captured
) -> None:
    account_id, _email = _registered(b3)
    sender = RecordingSender()
    sender.failure = ConnectionRefusedError("refused by 192.0.2.1 for someone@example.com")
    dispatcher = _dispatcher(b3, worker_engine, sender)
    dispatcher.run_once()
    (row,) = b3.outbox(account_id)
    assert (row.status, row.attempts, row.last_error_class) == (
        "pending",
        1,
        "ConnectionRefusedError",
    )
    with b3.db.begin() as connection:
        delay = connection.execute(
            text(
                "SELECT EXTRACT(EPOCH FROM next_attempt_at - now()) FROM app_auth.email_outbox"
                " WHERE id = :id"
            ),
            {"id": row.id},
        ).scalar_one()
    assert 20 < float(delay) <= 30
    dispatcher.run_once()  # not due yet: nothing claimed
    assert b3.outbox(account_id)[0].attempts == 1
    _make_due(b3, row.id)
    dispatcher.run_once()
    row = b3.outbox(account_id)[0]
    assert (row.status, row.attempts) == ("pending", 2)
    _make_due(b3, row.id)
    sender.failure = DeliveryError("SMTPRecipientsRefused", permanent=True)
    dispatcher.run_once()
    row = b3.outbox(account_id)[0]
    assert (row.status, row.attempts, row.last_error_class) == (
        "dead",
        3,
        "SMTPRecipientsRefused",
    )
    assert sender.messages == []
    reasons = [e["reason"] for e in captured.events if e["event"] == "auth.email.failed"]
    assert reasons == ["transient_failure", "transient_failure", "permanent_failure"]
    assert "192.0.2.1" not in captured.text() and "someone@example.com" not in captured.text()


def test_the_last_attempt_moves_a_row_to_dead(b3: B3Stack, worker_engine: Engine) -> None:
    account_id, _email = _registered(b3)
    (row,) = b3.outbox(account_id)
    with b3.db.begin() as connection:
        connection.execute(
            text("UPDATE app_auth.email_outbox SET attempts = :n WHERE id = :id"),
            {"n": MAX_ATTEMPTS - 1, "id": row.id},
        )
    sender = RecordingSender()
    sender.failure = TimeoutError()
    _dispatcher(b3, worker_engine, sender).run_once()
    row = b3.outbox(account_id)[0]
    assert (row.status, row.attempts, row.last_error_class) == (
        "dead",
        MAX_ATTEMPTS,
        "TimeoutError",
    )
    # A row already past the limit (crash loops) is never sent again.
    other_id, _ = _registered(b3)
    (other,) = b3.outbox(other_id)
    with b3.db.begin() as connection:
        connection.execute(
            text("UPDATE app_auth.email_outbox SET attempts = :n WHERE id = :id"),
            {"n": MAX_ATTEMPTS, "id": other.id},
        )
    sender.failure = None
    _dispatcher(b3, worker_engine, sender).run_once()
    other = b3.outbox(other_id)[0]
    assert (other.status, other.last_error_class) == ("dead", "attempts_exhausted")
    assert sender.messages == []


# ------------------------------------------------------------------ leases and claims


def test_an_expired_lease_is_recovered_and_an_active_one_is_not(
    b3: B3Stack, worker_engine: Engine
) -> None:
    account_id, email = _registered(b3)
    crashed = _dispatcher(b3, worker_engine, RecordingSender())
    from app.auth.outbox import DispatchReport

    claimed = crashed.claim(DispatchReport())  # claims, then "crashes" before sending
    assert [c.account_id for c in claimed] == [account_id]
    (row,) = b3.outbox(account_id)
    assert (row.status, row.attempts) == ("sending", 1) and row.lease_until is not None
    sender = RecordingSender()
    _dispatcher(b3, worker_engine, sender).run_once()
    assert _messages_to(sender, email) == []  # the lease still holds
    with b3.db.begin() as connection:
        connection.execute(
            text(
                "UPDATE app_auth.email_outbox SET lease_until = now() - interval '1 second'"
                " WHERE id = :id"
            ),
            {"id": row.id},
        )
    _dispatcher(b3, worker_engine, sender).run_once()
    assert len(_messages_to(sender, email)) == 1
    row = b3.outbox(account_id)[0]
    assert (row.status, row.attempts) == ("sent", 2)


def test_a_claim_never_exceeds_its_batch(b3: B3Stack, worker_engine: Engine) -> None:
    accounts = [_registered(b3) for _ in range(5)]
    from app.auth.outbox import DispatchReport

    dispatcher = _dispatcher(b3, worker_engine, RecordingSender(), batch_size=2)
    assert len(dispatcher.claim(DispatchReport())) == 2
    statuses = sorted(b3.outbox(a)[0].status for a, _ in accounts)
    assert statuses == ["pending"] * 3 + ["sending"] * 2
    _drain(dispatcher)


def test_a_dispatcher_never_waits_for_rows_another_one_holds(
    b3: B3Stack, worker_engine: Engine, app_database_url: str
) -> None:
    held_id, held_email = _registered(b3)
    _free_id, free_email = _registered(b3)
    (held,) = b3.outbox(held_id)
    sender = RecordingSender()
    with b3.db.connect() as other:
        transaction = other.begin()
        other.execute(
            text("SELECT id FROM app_auth.email_outbox WHERE id = :id FOR UPDATE"),
            {"id": held.id},
        )
        started = time.monotonic()
        _dispatcher(b3, worker_engine, sender).run_once()
        assert time.monotonic() - started < 2
        transaction.rollback()
    assert len(_messages_to(sender, free_email)) == 1
    assert _messages_to(sender, held_email) == []
    assert b3.outbox(held_id)[0].status == "pending"


def test_concurrent_dispatchers_send_each_message_exactly_once(
    b3: B3Stack, app_database_url: str
) -> None:
    accounts = [_registered(b3) for _ in range(6)]
    engines = [
        create_runtime_engine(app_database_url, pool_size=1, pool_timeout=5, connect_timeout=10)
        for _ in range(2)
    ]
    senders = [RecordingSender(), RecordingSender()]
    try:
        dispatchers = [
            _dispatcher(b3, engine, sender, batch_size=2)
            for engine, sender in zip(engines, senders, strict=True)
        ]
        barrier = threading.Barrier(2)

        def run(dispatcher: Dispatcher) -> None:
            barrier.wait(10)
            _drain(dispatcher)

        threads = [threading.Thread(target=run, args=(d,)) for d in dispatchers]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
    finally:
        for engine in engines:
            engine.dispose()
    sent = [m["To"] for sender in senders for m in sender.messages]
    for _account_id, email in accounts:
        assert sent.count(email) == 1, email
    assert all(b3.outbox(a)[0].status == "sent" for a, _ in accounts)


# ------------------------------------------------------------------ refusals


def test_a_template_paired_with_the_wrong_token_is_never_sent(
    b3: B3Stack, worker_engine: Engine
) -> None:
    account_id, email = _registered(b3)
    other_id, _other = _registered(b3)
    verification = b3.tokens(account_id, "email_verification")[0]
    with b3.db.begin() as connection:
        reset_id, _token = insert_token(
            connection, b3.runtime.email_token_key, account_id, "password_reset"
        )
        for template, token_id, target in (
            ("verify_email", reset_id, account_id),
            ("reset_password", verification.id, account_id),
            ("verify_email", verification.id, other_id),  # another account's token
        ):
            connection.execute(
                text(
                    "INSERT INTO app_auth.email_outbox (id, account_id, template, token_id)"
                    " VALUES (:id, :account_id, :template, :token_id)"
                ),
                {
                    "id": uuid.uuid4(),
                    "account_id": target,
                    "template": template,
                    "token_id": token_id,
                },
            )
    sender = RecordingSender()
    _drain(_dispatcher(b3, worker_engine, sender))
    dead = [r for r in b3.outbox(account_id) + b3.outbox(other_id) if r.status == "dead"]
    assert sorted(r.last_error_class for r in dead) == ["template_mismatch"] * 3
    # Only the two legitimate verification emails went out.
    assert (
        sorted(m["Subject"] for m in sender.messages) == ["Finish creating your Pebble account"] * 2
    )
    assert len(_messages_to(sender, email)) == 1


def test_consumed_superseded_and_expired_tokens_are_never_delivered(
    b3: B3Stack, worker_engine: Engine
) -> None:
    consumed_id, consumed_email = _registered(b3)
    token = b3.live_token(consumed_id, "email_verification")
    assert b3.create_password(token).status_code == 204
    superseded_id, superseded_email = _registered(b3)
    assert b3.post("/email-verifications/resend", {"email": superseded_email}).status_code == 202
    expired_email = b3.email()
    with b3.db.begin() as connection:
        expired_id = insert_account(connection, email=expired_email, verified=False)
        token_id, _t = insert_token(
            connection,
            b3.runtime.email_token_key,
            expired_id,
            "email_verification",
            created_seconds_ago=90000,
            expires_in_seconds=-5,
        )
        connection.execute(
            text(
                "INSERT INTO app_auth.email_outbox (id, account_id, template, token_id)"
                " VALUES (:id, :account_id, 'verify_email', :token_id)"
            ),
            {"id": uuid.uuid4(), "account_id": expired_id, "token_id": token_id},
        )
    sender = RecordingSender()
    _drain(_dispatcher(b3, worker_engine, sender))
    assert _messages_to(sender, consumed_email) == []
    assert [r.last_error_class for r in b3.outbox(consumed_id)] == ["token_not_live"]
    superseded_rows = b3.outbox(superseded_id)
    assert [(r.status, r.last_error_class) for r in superseded_rows] == [
        ("dead", "token_not_live"),
        ("sent", None),
    ]
    (sent,) = _messages_to(sender, superseded_email)
    assert b3.live_token(superseded_id, "email_verification") in sent.get_content()
    assert [r.last_error_class for r in b3.outbox(expired_id)] == ["token_not_live"]
    assert _messages_to(sender, expired_email) == []


def test_a_crash_after_delivery_resends_the_same_message(
    b3: B3Stack, worker_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id, email = _registered(b3)
    sender = RecordingSender()
    crashing = _dispatcher(b3, worker_engine, sender)

    def crash(*_args: Any, **_kwargs: Any) -> bool:
        raise RuntimeError("process died after the SMTP server accepted the message")

    monkeypatch.setattr(crashing, "_record", crash)
    with pytest.raises(RuntimeError):
        crashing.run_once()
    (row,) = b3.outbox(account_id)
    assert row.status == "sending"
    with b3.db.begin() as connection:
        connection.execute(
            text(
                "UPDATE app_auth.email_outbox SET lease_until = now() - interval '1 second'"
                " WHERE id = :id"
            ),
            {"id": row.id},
        )
    _dispatcher(b3, worker_engine, sender).run_once()
    first, second = _messages_to(sender, email)
    # At least once: the same message, with the same Message-ID, delivered twice.
    assert first["Message-ID"] == second["Message-ID"]
    assert first.get_content() == second.get_content()
    assert b3.outbox(account_id)[0].status == "sent"


def test_a_stopping_dispatcher_releases_its_unsent_claims(
    b3: B3Stack, worker_engine: Engine
) -> None:
    accounts = [_registered(b3) for _ in range(3)]
    sender = RecordingSender()
    calls = [0]

    def stop_after_first() -> bool:
        calls[0] += 1
        return calls[0] > 1

    report = _dispatcher(b3, worker_engine, sender).run_once(stop_after_first)
    assert (report.sent, report.released) == (1, report.claimed - 1)
    statuses = sorted(b3.outbox(a)[0].status for a, _ in accounts)
    assert statuses.count("sent") == 1 and "sending" not in statuses


# ------------------------------------------------------------------ Mailpit


@pytest.fixture
def mailpit() -> Iterator[list[str]]:
    recipients: list[str] = []
    yield recipients
    mailpit_delete(recipients)


def _wait_for_mail(recipient: str, count: int = 1, timeout: float = 15) -> list[dict[str, Any]]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        messages = mailpit_messages(recipient)
        if len(messages) >= count:
            return messages
        time.sleep(0.2)
    raise AssertionError(f"no message for the test recipient within {timeout} s")


def _link(message: dict[str, Any]) -> re.Match[str]:
    body = mailpit_message(message["ID"])["Text"]
    match = LINK.search(body)
    assert match is not None
    return match


def _smtp() -> SmtpSender:
    return SmtpSender(MAILPIT_SMTP[0], MAILPIT_SMTP[1], "none", 5.0)


def test_mailpit_receives_a_working_verification_link(
    b3: B3Stack, worker_engine: Engine, mailpit: list[str]
) -> None:
    account_id, email = _registered(b3)
    mailpit.append(email)
    _drain(_dispatcher(b3, worker_engine, _smtp()))
    (message,) = _wait_for_mail(email)
    assert message["Subject"] == "Finish creating your Pebble account"
    assert message["From"]["Address"] == MAIL_FROM
    (outbox_row,) = b3.outbox(account_id)
    assert message["MessageID"] == f"{outbox_row.id}@pebble.example.com"
    match = _link(message)
    assert match.group(1) == f"{WEB_BASE_URL}/verify-email" and match.group(2)
    token = match.group(3)
    assert b3.create_password(token).status_code == 204
    replay = b3.create_password(token)
    assert replay.status_code == 400  # the emailed token cannot be replayed


def test_mailpit_receives_a_working_reset_link(
    b3: B3Stack, worker_engine: Engine, mailpit: list[str]
) -> None:
    email = b3.email()
    mailpit.append(email)
    with b3.db.begin() as connection:
        account_id = insert_account(connection, email=email)
    assert b3.post("/password-resets", {"email": email}).status_code == 202
    _drain(_dispatcher(b3, worker_engine, _smtp()))
    (message,) = _wait_for_mail(email)
    assert message["Subject"] == "Choose a new Pebble password"
    match = _link(message)
    assert match.group(1) == f"{WEB_BASE_URL}/reset-password"
    response = b3.post(
        "/password-resets/complete", {"token": match.group(3), "password": NEW_PASSWORD}
    )
    assert response.status_code == 204
    signed_in = b3.client.post(
        "/v1/auth/web/sign-in", json={"email": email, "password": NEW_PASSWORD}, headers=WEB
    )
    assert signed_in.status_code == 200
    # The password_changed notice follows, without any token.
    _drain(_dispatcher(b3, worker_engine, _smtp()))
    messages = _wait_for_mail(email, 2)
    notice = next(m for m in messages if m["Subject"] == "Your Pebble password was changed")
    assert _link(notice).group(2) is None
    assert [r.status for r in b3.outbox(account_id)] == ["sent", "sent"]


def test_an_unreachable_smtp_server_is_a_transient_failure(
    b3: B3Stack, worker_engine: Engine
) -> None:
    account_id, _email = _registered(b3)
    # Port 9 on loopback: nothing listens there in the local stack or CI.
    _dispatcher(b3, worker_engine, SmtpSender("127.0.0.1", 9, "none", 2.0)).run_once()
    (row,) = b3.outbox(account_id)
    # Refused on Linux; Windows retries the SYN and times out. Both are transient.
    assert row.status == "pending"
    assert row.last_error_class in ("ConnectionRefusedError", "TimeoutError")


def test_mailpit_refuses_nothing_but_smtp_errors_are_classified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Classification of SMTP replies (Mailpit accepts everything, so the reply is simulated).
    class Refusing(smtplib.SMTP):
        def send_message(self, *_args: Any, **_kwargs: Any) -> Any:
            raise smtplib.SMTPRecipientsRefused({"x@example.com": (550, b"no such user")})

    monkeypatch.setattr(smtplib, "SMTP", Refusing)
    with pytest.raises(DeliveryError) as error:
        _smtp().send(EmailMessage())
    assert (error.value.error_class, error.value.permanent) == ("SMTPRecipientsRefused", True)
    assert "no such user" not in str(error.value)


def test_the_application_worker_delivers_through_mailpit(
    app_database_url: str, b3_db: Engine, mailpit: list[str]
) -> None:
    """End to end: the lifespan starts the worker with Mailpit settings; a registration's
    email arrives without any test code running the dispatcher."""
    settings = make_settings(
        app_database_url,
        web_origins=(WEB_ORIGIN,),
        smtp_host=MAILPIT_SMTP[0],
        smtp_port=MAILPIT_SMTP[1],
        smtp_security="none",
        mail_from=MAIL_FROM,
        web_base_url=WEB_BASE_URL,
        email_poll_interval_seconds=0.2,
        auth_worker_enabled=True,  # off by default in tests; maintenance stays off
    )
    app = create_app(settings)
    email = f"worker.{uuid.uuid4().hex[:12]}@example.com"
    mailpit.append(email)
    ip = new_ip()
    try:
        with TestClient(app, base_url="https://testserver", client=(ip, 50000)) as client:
            assert app.state.auth is not None
            response = client.post("/v1/auth/registrations", json={"email": email}, headers=WEB)
            assert response.status_code == 202
            (message,) = _wait_for_mail(email)
            assert _link(message).group(1) == f"{WEB_BASE_URL}/verify-email"
            worker = next(t for t in threading.enumerate() if t.name == "pebble-auth-worker")
        worker.join(5)
        assert not worker.is_alive()  # stopped with the application
    finally:
        cleanup(b3_db, _key(), [email], [ip])


def _key() -> bytes:
    from pydantic import SecretStr

    from app.config import decode_key
    from tests.settings_support import TEST_KEYS

    return decode_key(SecretStr(TEST_KEYS["rate_limit_hmac_key"]))
