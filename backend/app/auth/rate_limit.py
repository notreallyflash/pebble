"""Database-backed fixed-window rate limits (O7, approved 2026-12-09).

Each limit is a counter row keyed by action, subject kind, subject HMAC, window length and
window start in ``app_auth.rate_limits``. An attempt is consumed with one atomic upsert per
limit (``INSERT ... ON CONFLICT DO UPDATE ... RETURNING``): concurrent attempts can never
lose an increment, and no application-level lock is needed.

* Windows are aligned to the Unix epoch using database time (``now()``), so every process
  agrees on them. ``Retry-After`` is the number of whole seconds until the latest blocking
  window ends (at least 1).
* Every limit of an action is incremented on every attempt, including blocked attempts, in
  one fixed order (so concurrent transactions never deadlock on these rows).
* Subjects are HMACs (``app.auth.crypto.subject_digest``) of the submitted email, the client
  IP or the account ID. The submitted email is used whether or not an account exists, so
  known and unknown addresses are limited identically.
* The caller runs ``consume`` in its own short transaction and commits it before any
  password verification (N3), so a failed sign-in can never roll back its own counter.
* No permanent lockout and no server-side sleep: a blocked attempt gets ``429`` with
  ``Retry-After`` and the counters expire with their window.
* ``password_change`` (account-based) uses the sign-in email-and-IP thresholds: 5 per 15
  minutes and 20 per day per account (the decision left the values open).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

from sqlalchemy import Connection, text

from app.auth.crypto import SubjectKind, subject_digest

Action = Literal[
    "sign_in",
    "registration",
    "verification_resend",
    "password_reset_request",
    "password_reset_completion",
    "email_verification",
    "password_change",
]

MINUTE: Final = 60
HOUR: Final = 60 * MINUTE
DAY: Final = 24 * HOUR


@dataclass(frozen=True, slots=True)
class Limit:
    subject_kind: SubjectKind
    max_attempts: int
    window_seconds: int


ACTION_LIMITS: Final[Mapping[Action, tuple[Limit, ...]]] = {
    "sign_in": (
        Limit("email_ip", 5, 15 * MINUTE),
        Limit("email_ip", 20, DAY),
        Limit("email", 50, DAY),
        Limit("ip", 100, HOUR),
    ),
    "registration": (Limit("ip", 10, HOUR), Limit("email", 3, HOUR)),
    "verification_resend": (Limit("email", 3, HOUR), Limit("ip", 20, HOUR)),
    "password_reset_request": (Limit("email", 3, HOUR), Limit("ip", 20, HOUR)),
    "password_reset_completion": (Limit("ip", 30, HOUR),),
    "email_verification": (Limit("ip", 30, HOUR),),
    "password_change": (Limit("account", 5, 15 * MINUTE), Limit("account", 20, DAY)),
}


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    allowed: bool
    retry_after_seconds: int | None = None


def subjects(
    *, email: str | None = None, ip: str | None = None, account_id: str | None = None
) -> dict[SubjectKind, str]:
    """Canonical subject values. ``email`` must be ``app.auth.emails.rate_limit_email``."""
    values: dict[SubjectKind, str] = {}
    if email is not None:
        values["email"] = email
    if ip is not None:
        values["ip"] = ip
    if email is not None and ip is not None:
        # A newline cannot occur in a canonical email or an IP address.
        values["email_ip"] = f"{email}\n{ip}"
    if account_id is not None:
        values["account"] = account_id
    return values


_CONSUME: Final = text(
    """
    INSERT INTO app_auth.rate_limits AS r
        (action, subject_kind, subject_hmac, window_seconds, window_start, count, expires_at)
    SELECT :action, :subject_kind, :subject_hmac, :window_seconds, w.start, 1,
           w.start + pg_catalog.make_interval(secs => :window_seconds)
    FROM (
        SELECT pg_catalog.to_timestamp(
            (pg_catalog.floor(EXTRACT(EPOCH FROM pg_catalog.now()) / :window_seconds)
             * :window_seconds)::double precision
        ) AS start
    ) AS w
    ON CONFLICT ON CONSTRAINT rate_limits_pkey DO UPDATE SET
        count = CASE WHEN r.count < 2147483647 THEN r.count + 1 ELSE r.count END
    RETURNING r.count,
        GREATEST(1, CEIL(EXTRACT(EPOCH FROM (r.expires_at - pg_catalog.now()))))::integer
    """
)

_RESET: Final = text(
    "DELETE FROM app_auth.rate_limits"
    " WHERE action = :action AND subject_kind = :subject_kind AND subject_hmac = :subject_hmac"
)

_PURGE: Final = text("DELETE FROM app_auth.rate_limits WHERE expires_at <= pg_catalog.now()")


def consume(
    connection: Connection,
    key: bytes,
    action: Action,
    subject_values: Mapping[SubjectKind, str],
) -> RateLimitDecision:
    """Count one attempt against every limit of ``action``. The caller commits."""
    limits = ACTION_LIMITS[action]
    missing = {limit.subject_kind for limit in limits} - set(subject_values)
    if missing:
        raise ValueError(f"rate limit {action!r} needs subjects {sorted(missing)}")
    retry_after: int | None = None
    for limit in limits:
        count, seconds_left = connection.execute(
            _CONSUME,
            {
                "action": action,
                "subject_kind": limit.subject_kind,
                "subject_hmac": subject_digest(
                    key, limit.subject_kind, subject_values[limit.subject_kind]
                ),
                "window_seconds": limit.window_seconds,
            },
        ).one()
        if count > limit.max_attempts:
            retry_after = max(retry_after or 0, int(seconds_left))
    if retry_after is not None:
        return RateLimitDecision(allowed=False, retry_after_seconds=retry_after)
    return RateLimitDecision(allowed=True)


def reset(
    connection: Connection, key: bytes, action: Action, kind: SubjectKind, value: str
) -> None:
    """Delete every window of one subject for one action (a successful sign-in resets the
    email-and-IP counters). The caller commits."""
    connection.execute(
        _RESET,
        {"action": action, "subject_kind": kind, "subject_hmac": subject_digest(key, kind, value)},
    )


def purge_expired(connection: Connection) -> int:
    """Delete ended windows (maintenance pass). Returns the number of rows removed."""
    return connection.execute(_PURGE).rowcount
