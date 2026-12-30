"""Unit tests for T3 B3 pieces that need no database: the application lifespan's
authentication resources, the background worker, email rendering and SMTP failure
classification, the outbox backoff and refusal rules, and security-event payloads."""

from __future__ import annotations

import json
import logging
import smtplib
import threading
import time
import uuid
from datetime import timedelta
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, cast

import pytest
from fastapi.testclient import TestClient

import app.auth.runtime as runtime_module
import app.auth.worker as worker_module
import app.main as main_module
from app.auth import events, intake
from app.auth.events import EVENT_FIELDS
from app.auth.intake_worker import error_class
from app.auth.mail import DeliveryError, SmtpSender, email_link, render
from app.auth.outbox import BACKOFF_MAX_SECONDS, MAX_ATTEMPTS, backoff, refusal
from app.auth.worker import BackgroundWorker, build_worker
from app.config import Settings
from app.main import create_app
from tests.settings_support import make_settings

URL = "postgresql+psycopg://pebble_backend:x@127.0.0.1:56433/pebble"


# ------------------------------------------------------------- lifespan resources


class FakeChecker:
    instances: ClassVar[list[FakeChecker]] = []

    def __init__(self, base_url: str) -> None:
        self.closed = 0
        FakeChecker.instances.append(self)

    def check(self, password: str) -> Any:
        raise AssertionError("not used")

    def close(self) -> None:
        self.closed += 1


@pytest.fixture
def fake_checker(monkeypatch: pytest.MonkeyPatch) -> type[FakeChecker]:
    FakeChecker.instances = []
    monkeypatch.setattr(runtime_module, "HibpRangeChecker", FakeChecker)
    monkeypatch.setattr(main_module, "check_runtime_role", lambda _engine: None)
    return FakeChecker


def test_one_runtime_and_one_checker_per_lifespan_closed_once(
    fake_checker: type[FakeChecker],
) -> None:
    app = create_app(make_settings(URL, hibp_enabled=True))
    with TestClient(app):
        published = app.state.auth
        assert len(fake_checker.instances) == 1
        assert published.breach is fake_checker.instances[0]
        assert fake_checker.instances[0].closed == 0
    assert fake_checker.instances[0].closed == 1
    assert app.state.auth is None and app.state.engine is None


def test_a_failing_role_guard_creates_no_runtime(
    fake_checker: type[FakeChecker], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_engine: Any) -> None:
        raise RuntimeError("role guard refused")

    monkeypatch.setattr(main_module, "check_runtime_role", refuse)
    app = create_app(make_settings(URL, hibp_enabled=True))
    with pytest.raises(RuntimeError, match="role guard refused"), TestClient(app):
        pass
    assert fake_checker.instances == []
    assert app.state.auth is None


class FakeWorker:
    def __init__(self, *, fail_start: bool = False, fail_stop: bool = False) -> None:
        self.fail_start, self.fail_stop = fail_start, fail_stop
        self.started = self.stopped = 0

    def start(self) -> None:
        self.started += 1
        if self.fail_start:
            raise RuntimeError("worker could not start")

    def stop(self) -> None:
        self.stopped += 1
        if self.fail_stop:
            raise RuntimeError("worker could not stop")


@pytest.mark.parametrize(
    ("worker", "phase"),
    [
        (FakeWorker(fail_start=True), "startup"),
        (FakeWorker(fail_stop=True), "shutdown"),
        ("raise", "startup"),
    ],
)
def test_worker_failures_still_close_the_checker_exactly_once(
    fake_checker: type[FakeChecker],
    monkeypatch: pytest.MonkeyPatch,
    worker: Any,
    phase: str,
) -> None:
    def build(_settings: Any, _key: bytes) -> Any:
        if worker == "raise":
            raise RuntimeError("worker could not be built")
        return worker

    monkeypatch.setattr(main_module, "build_worker", build)
    app = create_app(make_settings(URL, hibp_enabled=True))
    with pytest.raises(RuntimeError), TestClient(app):
        assert phase == "shutdown"
    (checker,) = fake_checker.instances
    assert checker.closed == 1
    assert app.state.auth is None and app.state.engine is None
    if isinstance(worker, FakeWorker):
        assert worker.stopped == 1


def test_no_worker_only_when_a_test_environment_disables_it() -> None:
    assert build_worker(make_settings(URL), b"k" * 32) is None


def test_the_worker_runs_stored_requests_without_smtp_or_maintenance() -> None:
    """D3: requests are processed with no SMTP configured; outbox intents stay pending."""
    worker = build_worker(make_settings(URL, auth_worker_enabled=True), b"k" * 32)
    assert worker is not None
    try:
        assert worker.dispatcher is None and worker.maintenance_interval is None
        assert worker.intake is not None and worker.intake.engine is worker.engine
        assert worker.intake.email_token_key == b"k" * 32
    finally:
        worker.engine.dispose()


@pytest.mark.parametrize("environment", ["production", "development"])
def test_the_worker_cannot_be_disabled_outside_tests(environment: str) -> None:
    with pytest.raises(ValueError, match="auth_worker_enabled"):
        make_settings(URL, environment=environment, auth_worker_enabled=False)


def test_the_environment_defaults_to_production_with_the_worker_on() -> None:
    fields = Settings.model_fields
    assert fields["environment"].default == "production"
    assert fields["auth_worker_enabled"].default is True


def test_the_worker_has_its_own_one_connection_pool() -> None:
    settings = make_settings(
        URL,
        auth_worker_enabled=True,
        smtp_host="127.0.0.1",
        smtp_port=56434,
        smtp_security="none",
        mail_from="no-reply@pebble.example.com",
        web_base_url="http://localhost:5173",
        smtp_timeout_seconds=3.5,
    )
    worker = build_worker(settings, b"k" * 32)
    assert worker is not None and worker.dispatcher is not None
    try:
        assert worker.engine.pool.size() == 1  # type: ignore[attr-defined]
        assert worker.engine.pool._max_overflow == 0  # type: ignore[attr-defined]
        assert worker.dispatcher.engine is worker.engine
        sender = worker.dispatcher.sender
        assert isinstance(sender, SmtpSender)
        assert (sender.host, sender.port, sender.security, sender.timeout) == (
            "127.0.0.1",
            56434,
            "none",
            3.5,
        )
    finally:
        worker.engine.dispose()


# ------------------------------------------------------------- background worker


class FakeEngine:
    def __init__(self) -> None:
        self.disposed = 0

    def dispose(self) -> None:
        self.disposed += 1


class FakeDispatcher:
    batch_size = 5

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.passes = 0

    def run_once(self, should_stop: Any) -> Any:
        self.passes += 1
        if self.fail:
            raise RuntimeError("secret detail someone@example.com")
        return SimpleNamespace(claimed=0)


def test_the_worker_stops_promptly_and_disposes_its_engine() -> None:
    engine = FakeEngine()
    dispatcher = FakeDispatcher()
    worker = BackgroundWorker(
        cast(Any, engine),
        intake=None,
        dispatcher=cast(Any, dispatcher),
        poll_interval=30,
        maintenance_interval=None,
    )
    worker.start()
    deadline = time.monotonic() + 5
    while dispatcher.passes == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    started = time.monotonic()
    assert worker.stop(timeout=5) is True
    assert time.monotonic() - started < 2  # does not wait out the 30 s poll interval
    assert engine.disposed == 1
    assert not any(t.name == "pebble-auth-worker" for t in threading.enumerate())


class GuardedEngine(FakeEngine):
    """Records a dispose that happens while a pass is still using the engine."""

    def __init__(self) -> None:
        super().__init__()
        self.in_use = False
        self.disposed_in_use = 0

    def dispose(self) -> None:
        if self.in_use:
            self.disposed_in_use += 1
        super().dispose()


class StuckIntake:
    """A request pass that does not return until released (a pass slower than the stop
    timeout: a hung SMTP-free database call, say)."""

    batch_size = 10

    def __init__(self, engine: GuardedEngine) -> None:
        self.engine = engine
        self.entered = threading.Event()
        self.release = threading.Event()

    def run_once(self, should_stop: Any) -> Any:
        self.engine.in_use = True
        self.entered.set()
        self.release.wait(20)
        self.engine.in_use = False
        return SimpleNamespace(claimed=0)


def test_a_worker_that_outlives_its_stop_timeout_keeps_its_engine_until_it_ends(
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = GuardedEngine()
    intake = StuckIntake(engine)
    worker = BackgroundWorker(
        cast(Any, engine),
        intake=cast(Any, intake),
        dispatcher=None,
        poll_interval=30,
        maintenance_interval=None,
    )
    worker.start()
    assert intake.entered.wait(5)
    with caplog.at_level(logging.WARNING, logger="pebble.auth.worker"):
        started = time.monotonic()
        assert worker.stop(timeout=0.2) is False
        assert time.monotonic() - started < 2  # the timeout is not extended
        assert engine.disposed == 0  # not disposed under the running pass
        assert "did not stop within 0.2 s" in caplog.text
        intake.release.set()
        deadline = time.monotonic() + 5
        while engine.disposed == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
    assert (engine.disposed, engine.disposed_in_use) == (1, 0)  # once, after the pass
    assert "engine disposed" in caplog.text
    deadline = time.monotonic() + 5
    while any(t.name == "pebble-auth-worker" for t in threading.enumerate()):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert worker.stop(timeout=1) is True  # a second stop changes nothing
    assert engine.disposed == 1


def test_stopping_a_worker_that_never_started_disposes_its_engine_once() -> None:
    engine = FakeEngine()
    worker = BackgroundWorker(
        cast(Any, engine), intake=None, dispatcher=None, poll_interval=1, maintenance_interval=None
    )
    assert worker.stop() is True and worker.stop() is True
    assert engine.disposed == 1


def test_a_failing_pass_is_logged_by_class_only_and_the_loop_continues(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    maintenance: list[int] = []
    monkeypatch.setattr(worker_module, "run_maintenance", lambda _e: maintenance.append(1))
    dispatcher = FakeDispatcher(fail=True)
    worker = BackgroundWorker(
        cast(Any, FakeEngine()),
        intake=None,
        dispatcher=cast(Any, dispatcher),
        poll_interval=0.01,
        maintenance_interval=0.01,
    )
    with caplog.at_level(logging.WARNING, logger="pebble.auth.worker"):
        worker.start()
        deadline = time.monotonic() + 5
        while dispatcher.passes < 3 and time.monotonic() < deadline:
            time.sleep(0.01)
        worker.stop(timeout=5)
    assert dispatcher.passes >= 3 and maintenance
    assert "email dispatch pass failed: RuntimeError" in caplog.text
    assert "someone@example.com" not in caplog.text and "secret detail" not in caplog.text


# ------------------------------------------------------------- email rendering


def _render(template: Any, token: str | None) -> EmailMessage:
    return render(
        outbox_id=uuid.UUID(int=7),
        template=template,
        to_address="person@example.com",
        mail_from="no-reply@pebble.example.com",
        web_base_url="https://app.example.com",
        token=token,
    )


@pytest.mark.parametrize(
    ("template", "path"),
    [("verify_email", "/verify-email"), ("reset_password", "/reset-password")],
)
def test_token_links_carry_the_token_only_in_the_fragment(template: Any, path: str) -> None:
    token = "A" * 43
    message = _render(template, token)
    body = message.get_content()
    assert f"https://app.example.com{path}#token={token}" in body
    assert "?" not in body and f"/{token}" not in body
    assert token not in str(message["Subject"])
    assert message["Message-ID"] == f"<{uuid.UUID(int=7)}@pebble.example.com>"
    assert message["Auto-Submitted"] == "auto-generated"
    assert message.get_content_type() == "text/plain"


def test_the_verification_email_asks_for_a_password_and_reassures_a_stranger() -> None:
    message = _render("verify_email", "A" * 43)
    assert message["Subject"] == "Finish creating your Pebble account"
    body = " ".join(message.get_content().split())
    assert "confirm your email address and choose a password" in body
    assert "within 24 hours" in body and "use the newest" in body
    assert "If you didn't ask for a Pebble account, ignore this message." in body
    assert "person@example.com" not in body  # nobody's input or address is repeated


def test_notices_carry_no_token() -> None:
    assert email_link("https://a.example", "account_exists", None) == "https://a.example/sign-in"
    body = _render("password_changed", None).get_content()
    assert "#token=" not in body and "https://app.example.com/reset-password" in body


def test_a_recipient_with_a_line_break_is_refused() -> None:
    with pytest.raises(ValueError, match="line break"):
        render(
            outbox_id=uuid.uuid4(),
            template="account_exists",
            to_address="a@example.com\r\nBcc: b@example.com",
            mail_from="no-reply@pebble.example.com",
            web_base_url="https://app.example.com",
            token=None,
        )


# ------------------------------------------------------------- SMTP classification


def _client(error: Exception) -> type[smtplib.SMTP]:
    class Failing:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            self.timeout = _kwargs.get("timeout")

        def __enter__(self) -> Failing:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def starttls(self, **_kwargs: Any) -> None:
            return None

        def send_message(self, _message: EmailMessage) -> None:
            raise error

    return Failing  # type: ignore[return-value]


@pytest.mark.parametrize(
    ("error", "error_class", "permanent"),
    [
        (
            smtplib.SMTPRecipientsRefused({"a@example.com": (550, b"user a@example.com unknown")}),
            "SMTPRecipientsRefused",
            True,
        ),
        (
            smtplib.SMTPRecipientsRefused({"a@example.com": (450, b"mailbox busy")}),
            "SMTPRecipientsRefused",
            False,
        ),
        (smtplib.SMTPDataError(554, b"rejected for a@example.com"), "SMTPDataError", True),
        (smtplib.SMTPDataError(451, b"try later"), "SMTPDataError", False),
        (smtplib.SMTPServerDisconnected("gone"), "SMTPServerDisconnected", False),
        (ConnectionRefusedError("refused"), "ConnectionRefusedError", False),
        (TimeoutError("timed out"), "TimeoutError", False),
    ],
)
def test_smtp_failures_are_classified_without_the_reply(
    monkeypatch: pytest.MonkeyPatch, error: Exception, error_class: str, permanent: bool
) -> None:
    monkeypatch.setattr(smtplib, "SMTP", _client(error))
    with pytest.raises(DeliveryError) as raised:
        SmtpSender("127.0.0.1", 25, "none", 1.0).send(EmailMessage())
    assert (raised.value.error_class, raised.value.permanent) == (error_class, permanent)
    assert str(raised.value) == error_class
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


def test_every_smtp_connection_uses_the_configured_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[Any] = []

    class Recording:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            seen.append((host, port, timeout))

        def __enter__(self) -> Recording:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def starttls(self, **_kwargs: Any) -> None:
            seen.append("starttls")

        def send_message(self, _message: EmailMessage) -> None:
            seen.append("sent")

    monkeypatch.setattr(smtplib, "SMTP", Recording)
    SmtpSender("smtp.example.com", 587, "starttls", 4.0).send(EmailMessage())
    assert seen == [("smtp.example.com", 587, 4.0), "starttls", "sent"]


# ------------------------------------------------------------- outbox rules


def test_backoff_doubles_from_thirty_seconds_and_is_capped() -> None:
    assert [backoff(n) for n in range(1, 9)] == [30, 60, 120, 240, 480, 960, 1920, 3600]
    assert backoff(50) == BACKOFF_MAX_SECONDS


def _row(**overrides: Any) -> SimpleNamespace:
    account = uuid.uuid4()
    values: dict[str, Any] = {
        "attempts": 1,
        "template": "verify_email",
        "token_id": uuid.uuid4(),
        "purpose": "email_verification",
        "account_id": account,
        "token_account_id": account,
        "token_live": True,
        "account_status": "active",
        "email_verified": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({}, None),
        ({"template": "reset_password", "purpose": "password_reset"}, None),
        ({"template": "account_exists", "token_id": None, "purpose": None}, None),
        ({"template": "password_changed", "token_id": None, "purpose": None}, None),
        ({"purpose": "password_reset"}, "template_mismatch"),
        ({"template": "reset_password"}, "template_mismatch"),
        ({"template": "account_exists"}, "template_mismatch"),
        ({"token_account_id": uuid.uuid4()}, "template_mismatch"),
        ({"template": "unknown"}, "template_mismatch"),
        ({"token_live": False}, "token_not_live"),
        ({"account_status": "disabled"}, "account_inactive"),
        ({"email_verified": True}, "already_verified"),
        ({"attempts": MAX_ATTEMPTS + 1}, "attempts_exhausted"),
    ],
)
def test_refusal_rules(overrides: dict[str, Any], reason: str | None) -> None:
    assert refusal(_row(**overrides)) == reason


# ------------------------------------------------------------- security events


def test_event_payloads_use_only_approved_fields_and_pseudonymous_ips(
    caplog: pytest.LogCaptureFixture,
) -> None:
    key = b"k" * 32
    account = uuid.uuid4()
    with caplog.at_level(logging.INFO, logger="pebble.auth.events"):
        events.emit(
            "auth.sign_in.failed",
            account_id=account,
            ip="203.0.113.9",
            ip_key=key,
            reason="invalid_credentials",
        )
    (record,) = caplog.records
    payload = record.auth_event  # type: ignore[attr-defined]
    assert json.loads(record.getMessage()) == payload
    assert set(payload) <= EVENT_FIELDS
    assert payload["account_id"] == str(account)
    assert len(payload["ip_id"]) == 16 and "203.0.113.9" not in record.getMessage()
    other = events.event_payload("auth.sign_in.failed", ip="203.0.113.9", ip_key=b"j" * 32)
    assert other["ip_id"] != payload["ip_id"]  # keyed, not a plain hash


@pytest.mark.parametrize(
    "bad",
    [
        {"event": "auth.anything"},
        {"event": "auth.sign_in.failed", "reason": "someone@example.com"},
        {"event": "auth.email.sent", "template": "free text"},
    ],
)
def test_event_vocabularies_are_closed(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        events.event_payload(**bad)


def test_an_ip_identifier_needs_the_key() -> None:
    with pytest.raises(ValueError):
        events.event_payload("auth.sign_in.failed", ip="203.0.113.9")


@pytest.mark.parametrize(
    "event",
    [
        "auth.request.accepted",
        "auth.request.failed",
        "auth.registration.accepted",
        "auth.verification.requested",
        "auth.reset.requested",
    ],
)
def test_request_events_never_carry_an_ip_identifier(event: Any) -> None:
    """D4: correlated by request ID only."""
    with pytest.raises(ValueError, match="IP"):
        events.event_payload(event, ip="203.0.113.9", ip_key=b"k" * 32)
    request_id = uuid.uuid4()
    payload = events.event_payload(event, request_id=request_id)
    assert payload == {"event": event, "request_id": str(request_id)}


def test_the_api_no_longer_defers_work_to_background_tasks() -> None:
    import app.api.auth as api

    source = Path(api.__file__).read_text(encoding="utf-8")
    assert "BackgroundTasks" not in source and "add_task" not in source


def test_stored_request_retries_back_off_and_are_capped() -> None:
    assert [intake.backoff(a) for a in (1, 2, 3)] == [10.0, 20.0, 40.0]
    assert intake.backoff(intake.MAX_ATTEMPTS + 5) == intake.MAX_RETRY_SECONDS
    assert timedelta(hours=24) == intake.REQUEST_TTL
    assert not hasattr(intake, "DEAD_RETENTION")  # given-up requests are deleted (D1)


def test_failure_classes_never_carry_the_message() -> None:
    class FakeOrig:
        sqlstate = "40P01"

    class Wrapped(Exception):
        orig = FakeOrig()

    assert error_class(RuntimeError("victim@example.com")) == "RuntimeError"
    assert error_class(Wrapped("SELECT ... victim@example.com")) == "Wrapped.40P01"


class FakeIntake:
    batch_size = 10

    def __init__(self, order: list[str], fail: bool = False) -> None:
        self.order, self.fail = order, fail

    def run_once(self, should_stop: Any) -> Any:
        self.order.append("intake")
        if self.fail:
            raise RuntimeError("secret detail victim@example.com")
        return SimpleNamespace(claimed=0)


class OrderedDispatcher(FakeDispatcher):
    def __init__(self, order: list[str]) -> None:
        super().__init__()
        self.order = order

    def run_once(self, should_stop: Any) -> Any:
        self.order.append("dispatch")
        return super().run_once(should_stop)


@pytest.mark.parametrize("fail", [False, True])
def test_stored_requests_are_processed_before_dispatch_even_after_a_failure(
    caplog: pytest.LogCaptureFixture, fail: bool
) -> None:
    order: list[str] = []
    dispatcher = OrderedDispatcher(order)
    worker = BackgroundWorker(
        cast(Any, FakeEngine()),
        intake=cast(Any, FakeIntake(order, fail=fail)),
        dispatcher=cast(Any, dispatcher),
        poll_interval=0.01,
        maintenance_interval=None,
    )
    with caplog.at_level(logging.WARNING, logger="pebble.auth.worker"):
        worker.start()
        deadline = time.monotonic() + 5
        while dispatcher.passes < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        worker.stop(timeout=5)
    assert order[:4] == ["intake", "dispatch", "intake", "dispatch"]
    if fail:
        assert "stored request pass failed: RuntimeError" in caplog.text
        assert "victim@example.com" not in caplog.text
