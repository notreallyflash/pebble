"""Processing of stored requests (T3 B3; ``app.auth.intake``; decisions D1 to D4).

Runs in the background worker (``app.auth.worker``) on the worker's own one-connection
engine, as ``pebble_backend``. One pass:

1. **Claim** (one short transaction): up to ``BATCH_SIZE`` due requests, chosen and locked
   once in a ``MATERIALIZED`` CTE with ``FOR UPDATE SKIP LOCKED`` (concurrent workers and
   processes never claim the same row and never wait for each other), get
   ``attempts + 1`` and ``next_attempt_at = now() + LEASE_SECONDS``. The attempt is
   counted *before* the work, so even a request whose processing crashes the process uses
   up its attempts and cannot loop forever; ``next_attempt_at`` doubles as the lease: until
   it passes, no other worker claims the row. A claimed row that has already used
   ``MAX_ATTEMPTS`` attempts (its last attempt never recorded a result: a crash) is given
   up in the same transaction.
2. **Process** (one transaction per request): lock the row again (``FOR UPDATE SKIP
   LOCKED``) only if it still carries the claimed ``attempts`` and has not expired; run the
   kind's handler (registration, resend or reset: they lock the account row and write the
   account, token and outbox intent); delete the request; commit. The
   account-dependent writes and the completion of the request therefore commit together
   or not at all. A row that no longer matches (another worker claimed it after the
   lease, maintenance removed it as expired) is skipped: exactly one worker ever does the
   work of one attempt, because the claim skips a row another worker holds locked and the
   lock requires the attempt count that only the latest claim set.
3. **On failure** the processing transaction has rolled back everything it did. A new,
   short transaction records the failure, again only if the row still carries the claimed
   ``attempts`` (so it can never overwrite a newer worker's claim): due again after
   ``backoff(attempts)``, or after the last attempt **given up**: deleted, with its address
   (there is no dead state; the runtime has no UPDATE on that column). Only the
   error class (and SQLSTATE) is stored or logged, never a value. If even that transaction
   fails, the lease still expires and the request is retried.

**Restarts and shutdown.** Requests are rows: they survive any restart and are picked up
by whichever worker runs next (a crashed claim becomes due when its lease ends). No claim
is made once a stop is requested; during a pass, ``stop`` ends it between requests and
returns the unprocessed claims at once (``attempts - 1``, due now), under the same guard.

**Events.** Each processed request emits its kind's outcome event (``auth.registration.
accepted``, ``auth.verification.requested``, ``auth.reset.requested``) with the account and
the request ID; each request given up emits ``auth.request.failed`` (``attempts_exhausted``;
expiry is the maintenance pass's ``request_expired``), and a warning log line with its kind,
attempt count and last error class. None carries an IP (D4), an address, a hash or a token.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from sqlalchemy import Connection, Engine, text

from app.auth import events
from app.auth.intake import (
    BATCH_SIZE,
    LEASE_SECONDS,
    MAX_ATTEMPTS,
    RequestKind,
    RequestOutcome,
    backoff,
)
from app.auth.password_reset import issue_password_reset
from app.auth.registration import complete_registration, issue_verification_resend
from app.errors import database_error_summary

logger = logging.getLogger("pebble.auth.intake")

Handler = Callable[[Connection, bytes, str], RequestOutcome]

HANDLERS: Final[Mapping[RequestKind, Handler]] = {
    "registration": complete_registration,
    "verification_resend": issue_verification_resend,
    "password_reset": issue_password_reset,
}

_ERROR_CLASS: Final = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,127}$")
EXHAUSTED: Final = "AttemptsExhausted"

_CLAIM: Final = text(
    """
    WITH batch AS MATERIALIZED (
        SELECT q.id FROM app_auth.auth_requests AS q
        WHERE q.next_attempt_at <= pg_catalog.now()
          AND q.expires_at > pg_catalog.now()
          AND (CAST(:only AS uuid[]) IS NULL OR q.id = ANY(CAST(:only AS uuid[])))
        ORDER BY q.next_attempt_at, q.id
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    )
    UPDATE app_auth.auth_requests AS r SET
        attempts = r.attempts + 1,
        next_attempt_at = pg_catalog.now() + pg_catalog.make_interval(secs => :lease)
    FROM batch WHERE r.id = batch.id
    RETURNING r.id, r.kind, r.attempts, r.last_error_class
    """
)

_LOCK: Final = text(
    """
    SELECT q.kind, q.email::text AS email
    FROM app_auth.auth_requests AS q
    WHERE q.id = :id AND q.attempts = :attempts AND q.expires_at > pg_catalog.now()
    FOR UPDATE SKIP LOCKED
    """
)

# Completion and giving up are the same statement: the request leaves the table.
_DELETE: Final = text("DELETE FROM app_auth.auth_requests WHERE id = :id AND attempts = :attempts")

_RETRY: Final = text(
    """
    UPDATE app_auth.auth_requests SET
        next_attempt_at = pg_catalog.now() + pg_catalog.make_interval(secs => :delay),
        last_error_class = :error_class
    WHERE id = :id AND attempts = :attempts
    """
)

_RELEASE: Final = text(
    """
    UPDATE app_auth.auth_requests SET
        attempts = attempts - 1, next_attempt_at = pg_catalog.now()
    WHERE id = :id AND attempts = :attempts AND attempts > 0
    """
)


class RequestChangedError(RuntimeError):
    """The request row changed under its lock (cannot happen; rolls the work back)."""


@dataclass(frozen=True, slots=True)
class ClaimedRequest:
    id: uuid.UUID
    kind: RequestKind
    attempts: int


@dataclass
class IntakeReport:
    claimed: int = 0
    completed: int = 0
    retried: int = 0
    given_up: int = 0
    skipped: int = 0
    released: int = 0


def error_class(error: BaseException) -> str:
    """The exception class, with the SQLSTATE of a database error: never a message."""
    name = type(error).__name__
    sqlstate = getattr(getattr(error, "orig", None), "sqlstate", None)
    if isinstance(sqlstate, str) and re.fullmatch(r"[0-9A-Z]{5}", sqlstate):
        name = f"{name}.{sqlstate}"
    return name if _ERROR_CLASS.fullmatch(name) else "UnknownError"


def _given_up(request_id: uuid.UUID, kind: str, attempts: int, cause: str) -> None:
    logger.warning(
        "stored %s request given up after %d attempts (last error: %s)", kind, attempts, cause
    )
    events.emit("auth.request.failed", reason="attempts_exhausted", request_id=request_id)


@dataclass
class IntakeProcessor:
    engine: Engine
    email_token_key: bytes = field(repr=False)
    batch_size: int = BATCH_SIZE
    lease_seconds: float = LEASE_SECONDS
    handlers: Mapping[RequestKind, Handler] = field(default_factory=lambda: dict(HANDLERS))

    def claim(
        self, report: IntakeReport, *, only: Collection[uuid.UUID] | None = None
    ) -> list[ClaimedRequest]:
        """Claim due requests (``only``: restrict the claim to these IDs)."""
        exhausted: list[tuple[ClaimedRequest, str]] = []
        claimed: list[ClaimedRequest] = []
        with self.engine.begin() as connection:
            rows = connection.execute(
                _CLAIM,
                {
                    "batch": self.batch_size,
                    "lease": self.lease_seconds,
                    "only": None if only is None else list(only),
                },
            ).all()
            for row in rows:
                item = ClaimedRequest(row.id, row.kind, row.attempts)
                if item.attempts > MAX_ATTEMPTS:
                    # Its last attempt never recorded a result (a crash): give up now.
                    connection.execute(_DELETE, {"id": item.id, "attempts": item.attempts})
                    exhausted.append((item, row.last_error_class or EXHAUSTED))
                else:
                    claimed.append(item)
        report.claimed += len(claimed)
        report.given_up += len(exhausted)
        for item, cause in exhausted:
            _given_up(item.id, item.kind, item.attempts - 1, cause)
        return claimed

    def process(self, item: ClaimedRequest, report: IntakeReport) -> None:
        outcome: RequestOutcome | None = None
        try:
            with self.engine.begin() as connection:
                row = connection.execute(
                    _LOCK, {"id": item.id, "attempts": item.attempts}
                ).one_or_none()
                if row is not None:
                    outcome = self.handlers[row.kind](connection, self.email_token_key, row.email)
                    completed = connection.execute(
                        _DELETE, {"id": item.id, "attempts": item.attempts}
                    ).rowcount
                    if completed != 1:
                        raise RequestChangedError("stored request changed under its lock")
        except Exception as error:
            self._failed(item, error, report)
            return
        if outcome is None:
            report.skipped += 1
            return
        report.completed += 1
        events.emit(
            outcome.event,
            account_id=outcome.account_id,
            reason=outcome.reason,
            request_id=item.id,
        )

    def _failed(self, item: ClaimedRequest, error: BaseException, report: IntakeReport) -> None:
        cause = error_class(error)
        logger.warning(
            "processing a stored %s request failed (attempt %d): %s",
            item.kind,
            item.attempts,
            database_error_summary(error) or cause,
        )
        give_up = item.attempts >= MAX_ATTEMPTS
        values: dict[str, Any] = {"id": item.id, "attempts": item.attempts}
        try:
            with self.engine.begin() as connection:
                if give_up:
                    changed = connection.execute(_DELETE, values).rowcount
                else:
                    values |= {"delay": backoff(item.attempts), "error_class": cause}
                    changed = connection.execute(_RETRY, values).rowcount
        except Exception as record_error:
            # The lease still expires: the request is retried, never lost.
            logger.warning(
                "recording a failed request attempt failed: %s",
                database_error_summary(record_error) or error_class(record_error),
            )
            return
        if changed != 1:
            report.skipped += 1  # claimed again or expired meanwhile: not ours to record
        elif give_up:
            report.given_up += 1
            _given_up(item.id, item.kind, item.attempts, cause)
        else:
            report.retried += 1

    def release(self, items: Collection[ClaimedRequest], report: IntakeReport) -> None:
        for item in items:
            with self.engine.begin() as connection:
                released = connection.execute(
                    _RELEASE, {"id": item.id, "attempts": item.attempts}
                ).rowcount
            report.released += released

    def run_once(
        self,
        should_stop: Callable[[], bool] = lambda: False,
        *,
        only: Collection[uuid.UUID] | None = None,
    ) -> IntakeReport:
        report = IntakeReport()
        if should_stop():
            return report  # never claim what would only be handed back
        items = self.claim(report, only=only)
        for index, item in enumerate(items):
            if should_stop():
                self.release(items[index:], report)
                break
            self.process(item, report)
        return report
