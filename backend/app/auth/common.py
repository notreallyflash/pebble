"""Helpers shared by the B3 flows: problems, committed rate limits, new-password checks.

Problems never echo submitted values. None of them depends on whether an account exists.
"""

from __future__ import annotations

import unicodedata

from sqlalchemy import Engine

from app.auth import events, rate_limit
from app.auth.breach import BreachResult
from app.auth.crypto import SubjectKind
from app.auth.emails import rate_limit_email
from app.auth.passwords import HashingCapacityError, PasswordPolicyError, check_password_policy
from app.auth.runtime import AuthRuntime
from app.auth.sign_in import authentication_busy, too_many_attempts
from app.errors import Problem


def invalid_email() -> Problem:
    return Problem(422, "invalid-email", "Invalid email address")


def password_rejected(reason: str) -> Problem:
    details = {
        "too_short": "Use at least 15 characters.",
        "too_long": "Use at most 128 characters.",
        "invalid_characters": "The password contains characters that cannot be stored.",
        "matches_email": "The password must not be your email address.",
        "compromised": "This password has appeared in a data breach. Choose another one.",
    }
    return Problem(
        422,
        "password-rejected",
        "Password not accepted",
        details[reason],
        extensions={"reason": reason},
    )


def invalid_token() -> Problem:
    """The one answer for an unknown, malformed, expired, consumed or superseded token."""
    return Problem(400, "invalid-token", "Invalid or expired link")


def current_password_invalid() -> Problem:
    # Not 401: a client treats 401 as "signed out".
    return Problem(403, "current-password-invalid", "Current password is incorrect")


def credential_conflict() -> Problem:
    return Problem(
        409,
        "credential-changed",
        "Password changed concurrently",
        "The password was changed by another request. Try again.",
    )


def limit_subject_email(submitted: str, canonical: str | None) -> str:
    """The email rate-limit subject: the case-folded canonical address, or for an invalid
    address the case-folded NFC submission (no account, but still limited)."""
    if canonical is not None:
        return rate_limit_email(canonical)
    return unicodedata.normalize("NFC", submitted).lower()


def consume_limit(
    engine: Engine,
    runtime: AuthRuntime,
    action: rate_limit.Action,
    subjects: dict[SubjectKind, str],
    *,
    ip: str,
) -> None:
    """Count one attempt in its own committed transaction; ``429`` when blocked (N3)."""
    with engine.begin() as connection:
        decision = rate_limit.consume(connection, runtime.rate_limit_key, action, subjects)
    if not decision.allowed:
        events.emit("auth.rate_limited", ip=ip, ip_key=runtime.rate_limit_key, reason=action)
        raise too_many_attempts(decision.retry_after_seconds or 1)


def accept_new_password(runtime: AuthRuntime, password: str, email: str) -> str:
    """Apply the O2 policy and the O3 breach check (no database connection). Returns the
    NFC password. The check fails open when the service is unavailable."""
    try:
        normalized = check_password_policy(password, email)
    except PasswordPolicyError as error:
        raise password_rejected(error.code) from None
    if runtime.breach.check(normalized) is BreachResult.COMPROMISED:
        raise password_rejected("compromised")
    return normalized


def hash_new_password(runtime: AuthRuntime, normalized: str) -> str:
    """Argon2id on no database connection; ``503`` when hashing capacity is exhausted."""
    try:
        return runtime.hasher.hash(normalized)
    except HashingCapacityError:
        raise authentication_busy() from None
