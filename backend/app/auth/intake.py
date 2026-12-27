"""Durable request intake (T3 B3; §6.6; durable-intake decisions D1 to D4 of 2026-12-09).

Registration, verification resend and password reset requests are answered ``202`` without
the request path ever looking up an account: whether the address has an account must not
change the work done before the response (timing). Instead the request path stores one row
in ``app_auth.auth_requests`` (the same statement for every address) and commits it before
answering. The background worker (``app.auth.intake_worker``) does the account-dependent
work later, in one transaction that also deletes the row. A ``202`` therefore always means
"durably accepted": a request is never acknowledged and then lost.

Request path, per kind:

* Every kind: one transaction counts the attempt against every limit of the action and,
  when it is allowed and the address is valid, inserts the request; then commits. A blocked
  attempt commits its counters and gets ``429`` (nothing stored). If the transaction fails
  the client gets a 5xx problem, the same for every address.
* An invalid address stores nothing. Verification resend and password reset request answer
  it with the same ``202``, registration with ``422 invalid-email`` (validity is not secret:
  anyone can check it).
* A request holds an address and never a password or a hash: registration takes no password
  (``app.auth.registration``), and the table has no column for one.

Lifetime of a request (D1): it expires ``REQUEST_TTL`` (24 hours) after it was accepted.
The worker retries a failed attempt after ``backoff`` (10 s doubling, at most 1 hour) and
gives up after ``MAX_ATTEMPTS``. A request that is given up (worker) or expires
(maintenance) is deleted at once, with its address: the table only ever holds pending
requests, and the runtime cannot change a stored address (it has no UPDATE on it). Every
such deletion emits ``auth.request.failed`` (``attempts_exhausted`` or ``request_expired``)
with the request ID, and the worker logs the kind, attempt count and error class: no
accepted request disappears silently.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Final, Literal

from sqlalchemy import Connection, Engine, text

from app.auth import events, rate_limit
from app.auth.common import limit_subject_email
from app.auth.emails import InvalidEmailError, canonical_email
from app.auth.events import EventName, Reason
from app.auth.runtime import AuthRuntime
from app.auth.sign_in import too_many_attempts

RequestKind = Literal["registration", "verification_resend", "password_reset"]

KIND_ACTION: Final[Mapping[RequestKind, rate_limit.Action]] = {
    "registration": "registration",
    "verification_resend": "verification_resend",
    "password_reset": "password_reset_request",
}

REQUEST_TTL: Final = timedelta(hours=24)
MAX_ATTEMPTS: Final = 10
# A claim's lease: how long other workers leave a claimed request alone. It normally covers
# the whole batch; if processing is slower (every statement is bounded by the runtime
# role's 3 s lock and 15 s statement timeouts), another worker may claim a request whose
# lease ran out, and the attempt guard makes the slower worker skip it (never both).
LEASE_SECONDS: Final = 60.0
BATCH_SIZE: Final = 10
FIRST_RETRY_SECONDS: Final = 10.0
MAX_RETRY_SECONDS: Final = 3600.0


@dataclass(frozen=True, slots=True)
class RequestOutcome:
    """What processing a stored request did: its event, reason and account (never sent to
    the client, which already has its ``202``)."""

    event: EventName
    reason: Reason
    account_id: uuid.UUID | None


def backoff(attempts: int) -> float:
    """Seconds before retrying after the ``attempts``-th failed attempt."""
    exponent = max(attempts - 1, 0)
    if exponent >= 16:  # far beyond the cap; avoids a huge power
        return MAX_RETRY_SECONDS
    return float(min(FIRST_RETRY_SECONDS * (1 << exponent), MAX_RETRY_SECONDS))


_INSERT: Final = text(
    """
    INSERT INTO app_auth.auth_requests (id, kind, email, expires_at)
    VALUES (:id, :kind, CAST(:email AS public.citext),
            pg_catalog.now() + pg_catalog.make_interval(secs => :ttl))
    """
)


def insert_request(connection: Connection, kind: RequestKind, canonical: str) -> uuid.UUID:
    """Store an accepted request in the caller's transaction. Never reads an account."""
    request_id = uuid.uuid4()
    connection.execute(
        _INSERT,
        {
            "id": request_id,
            "kind": kind,
            "email": canonical,
            "ttl": REQUEST_TTL.total_seconds(),
        },
    )
    return request_id


def canonical_or_none(email: str) -> str | None:
    try:
        return canonical_email(email)
    except InvalidEmailError:
        return None


def accept_email_request(
    engine: Engine,
    runtime: AuthRuntime,
    kind: RequestKind,
    *,
    email: str,
    ip: str,
) -> uuid.UUID | None:
    """Count the attempt and store the request in ONE transaction.

    Returns the request ID, or None for an invalid address (nothing stored).
    Raises ``429`` when blocked (the counters are committed, nothing is stored).
    """
    action = KIND_ACTION[kind]
    canonical = canonical_or_none(email)
    subjects = rate_limit.subjects(email=limit_subject_email(email, canonical), ip=ip)
    request_id: uuid.UUID | None = None
    with engine.begin() as connection:
        decision = rate_limit.consume(connection, runtime.rate_limit_key, action, subjects)
        if decision.allowed and canonical is not None:
            request_id = insert_request(connection, kind, canonical)
    if not decision.allowed:
        events.emit("auth.rate_limited", ip=ip, ip_key=runtime.rate_limit_key, reason=action)
        raise too_many_attempts(decision.retry_after_seconds or 1)
    if request_id is not None:
        events.emit("auth.request.accepted", reason=action, request_id=request_id)
    return request_id
