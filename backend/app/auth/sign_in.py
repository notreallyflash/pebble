"""Sign-in: three short transactions around an Argon2 verification on no connection (N3).

1. **Rate limit** (own transaction, committed): one attempt is counted against every O7
   sign-in limit for the submitted email (whether or not an account exists), the client IP
   and both together. A blocked attempt ends here with ``429`` and ``Retry-After``, before
   any account lookup or hashing, and its counted attempt stays committed.
2. **Read** (own transaction): the account and its credential, by
   ``email = CAST(:email AS public.citext)`` (case-insensitive; a text bind would not be).
3. **Verify** on no database connection: Argon2id against the stored hash, or against the
   dummy hash when there is no account, so unknown emails cost the same work. A submitted
   password longer than the policy maximum, or an address that is not valid, can match no
   account and is refused before any hashing. A rehash, when the stored parameters are
   weaker, is also computed here.
4. **Final** (own transaction): lock the account row, re-check that it is active and
   verified and that the credential version is the one that was verified (correction B),
   store the rehash if any, enforce the session cap and insert the session (correction C),
   and reset the email-and-IP counters. Any change since step 2 gives the generic ``401``.

At most one pooled connection is in use at any moment, and none during hashing. The session
type is the caller's argument (the route), never a request field (correction A).

Responses: wrong password, unknown email, invalid email, over-long password, a disabled
account and an unverified account all give the same generic ``401`` (§6.1). The correct
password of an unverified account is not distinguished: anyone can register an address with
a password of their choice, so knowing it proves nothing about the address, and a distinct
answer would reveal whether the address already had an account. Only the security event
records the difference.
"""

from __future__ import annotations

import unicodedata
import uuid
from dataclasses import dataclass, field
from typing import Final

from sqlalchemy import Engine, text

from app.auth import events, rate_limit
from app.auth.crypto import new_session_token, token_digest
from app.auth.emails import InvalidEmailError, canonical_email, rate_limit_email
from app.auth.passwords import MAX_PASSWORD_LENGTH, HashingCapacityError, normalize_password
from app.auth.runtime import AuthRuntime
from app.auth.sessions import NewSession, create_session, lock_account
from app.auth.transport import ClientType
from app.errors import Problem


def invalid_credentials() -> Problem:
    return Problem(401, "invalid-credentials", "Invalid email or password")


def too_many_attempts(retry_after: int) -> Problem:
    return Problem(
        429,
        "too-many-requests",
        "Too many requests",
        "Too many attempts. Try again later.",
        headers={"Retry-After": str(retry_after)},
    )


def authentication_busy() -> Problem:
    return Problem(
        503,
        "authentication-busy",
        "Authentication busy",
        "Too many sign-ins are being processed. Try again.",
        headers={"Retry-After": "1"},
    )


@dataclass(frozen=True, slots=True)
class SignInResult:
    account_id: uuid.UUID
    token: str = field(repr=False)
    token_hash: bytes = field(repr=False)
    session: NewSession


_READ_ACCOUNT: Final = text(
    """
    SELECT a.id, a.status, a.email_verified_at IS NOT NULL AS email_verified,
           c.password_hash, c.version
    FROM app_auth.accounts AS a
    LEFT JOIN app_auth.password_credentials AS c ON c.account_id = a.id
    WHERE a.email = CAST(:email AS public.citext)
    """
)

# Only a session of the account already locked in this transaction (lock order).
_REVOKE_REPLACED: Final = text(
    "UPDATE app_auth.sessions SET revoked_at = pg_catalog.now(), revoked_reason = 'sign_out'"
    " WHERE token_hash = :token_hash AND account_id = :account_id AND revoked_at IS NULL"
)

_STORE_REHASH: Final = text(
    """
    UPDATE app_auth.password_credentials SET password_hash = :password_hash
    WHERE account_id = :account_id AND version = :version
    """
)


def _limit_subject_email(submitted: str, canonical: str | None) -> str:
    if canonical is not None:
        return rate_limit_email(canonical)
    # Not a valid address, so no account; still limited under a stable, case-folded subject.
    return unicodedata.normalize("NFC", submitted).lower()


def sign_in(
    engine: Engine,
    runtime: AuthRuntime,
    *,
    email: str,
    password: str,
    ip: str,
    client_type: ClientType,
    replaces: bytes | None = None,
) -> SignInResult:
    """``replaces``: digest of the session token the client already holds (Web cookie). If
    it is a live session of the same account, it is revoked (``sign_out``) in the final
    transaction, so re-signing-in never leaves an orphaned session behind."""
    try:
        canonical: str | None = canonical_email(email)
    except InvalidEmailError:
        canonical = None
    limited = rate_limit.subjects(email=_limit_subject_email(email, canonical), ip=ip)

    # 1. Count the attempt and commit it before anything else.
    with engine.begin() as connection:
        decision = rate_limit.consume(connection, runtime.rate_limit_key, "sign_in", limited)
    key = runtime.rate_limit_key
    if not decision.allowed:
        events.emit("auth.sign_in.rate_limited", ip=ip, ip_key=key)
        raise too_many_attempts(decision.retry_after_seconds or 1)

    normalized = normalize_password(password)
    if canonical is None or len(normalized) > MAX_PASSWORD_LENGTH:
        events.emit("auth.sign_in.failed", ip=ip, ip_key=key, reason="invalid_credentials")
        raise invalid_credentials()

    # 2. Read the account and credential in a short transaction of its own.
    with engine.begin() as connection:
        row = connection.execute(_READ_ACCOUNT, {"email": canonical}).one_or_none()

    # 3. Hash on no connection.
    hasher = runtime.hasher
    account_id = row.id if row is not None else None
    failure: events.Reason = "invalid_credentials"  # for the security event only
    try:
        if row is None or row.password_hash is None:
            hasher.verify_unknown_account(normalized)
            raise invalid_credentials()
        if not hasher.verify(row.password_hash, normalized):
            raise invalid_credentials()
        if row.status != "active":
            raise invalid_credentials()
        if not row.email_verified:
            failure = "email_not_verified"
            raise invalid_credentials()
        rehash = hasher.hash(normalized) if hasher.needs_rehash(row.password_hash) else None
    except HashingCapacityError:
        events.emit(
            "auth.sign_in.failed", account_id=account_id, ip=ip, ip_key=key, reason="hashing_busy"
        )
        raise authentication_busy() from None
    except Problem:
        events.emit("auth.sign_in.failed", account_id=account_id, ip=ip, ip_key=key, reason=failure)
        raise

    token = new_session_token()
    digest = token_digest(token)

    # 4. Re-check under the account lock, then create the session.
    with engine.begin() as connection:
        locked = lock_account(connection, row.id)
        if (
            locked is None
            or locked.status != "active"
            or not locked.email_verified
            or locked.credential_version != row.version
        ):
            events.emit(
                "auth.sign_in.failed",
                account_id=row.id,
                ip=ip,
                ip_key=key,
                reason="credential_changed",
            )
            raise invalid_credentials()
        if rehash is not None:
            connection.execute(
                _STORE_REHASH,
                {"password_hash": rehash, "account_id": row.id, "version": row.version},
            )
        replaced = 0
        if replaces is not None:
            replaced = connection.execute(
                _REVOKE_REPLACED, {"token_hash": replaces, "account_id": row.id}
            ).rowcount
        created = create_session(connection, row.id, client_type, digest)
        rate_limit.reset(
            connection, runtime.rate_limit_key, "sign_in", "email_ip", limited["email_ip"]
        )
    events.emit("auth.sign_in.succeeded", account_id=row.id, ip=ip, ip_key=key)
    if replaced:
        events.emit("auth.session.revoked", account_id=row.id, reason="sign_out")
    if created.capped:
        events.emit("auth.session.revoked", account_id=row.id, reason="session_cap")
    return SignInResult(row.id, token, digest, created)
