"""Email outbox dispatcher (§6.6, O5; T3 B3). At-least-once delivery.

Request transactions only insert intents (``app.auth.email_tokens.enqueue``); nothing is sent
inside a request. The dispatcher runs in the background worker (``app.auth.worker``) on its
own engine with a one-connection pool, as ``pebble_backend``, and never on the request pool.

One pass:

1. **Claim** (one short transaction; the batch is chosen and locked once, in a
   ``MATERIALIZED`` CTE, so it never exceeds ``BATCH_SIZE``): up to ``BATCH_SIZE`` due rows,
   pending with ``next_attempt_at <= now()`` or ``sending`` with an expired lease (a crashed
   or stopped dispatcher), are locked with ``FOR UPDATE SKIP LOCKED`` (concurrent dispatchers never
   claim the same row), set to ``sending`` with ``attempts + 1`` and a lease of
   ``LEASE_SECONDS``, and joined with their account and token. In the same transaction a row
   that must never be sent is moved to ``dead`` with a fixed reason: a template paired with
   the wrong token purpose or another account's token (``template_mismatch``), a token that
   is consumed, superseded or expired (``token_not_live``), a disabled account
   (``account_inactive``), a verification email for an already verified address
   (``already_verified``), or more than ``MAX_ATTEMPTS`` claims (``attempts_exhausted``).
2. **Send** each claimed row on no database connection: the token is derived from its seed
   in memory (N2) and the message rendered (``app.auth.mail``).
3. **Record** (one short transaction per row), only if the row is still the one claimed
   (``status = 'sending'`` and the same ``attempts``): ``sent``; or for a transient failure
   ``pending`` again after ``backoff(attempts)`` (30 s doubling, at most 1 hour); or ``dead``
   for a permanent failure (SMTP 5xx) or after the last attempt. Only the exception class
   name is stored (``last_error_class``), never the server's reply.

**Duplicates.** A crash, or a lease that expires, after the SMTP server accepted a message but
before step 3 committed leaves the row ``sending``; it is claimed again when the lease ends and
sent a second time (same ``Message-ID``). This is the accepted at-least-once model. A token
consumed in the meantime makes the duplicate's link invalid, and a row whose token is no
longer live is never sent again.

On shutdown the pass stops between messages and returns its unsent claimed rows to
``pending`` at once (an interrupted send keeps its lease and is retried after it).
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Final

from sqlalchemy import Engine, text

from app.auth import events
from app.auth.crypto import derive_email_token
from app.auth.email_tokens import TEMPLATE_PURPOSE
from app.auth.events import Reason, Template
from app.auth.mail import DeliveryError, EmailSender, render

logger = logging.getLogger("pebble.auth.outbox")

BATCH_SIZE: Final = 5
# Longer than a batch of sends can take (each SMTP step is bounded by its timeout).
LEASE_SECONDS: Final = 300.0
MAX_ATTEMPTS: Final = 8
BACKOFF_BASE_SECONDS: Final = 30.0
BACKOFF_MAX_SECONDS: Final = 3600.0
_ERROR_CLASS: Final = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,127}$")


def backoff(attempts: int) -> float:
    """Seconds before the next attempt after ``attempts`` failed ones (bounded exponential)."""
    delay: float = BACKOFF_BASE_SECONDS * 2.0 ** max(attempts - 1, 0)
    return min(delay, BACKOFF_MAX_SECONDS)


_CLAIM: Final = text(
    """
    WITH batch AS MATERIALIZED (
        SELECT q.id FROM app_auth.email_outbox AS q
        WHERE (q.status = 'pending' AND q.next_attempt_at <= pg_catalog.now())
           OR (q.status = 'sending' AND q.lease_until <= pg_catalog.now())
        ORDER BY q.next_attempt_at, q.id
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    ),
    claimed AS (
        UPDATE app_auth.email_outbox AS o SET status = 'sending', attempts = o.attempts + 1,
            lease_until = pg_catalog.now() + pg_catalog.make_interval(secs => :lease)
        FROM batch WHERE o.id = batch.id
        RETURNING o.id, o.account_id, o.template, o.token_id, o.attempts
    )
    SELECT c.id, c.account_id, c.template, c.token_id, c.attempts,
           a.email::text AS email, a.status AS account_status,
           a.email_verified_at IS NOT NULL AS email_verified,
           t.purpose, t.seed, t.account_id AS token_account_id,
           (t.consumed_at IS NULL AND t.superseded_at IS NULL
            AND t.expires_at > pg_catalog.now()) AS token_live
    FROM claimed AS c
    JOIN app_auth.accounts AS a ON a.id = c.account_id
    LEFT JOIN app_auth.account_tokens AS t ON t.id = c.token_id
    ORDER BY c.id
    """
)

_DEAD: Final = text(
    "UPDATE app_auth.email_outbox SET status = 'dead', lease_until = NULL,"
    " last_error_class = :error_class"
    " WHERE id = :id AND status = 'sending' AND attempts = :attempts"
)
_SENT: Final = text(
    "UPDATE app_auth.email_outbox SET status = 'sent', sent_at = pg_catalog.now(),"
    " lease_until = NULL, last_error_class = NULL"
    " WHERE id = :id AND status = 'sending' AND attempts = :attempts"
)
_RETRY: Final = text(
    "UPDATE app_auth.email_outbox SET status = 'pending', lease_until = NULL,"
    " next_attempt_at = pg_catalog.now() + pg_catalog.make_interval(secs => :delay),"
    " last_error_class = :error_class"
    " WHERE id = :id AND status = 'sending' AND attempts = :attempts"
)
_RELEASE: Final = text(
    "UPDATE app_auth.email_outbox SET status = 'pending', lease_until = NULL,"
    " next_attempt_at = pg_catalog.now()"
    " WHERE id = :id AND status = 'sending' AND attempts = :attempts"
)


@dataclass(frozen=True, slots=True)
class Claimed:
    id: uuid.UUID
    account_id: uuid.UUID
    template: Template
    attempts: int
    to_address: str = field(repr=False)
    token: str | None = field(repr=False)


@dataclass
class DispatchReport:
    claimed: int = 0
    sent: int = 0
    retried: int = 0
    dead: int = 0
    released: int = 0


def refusal(row: Any) -> Reason | None:
    """Why a claimed row must not be sent, or None (checked in the claim transaction)."""
    if row.attempts > MAX_ATTEMPTS:
        return "attempts_exhausted"
    if row.template not in TEMPLATE_PURPOSE:
        return "template_mismatch"
    expected = TEMPLATE_PURPOSE[row.template]
    if expected is None:
        if row.token_id is not None:
            return "template_mismatch"
    else:
        if row.purpose != expected or row.token_account_id != row.account_id:
            return "template_mismatch"
        if not row.token_live:
            return "token_not_live"
    if row.account_status != "active":
        return "account_inactive"
    if row.template == "verify_email" and row.email_verified:
        return "already_verified"
    return None


def _error_class(name: str) -> str:
    return name if _ERROR_CLASS.fullmatch(name) else "UnknownError"


@dataclass
class Dispatcher:
    engine: Engine
    email_token_key: bytes = field(repr=False)
    sender: EmailSender
    mail_from: str
    web_base_url: str
    batch_size: int = BATCH_SIZE
    lease_seconds: float = LEASE_SECONDS

    def claim(self, report: DispatchReport) -> list[Claimed]:
        claimed: list[Claimed] = []
        refused: list[tuple[Any, Reason]] = []
        with self.engine.begin() as connection:
            rows = connection.execute(
                _CLAIM, {"lease": self.lease_seconds, "batch": self.batch_size}
            ).all()
            for row in rows:
                reason = refusal(row)
                if reason is not None:
                    connection.execute(
                        _DEAD, {"id": row.id, "attempts": row.attempts, "error_class": reason}
                    )
                    refused.append((row, reason))
                    continue
                token = (
                    derive_email_token(self.email_token_key, row.purpose, bytes(row.seed))
                    if row.purpose is not None
                    else None
                )
                claimed.append(
                    Claimed(row.id, row.account_id, row.template, row.attempts, row.email, token)
                )
        report.claimed += len(rows)
        report.dead += len(refused)
        for row, reason in refused:
            events.emit(
                "auth.email.failed",
                account_id=row.account_id,
                reason=reason,
                template=row.template if row.template in TEMPLATE_PURPOSE else None,
                outbox_id=row.id,
            )
        return claimed

    def _record(self, statement: Any, item: Claimed, **values: Any) -> bool:
        with self.engine.begin() as connection:
            result = connection.execute(
                statement, {"id": item.id, "attempts": item.attempts, **values}
            )
            return bool(result.rowcount == 1)

    def deliver(self, item: Claimed, report: DispatchReport) -> None:
        message = render(
            outbox_id=item.id,
            template=item.template,
            to_address=item.to_address,
            mail_from=self.mail_from,
            web_base_url=self.web_base_url,
            token=item.token,
        )
        try:
            self.sender.send(message)
        except DeliveryError as error:
            failure: DeliveryError | None = error
        except Exception as error:  # an adapter bug must not stop the dispatcher
            failure = DeliveryError(type(error).__name__, permanent=False)
        else:
            failure = None
        if failure is None:
            if self._record(_SENT, item):
                report.sent += 1
                events.emit(
                    "auth.email.sent",
                    account_id=item.account_id,
                    template=item.template,
                    outbox_id=item.id,
                )
            return
        error_class = _error_class(failure.error_class)
        if failure.permanent or item.attempts >= MAX_ATTEMPTS:
            reason: Reason = "permanent_failure" if failure.permanent else "attempts_exhausted"
            if self._record(_DEAD, item, error_class=error_class):
                report.dead += 1
        else:
            reason = "transient_failure"
            if self._record(_RETRY, item, error_class=error_class, delay=backoff(item.attempts)):
                report.retried += 1
        events.emit(
            "auth.email.failed",
            account_id=item.account_id,
            reason=reason,
            template=item.template,
            outbox_id=item.id,
        )

    def run_once(self, should_stop: Callable[[], bool] = lambda: False) -> DispatchReport:
        report = DispatchReport()
        items = self.claim(report)
        for index, item in enumerate(items):
            if should_stop():
                for rest in items[index:]:
                    if self._record(_RELEASE, rest):
                        report.released += 1
                break
            self.deliver(item, report)
        return report
