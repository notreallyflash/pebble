"""The isolation fence for tests that run global passes (``foreign_rows_fenced``).

Rows planted before the fence stand for data another test, session or developer left in
the shared local database. A real maintenance pass and a real dispatcher pass run while
the fence holds: the planted rows must be untouched, while equivalent rows the test
creates afterwards are processed (which shows the passes really ran).
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text

from app.auth.intake_worker import IntakeProcessor
from app.auth.maintenance import run_maintenance
from app.auth.outbox import Dispatcher
from app.db.engine import create_runtime_engine
from tests.auth_support import unique_email
from tests.b3_support import MAIL_FROM, WEB_BASE_URL, RecordingSender

KEY = b"i" * 32


def _old_unverified_with_notice(connection: Connection) -> tuple[uuid.UUID, str]:
    """An unverified account eight days old (purge-eligible) with a due outbox row."""
    account_id, email = uuid.uuid4(), unique_email("fence")
    connection.execute(
        text(
            "INSERT INTO app_auth.accounts (id, email, status, created_at, updated_at)"
            " VALUES (:id, :email, 'active', now() - interval '8 days', now())"
        ),
        {"id": account_id, "email": email},
    )
    connection.execute(
        text(
            "INSERT INTO app_auth.email_outbox (id, account_id, template)"
            " VALUES (:id, :account_id, 'account_exists')"
        ),
        {"id": uuid.uuid4(), "account_id": account_id},
    )
    return account_id, email


def _expired_window(connection: Connection) -> bytes:
    subject = secrets.token_bytes(32)
    connection.execute(
        text(
            "INSERT INTO app_auth.rate_limits (action, subject_kind, subject_hmac,"
            " window_seconds, window_start, count, expires_at) VALUES ('sign_in', 'ip', :s,"
            " 3600, now() - interval '2 hours', 1, now() - interval '1 hour')"
        ),
        {"s": subject},
    )
    return subject


def _stored_requests(connection: Connection) -> tuple[uuid.UUID, uuid.UUID]:
    """One expired stored request (expiry-eligible) and one due now (claim-eligible)."""
    expired, due = uuid.uuid4(), uuid.uuid4()
    connection.execute(
        text(
            "INSERT INTO app_auth.auth_requests (id, kind, email, created_at, expires_at)"
            " VALUES (:expired, 'password_reset', :e1, now() - interval '25 hours',"
            " now() - interval '1 hour'),"
            " (:due, 'password_reset', :e2, now(), now() + interval '1 day')"
        ),
        {
            "expired": expired,
            "due": due,
            "e1": unique_email("fence"),
            "e2": unique_email("fence"),
        },
    )
    return expired, due


@pytest.fixture
def planted(b3_db: Engine) -> Iterator[dict[str, Any]]:
    with b3_db.begin() as connection:
        account_id, email = _old_unverified_with_notice(connection)
        subject = _expired_window(connection)
        requests = _stored_requests(connection)
    yield {"account_id": account_id, "email": email, "subject": subject, "requests": requests}
    with b3_db.begin() as connection:
        connection.execute(
            text("DELETE FROM app_auth.auth_requests WHERE id = ANY(:ids)"),
            {"ids": list(requests)},
        )
        connection.execute(text("DELETE FROM app_auth.accounts WHERE id = :id"), {"id": account_id})
        connection.execute(
            text("DELETE FROM app_auth.rate_limits WHERE subject_hmac = :s"), {"s": subject}
        )


@pytest.fixture
def fenced_after_planting(planted: dict[str, Any], request: pytest.FixtureRequest) -> None:
    # Requested here, so the planted rows exist before the fence is taken and the fence is
    # released (and checked) before they are deleted.
    request.getfixturevalue("foreign_rows_fenced")


def test_global_passes_skip_rows_that_existed_before_the_test(
    planted: dict[str, Any],
    fenced_after_planting: None,
    b3_db: Engine,
    app_database_url: str,
) -> None:
    with b3_db.begin() as connection:
        own_account, own_email = _old_unverified_with_notice(connection)
        own_subject = _expired_window(connection)
        own_requests = _stored_requests(connection)
    engine = create_runtime_engine(
        app_database_url, pool_size=1, pool_timeout=5, connect_timeout=10
    )
    sender = RecordingSender()
    try:
        dispatcher = Dispatcher(
            engine=engine,
            email_token_key=KEY,
            sender=sender,
            mail_from=MAIL_FROM,
            web_base_url=WEB_BASE_URL,
        )
        dispatcher.run_once()
        # Global, unrestricted claim (no ``only=``), as the real worker makes it.
        intake = IntakeProcessor(engine=engine, email_token_key=KEY).run_once()
        report = run_maintenance(engine)
    finally:
        engine.dispose()

    # The test's own rows were processed ...
    assert [message["To"] for message in sender.messages] == [own_email]
    assert report.deleted["unverified_accounts"] >= 1
    assert report.deleted["rate_limits"] >= 1
    assert report.deleted["expired_requests"] >= 1
    assert intake.completed >= 1
    with b3_db.begin() as connection:
        accounts = set(
            connection.execute(
                text("SELECT id FROM app_auth.accounts WHERE id = ANY(:ids)"),
                {"ids": [planted["account_id"], own_account]},
            ).scalars()
        )
        windows = set(
            connection.execute(
                text("SELECT subject_hmac FROM app_auth.rate_limits WHERE subject_hmac = ANY(:s)"),
                {"s": [planted["subject"], own_subject]},
            ).scalars()
        )
        stored = {
            row.id: row.attempts
            for row in connection.execute(
                text("SELECT id, attempts FROM app_auth.auth_requests WHERE id = ANY(:ids)"),
                {"ids": [*planted["requests"], *own_requests]},
            )
        }
        planted_outbox = connection.execute(
            text("SELECT status, attempts FROM app_auth.email_outbox WHERE account_id = :id"),
            {"id": planted["account_id"]},
        ).one()
    # ... and the planted ones were not (the fence re-checks every foreign row afterwards).
    assert accounts == {planted["account_id"]}
    assert windows == {planted["subject"]}
    assert tuple(planted_outbox) == ("pending", 0)
    assert stored == dict.fromkeys(planted["requests"], 0)  # own ones expired or processed
