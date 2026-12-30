"""Test support for the T3 B3 flows against the real local stack.

Everything runs as ``pebble_backend`` through PgBouncer. Accounts created by a test (through
the API or directly) are tracked by address and deleted afterwards, which cascades to their
credential, sessions, tokens and outbox rows; the rate-limit rows of every subject a test
used are deleted too. Each test has its own client IP from 198.18.0.0/15 (reserved for
benchmarking), so per-IP limits never cross tests.

Rows that must look old (expired tokens, week-old unverified accounts, finished outbox rows)
are inserted with explicit timestamps by the runtime role, which may insert any column; it
cannot update ``created_at`` or ``expires_at``, and no test needs the owner for that.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import secrets
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.pool import NullPool

from app.auth.breach import BreachResult
from app.auth.crypto import (
    EmailTokenPurpose,
    derive_email_token,
    new_seed,
    subject_digest,
    token_digest,
)
from app.auth.intake_worker import IntakeProcessor, IntakeReport
from app.auth.passwords import PasswordHasher
from app.auth.runtime import AuthRuntime
from app.main import create_app
from tests.auth_support import FAST_HASHER, PASSWORD, purge_profiles, unique_email
from tests.settings_support import make_settings

WEB_ORIGIN = "https://app.example.com"
WEB = {"Origin": WEB_ORIGIN}
NEW_PASSWORD = "a different long passphrase"  # noqa: S105 - a test password
MAILPIT_SMTP = ("127.0.0.1", 56434)
MAILPIT_API = "http://127.0.0.1:56435/api/v1"
MAIL_FROM = "no-reply@pebble.example.com"
WEB_BASE_URL = "http://localhost:5173"
EVENT_LOGGER = "pebble.auth.events"


class StubBreach:
    """Breached-password checker stub: answers ``result``; records each call and how many
    pooled connections of the application engine were checked out at that moment."""

    def __init__(self) -> None:
        self.result = BreachResult.NOT_FOUND
        self.calls = 0
        self.checked_out: list[int] = []
        self.engine: Engine | None = None

    def check(self, password: str) -> BreachResult:
        self.calls += 1
        if self.engine is not None:
            self.checked_out.append(self.engine.pool.checkedout())  # type: ignore[attr-defined]
        return self.result


class SpyHasher:
    """A real (fast) hasher that records each call and the checked-out connection count."""

    def __init__(self, inner: PasswordHasher = FAST_HASHER) -> None:
        self.inner = inner
        self.calls: list[str] = []
        self.checked_out: list[int] = []
        self.engine: Engine | None = None
        self.lock = threading.Lock()

    def _record(self, name: str) -> None:
        with self.lock:
            self.calls.append(name)
            if self.engine is not None:
                self.checked_out.append(self.engine.pool.checkedout())  # type: ignore[attr-defined]

    def verify(self, stored: str, password: str) -> bool:
        self._record("verify")
        return self.inner.verify(stored, password)

    def verify_unknown_account(self, password: str) -> bool:
        self._record("verify_unknown_account")
        return self.inner.verify_unknown_account(password)

    def hash(self, password: str) -> str:
        self._record("hash")
        return self.inner.hash(password)

    def needs_rehash(self, stored: str) -> bool:
        return self.inner.needs_rehash(stored)


class RecordingSender:
    """An ``EmailSender`` that keeps messages in memory, or fails as told."""

    def __init__(self) -> None:
        self.messages: list[EmailMessage] = []
        self.failure: Exception | None = None

    def send(self, message: EmailMessage) -> None:
        if self.failure is not None:
            raise self.failure
        self.messages.append(message)


def new_ip() -> str:
    return f"198.18.{secrets.randbelow(256)}.{secrets.randbelow(254) + 1}"


@dataclass
class B3Stack:
    app: FastAPI
    client: TestClient
    db: Engine
    ip: str
    hasher: SpyHasher
    breach: StubBreach
    emails: list[str] = field(default_factory=list)
    ips: list[str] = field(default_factory=list)

    @property
    def runtime(self) -> AuthRuntime:
        runtime: AuthRuntime = self.app.state.auth
        return runtime

    @property
    def engine(self) -> Engine:
        engine: Engine = self.app.state.engine
        return engine

    def email(self, prefix: str = "b3") -> str:
        address = unique_email(prefix)
        self.emails.append(address)
        return address

    def post(
        self,
        path: str,
        body: dict[str, Any],
        headers: dict[str, str] | None = None,
        *,
        process: bool = True,
    ) -> httpx.Response:
        """POST to ``/v1/auth{path}``. After an accepted registration, resend or reset
        request the stored requests of this stack's addresses are processed, as the worker
        would (``process=False`` leaves them stored)."""
        # Every submitted address (even an invalid one) is a rate-limit subject to clean up.
        submitted = body.get("email")
        if isinstance(submitted, str) and submitted not in self.emails:
            self.emails.append(submitted)
        response: httpx.Response = self.client.post(
            f"/v1/auth{path}", json=body, headers=WEB if headers is None else headers
        )
        if process and path in INTAKE_PATHS and response.status_code == 202:
            self.process_requests()
        return response

    def register(
        self,
        email: str,
        headers: dict[str, str] | None = None,
        *,
        process: bool = True,
    ) -> httpx.Response:
        if email not in self.emails:
            self.emails.append(email)
        return self.post("/registrations", {"email": email}, headers, process=process)

    def check_link(self, token: str) -> httpx.Response:
        return self.post("/email-verifications/check", {"token": token})

    def create_password(self, token: str, password: str = PASSWORD) -> httpx.Response:
        return self.post("/email-verifications", {"token": token, "password": password})

    @property
    def processor(self) -> IntakeProcessor:
        return IntakeProcessor(engine=self.engine, email_token_key=self.runtime.email_token_key)

    def stored_requests(self, email: str | None = None) -> list[Any]:
        """This stack's stored (pending) requests."""
        emails = self.emails if email is None else [email]
        with self.db.begin() as connection:
            return list(
                connection.execute(
                    text(
                        "SELECT id, kind, email::text AS email, attempts,"
                        " next_attempt_at, last_error_class, created_at, expires_at"
                        " FROM app_auth.auth_requests"
                        " WHERE email = ANY(CAST(:emails AS public.citext[]))"
                        " ORDER BY created_at, id"
                    ),
                    {"emails": emails},
                )
            )

    def process_requests(self) -> IntakeReport:
        """Process this stack's due stored requests (never anyone else's)."""
        return process_requests(
            self.engine,
            self.runtime.email_token_key,
            [row.id for row in self.stored_requests()],
        )

    def account(self, email: str) -> Any:
        with self.db.begin() as connection:
            return connection.execute(
                text(
                    "SELECT a.id, a.status, a.email_verified_at, a.created_at, c.password_hash,"
                    " c.version FROM app_auth.accounts AS a"
                    " LEFT JOIN app_auth.password_credentials AS c ON c.account_id = a.id"
                    " WHERE a.email = CAST(:email AS public.citext)"
                ),
                {"email": email},
            ).one_or_none()

    def account_id(self, email: str) -> uuid.UUID:
        row = self.account(email)
        assert row is not None
        account_id: uuid.UUID = row.id
        return account_id

    def tokens(self, account_id: uuid.UUID, purpose: str | None = None) -> list[Any]:
        with self.db.begin() as connection:
            return list(
                connection.execute(
                    text(
                        "SELECT id, purpose, seed, token_hash, created_at, expires_at,"
                        " consumed_at, superseded_at FROM app_auth.account_tokens"
                        " WHERE account_id = :id AND (CAST(:purpose AS text) IS NULL"
                        " OR purpose = CAST(:purpose AS text)) ORDER BY created_at, id"
                    ),
                    {"id": account_id, "purpose": purpose},
                )
            )

    def outbox(self, account_id: uuid.UUID) -> list[Any]:
        with self.db.begin() as connection:
            return list(
                connection.execute(
                    text(
                        "SELECT id, template, token_id, status, attempts, next_attempt_at,"
                        " lease_until, last_error_class, created_at, sent_at"
                        " FROM app_auth.email_outbox WHERE account_id = :id"
                        " ORDER BY created_at, id"
                    ),
                    {"id": account_id},
                )
            )

    def emailed_token(self, token_row: Any) -> str:
        """The token the dispatcher would put in the link (re-derived from the seed)."""
        purpose: EmailTokenPurpose = token_row.purpose
        return derive_email_token(self.runtime.email_token_key, purpose, bytes(token_row.seed))

    def live_token(self, account_id: uuid.UUID, purpose: str) -> str:
        live = [
            row
            for row in self.tokens(account_id, purpose)
            if row.consumed_at is None and row.superseded_at is None
        ]
        assert len(live) == 1, live
        return self.emailed_token(live[0])

    def sessions(self, account_id: uuid.UUID) -> list[Any]:
        with self.db.begin() as connection:
            return list(
                connection.execute(
                    text(
                        "SELECT id, client_type, revoked_at, revoked_reason"
                        " FROM app_auth.sessions WHERE account_id = :id ORDER BY created_at"
                    ),
                    {"id": account_id},
                )
            )

    def cleanup(self) -> None:
        cleanup(self.db, self.runtime.rate_limit_key, self.emails, [self.ip, *self.ips])


INTAKE_PATHS = frozenset({"/registrations", "/email-verifications/resend", "/password-resets"})


def process_requests(
    engine: Engine, email_token_key: bytes, request_ids: list[uuid.UUID]
) -> IntakeReport:
    """Process exactly these stored requests now, as the worker would; the combined report."""
    total = IntakeReport()
    if not request_ids:
        return total
    processor = IntakeProcessor(engine=engine, email_token_key=email_token_key)
    while True:
        report = processor.run_once(only=request_ids)
        for name in ("claimed", "completed", "retried", "given_up", "skipped", "released"):
            setattr(total, name, getattr(total, name) + getattr(report, name))
        if report.claimed == 0:
            return total


def cleanup(db: Engine, rate_limit_key: bytes, emails: list[str], ips: list[str]) -> None:
    subjects = [subject_digest(rate_limit_key, "ip", ip) for ip in ips]
    for email in emails:
        folded = email.lower()
        subjects.append(subject_digest(rate_limit_key, "email", folded))
        subjects += [subject_digest(rate_limit_key, "email_ip", f"{folded}\n{ip}") for ip in ips]
    with db.begin() as connection:
        ids = [
            row.id
            for row in connection.execute(
                text(
                    "SELECT id FROM app_auth.accounts"
                    " WHERE email = ANY(CAST(:emails AS public.citext[]))"
                ),
                {"emails": emails},
            )
        ]
        subjects += [subject_digest(rate_limit_key, "account", str(i)) for i in ids]
        connection.execute(
            text("DELETE FROM app_auth.rate_limits WHERE subject_hmac = ANY(:s)"),
            {"s": subjects},
        )
        connection.execute(text("DELETE FROM app_auth.accounts WHERE id = ANY(:ids)"), {"ids": ids})
        purge_profiles(connection, ids)
        connection.execute(
            text(
                "DELETE FROM app_auth.auth_requests"
                " WHERE email = ANY(CAST(:emails AS public.citext[]))"
            ),
            {"emails": emails},
        )


@pytest.fixture
def b3_db(app_database_url: str) -> Iterator[Engine]:
    engine = create_engine(
        app_database_url,
        poolclass=NullPool,
        # Addresses, hashes and digests stay out of a failing statement's error message.
        hide_parameters=True,
        connect_args={"prepare_threshold": None},
    )
    yield engine
    engine.dispose()


@pytest.fixture
def b3(app_database_url: str, b3_db: Engine) -> Iterator[B3Stack]:
    ip = new_ip()
    app = create_app(make_settings(app_database_url, web_origins=(WEB_ORIGIN,)))
    hasher = SpyHasher()
    breach = StubBreach()
    with TestClient(
        app, base_url="https://testserver", client=(ip, 50000), raise_server_exceptions=False
    ) as client:
        app.state.auth = dataclasses.replace(app.state.auth, hasher=hasher, breach=breach)
        hasher.engine = app.state.engine
        breach.engine = app.state.engine
        stack = B3Stack(app, client, b3_db, ip, hasher, breach)
        try:
            yield stack
        finally:
            stack.cleanup()


# Tables a global pass (outbox claim, maintenance) can act on. Every row in them that exists
# when a fenced test starts belongs to someone else.
FENCED_TABLES = (
    "accounts",
    "password_credentials",
    "sessions",
    "account_tokens",
    "email_outbox",
    "rate_limits",
    "auth_requests",
)


def _foreign_rows(connection: Connection) -> dict[str, set[str]]:
    return {
        table: set(
            connection.execute(
                text(f"SELECT t::text FROM app_auth.{table} AS t")  # noqa: S608 - fixed names
            ).scalars()
        )
        for table in FENCED_TABLES
    }


@pytest.fixture
def foreign_rows_fenced(owner_url: Any) -> Iterator[dict[str, set[str]]]:
    """Isolate a test that runs a global pass from rows it did not create.

    The dispatcher's claim and every maintenance task select their rows with
    ``FOR UPDATE SKIP LOCKED``. Over a direct owner connection (not through PgBouncer, so
    it takes none of the runtime's two server connections), this fixture locks every row
    present when the test starts with ``FOR NO KEY UPDATE``, which those statements skip
    and which foreign-key checks (``FOR KEY SHARE``) do not wait for. After the test it
    asserts that every one of those rows still exists, unchanged. Rows the test creates
    are not locked and are processed normally.
    """
    engine = create_engine(owner_url, poolclass=NullPool, connect_args={"prepare_threshold": None})
    try:
        with engine.connect() as connection:
            transaction = connection.begin()
            before = _foreign_rows(connection)
            for table in FENCED_TABLES:
                connection.execute(
                    text(f"SELECT 1 FROM app_auth.{table} FOR NO KEY UPDATE")  # noqa: S608
                )
            try:
                yield before
            finally:
                transaction.rollback()  # releases the locks
        with engine.connect() as connection:
            after = _foreign_rows(connection)
    finally:
        engine.dispose()
    for table in FENCED_TABLES:
        touched = before[table] - after[table]
        assert not touched, f"a global pass changed {len(touched)} foreign {table} row(s)"


def insert_token(
    connection: Connection,
    key: bytes,
    account_id: uuid.UUID,
    purpose: EmailTokenPurpose,
    *,
    created_seconds_ago: float = 0,
    expires_in_seconds: float = 3600,
) -> tuple[uuid.UUID, str]:
    """A live token row with explicit times (relative to database ``now()``); its token."""
    seed = new_seed()
    token = derive_email_token(key, purpose, seed)
    token_id = uuid.uuid4()
    connection.execute(
        text(
            "INSERT INTO app_auth.account_tokens"
            " (id, account_id, purpose, seed, token_hash, created_at, expires_at)"
            " VALUES (:id, :account_id, :purpose, :seed, :hash,"
            " now() - make_interval(secs => :ago), now() + make_interval(secs => :ttl))"
        ),
        {
            "id": token_id,
            "account_id": account_id,
            "purpose": purpose,
            "seed": seed,
            "hash": token_digest(token),
            "ago": created_seconds_ago,
            "ttl": expires_in_seconds,
        },
    )
    return token_id, token


# ------------------------------------------------------------------------ Mailpit


def mailpit_messages(recipient: str) -> list[dict[str, Any]]:
    response = httpx.get(f"{MAILPIT_API}/search", params={"query": f'to:"{recipient}"'}, timeout=5)
    response.raise_for_status()
    messages: list[dict[str, Any]] = response.json()["messages"]
    return messages


def mailpit_message(message_id: str) -> dict[str, Any]:
    response = httpx.get(f"{MAILPIT_API}/message/{message_id}", timeout=5)
    response.raise_for_status()
    message: dict[str, Any] = response.json()
    return message


def mailpit_headers(message_id: str) -> dict[str, list[str]]:
    response = httpx.get(f"{MAILPIT_API}/message/{message_id}/headers", timeout=5)
    response.raise_for_status()
    headers: dict[str, list[str]] = response.json()
    return headers


def mailpit_delete(recipients: list[str]) -> None:
    """Delete only the messages addressed to these (random, per-test) recipients."""
    ids = [m["ID"] for r in recipients for m in mailpit_messages(r)]
    if ids:
        httpx.request(
            "DELETE", f"{MAILPIT_API}/messages", json={"IDs": ids}, timeout=5
        ).raise_for_status()


# ------------------------------------------------------------------------ logs


class Captured(logging.Handler):
    """Every record of every logger, rendered, plus security-event payloads."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []
        self.events: list[dict[str, Any]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(f"{record.name} {record.levelname} {record.getMessage()}")
        if record.exc_info:
            self.lines.append(logging.Formatter().formatException(record.exc_info))
        payload = getattr(record, "auth_event", None)
        if payload is not None:
            self.events.append(dict(payload))
            assert json.loads(record.getMessage()) == payload

    def text(self) -> str:
        return "\n".join(self.lines)


@pytest.fixture
def captured() -> Iterator[Captured]:
    handler = Captured()
    root = logging.getLogger()
    previous = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield handler
    finally:
        root.removeHandler(handler)
        root.setLevel(previous)


__all__ = [
    "MAILPIT_API",
    "MAILPIT_SMTP",
    "MAIL_FROM",
    "NEW_PASSWORD",
    "PASSWORD",
    "WEB",
    "WEB_BASE_URL",
    "WEB_ORIGIN",
    "B3Stack",
    "Captured",
    "RecordingSender",
    "SpyHasher",
    "StubBreach",
    "b3",
    "b3_db",
    "captured",
    "cleanup",
    "foreign_rows_fenced",
    "insert_token",
    "mailpit_delete",
    "mailpit_message",
    "mailpit_messages",
    "new_ip",
    "process_requests",
]
