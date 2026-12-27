"""Background worker: stored requests, email dispatch and the maintenance pass (T3 B3).

One daemon thread per application process, with its **own engine** (runtime role through
the pooler, the same connect-time login check, ``pool_size=1``, no overflow). It never uses
the request pool, and it holds no connection while sending SMTP (``app.auth.outbox``).

Loop: one pass over stored requests (``app.auth.intake_worker``; always: accepted
registration, resend and reset requests are processed only here); one dispatcher pass (if
email is configured; without SMTP the outbox intents stay ``pending``, untouched, until a
dispatcher runs); a maintenance pass when one is due (if enabled); then wait for the poll
interval, or not at all when the last request or dispatcher pass was full. Requests go
first, so the email a request queued is sent in the same iteration.

The worker runs whenever ``PEBBLE_AUTH_WORKER_ENABLED`` is true (the default). Only a
``test`` environment may turn it off (``app.config``), so that tests can drive each pass
themselves. A failed pass is logged by exception class and SQLSTATE only and the loop continues.
``stop`` sets the stop flag, which the request pass and the dispatcher check between items,
and waits up to its timeout for the thread (an SMTP step in progress is bounded by its own
timeout, every statement by the runtime role's timeouts). The worker's engine is disposed
only once the thread no longer uses it: by ``stop`` when the thread has ended, otherwise by
the thread itself as it ends. A worker that outlives the timeout is logged as an error and
``stop`` returns False; the timeout is never extended silently, and the engine is never
disposed under a running pass. (The thread is a daemon: if the process exits first, its
open transaction is rolled back by the server and its claims become due again when their
leases end.)

No scheduler, broker or new dependency: a thread and ``threading.Event``.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

from sqlalchemy import Engine

from app.auth.intake_worker import IntakeProcessor
from app.auth.mail import SmtpSender
from app.auth.maintenance import run_maintenance
from app.auth.outbox import Dispatcher
from app.config import Settings
from app.db.engine import create_runtime_engine
from app.errors import database_error_summary

logger = logging.getLogger("pebble.auth.worker")

BACKGROUND_POOL_SIZE = 1


@dataclass
class BackgroundWorker:
    engine: Engine
    intake: IntakeProcessor | None
    dispatcher: Dispatcher | None
    poll_interval: float
    maintenance_interval: float | None
    _stop: threading.Event = field(default_factory=threading.Event, repr=False)
    _thread: threading.Thread | None = field(default=None, repr=False)
    _next_maintenance: float = 0.0
    # Who disposes the engine: decided under this lock by whichever of ``stop`` and the
    # thread's exit comes last, so it happens exactly once and never while in use.
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _exited: bool = False
    _dispose_on_exit: bool = False
    _disposed: bool = False

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("the worker is already started")
        self._thread = threading.Thread(target=self._run, name="pebble-auth-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 30.0) -> bool:
        """Stop the loop; True if the thread ended within ``timeout``. If it did not, the
        engine is left to the thread, which disposes it when it ends."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        with self._lock:
            ended = self._thread is None or self._exited
            if not ended:
                self._dispose_on_exit = True
        if ended:
            self._dispose_once()
            return True
        logger.error(
            "background worker did not stop within %.1f s; its engine stays open until the"
            " running pass ends",
            timeout,
        )
        return False

    def _dispose_once(self) -> None:
        with self._lock:
            if self._disposed:
                return
            self._disposed = True
        self.engine.dispose()

    def _run(self) -> None:
        try:
            self._loop()
        finally:
            with self._lock:
                self._exited = True
                dispose = self._dispose_on_exit
            if dispose:
                self._dispose_once()
                logger.warning("background worker ended after its stop timeout; engine disposed")

    def _loop(self) -> None:
        while not self._stop.is_set():
            busy = False
            if self.intake is not None:
                try:
                    requests = self.intake.run_once(self._stop.is_set)
                    busy = requests.claimed >= self.intake.batch_size
                except Exception as error:
                    logger.warning(
                        "stored request pass failed: %s",
                        database_error_summary(error) or type(error).__name__,
                    )
            if self.dispatcher is not None:
                try:
                    report = self.dispatcher.run_once(self._stop.is_set)
                    busy = busy or report.claimed >= self.dispatcher.batch_size
                except Exception as error:
                    logger.warning(
                        "email dispatch pass failed: %s",
                        database_error_summary(error) or type(error).__name__,
                    )
            if self.maintenance_interval is not None and time.monotonic() >= self._next_maintenance:
                self._next_maintenance = time.monotonic() + self.maintenance_interval
                try:
                    run_maintenance(self.engine)
                except Exception as error:
                    logger.warning(
                        "maintenance pass failed: %s",
                        database_error_summary(error) or type(error).__name__,
                    )
            if not busy:
                self._stop.wait(self.poll_interval)


def build_worker(settings: Settings, email_token_key: bytes) -> BackgroundWorker | None:
    """The worker, or None when ``auth_worker_enabled`` is false (a test environment only)."""
    if not settings.auth_worker_enabled:
        return None
    engine = create_runtime_engine(
        settings.database_url.get_secret_value(),
        pool_size=BACKGROUND_POOL_SIZE,
        pool_timeout=settings.db_pool_timeout_seconds,
        connect_timeout=settings.db_connect_timeout_seconds,
    )
    dispatcher: Dispatcher | None = None
    if settings.smtp_host is not None:
        if settings.mail_from is None or settings.web_base_url is None:
            raise ValueError("smtp_host needs mail_from and web_base_url")
        dispatcher = Dispatcher(
            engine=engine,
            email_token_key=email_token_key,
            sender=SmtpSender(
                settings.smtp_host,
                settings.smtp_port,
                settings.smtp_security,
                settings.smtp_timeout_seconds,
            ),
            mail_from=settings.mail_from,
            web_base_url=settings.web_base_url,
        )
    return BackgroundWorker(
        engine=engine,
        intake=IntakeProcessor(engine=engine, email_token_key=email_token_key),
        dispatcher=dispatcher,
        poll_interval=settings.email_poll_interval_seconds,
        maintenance_interval=(
            settings.maintenance_interval_seconds if settings.maintenance_enabled else None
        ),
    )
