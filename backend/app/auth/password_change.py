"""Change password while signed in (O19; T3 B3).

The route authenticates like every session route (same transport rules: cookie with exact
Origin and CSRF token, or bearer from a non-browser client; same lookup), but not through
the request transaction: ``DbSession`` holds its pooled connection until the response, and
the current password must be verified on no connection (O4, N3). So:

1. a short transaction looks the session up and counts one attempt against the account
   limit (5 per 15 minutes, 20 per day), committed;
2. a short read transaction reads the credential (hash, version) and the address;
3. on no connection: Argon2id verification of the current password (a wrong one gives
   ``403 current-password-invalid``, never ``401``), the O2 policy, the HIBP check and the
   new hash;
4. the final transaction locks the account row first, then re-reads in fresh statements:
   the account must still be active and verified, the session still live (else ``401``),
   and the credential version unchanged since step 2 (else ``409 credential-changed``).
   It stores the new hash (version + 1), revokes every other session
   (``password_change``), supersedes outstanding reset tokens and queues a
   ``password_changed`` notice. The current session stays valid.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Final

from sqlalchemy import Engine, text

from app.auth import events, rate_limit
from app.auth.common import (
    accept_new_password,
    credential_conflict,
    current_password_invalid,
    hash_new_password,
)
from app.auth.credentials import replace_password
from app.auth.email_tokens import enqueue, supersede_tokens
from app.auth.passwords import MAX_PASSWORD_LENGTH, HashingCapacityError, normalize_password
from app.auth.runtime import AuthRuntime
from app.auth.sessions import find_session, lock_account, revoke_account_sessions
from app.auth.sign_in import authentication_busy, too_many_attempts
from app.auth.transport import PresentedCredential, unauthenticated


@dataclass(frozen=True, slots=True)
class PasswordChanged:
    account_id: uuid.UUID
    session_id: uuid.UUID
    revoked_sessions: int


_READ_CREDENTIAL: Final = text(
    """
    SELECT a.email::text AS email, c.password_hash, c.version
    FROM app_auth.accounts AS a
    LEFT JOIN app_auth.password_credentials AS c ON c.account_id = a.id
    WHERE a.id = :account_id
    """
)

_SESSION_LIVE: Final = text(
    """
    SELECT EXISTS (
        SELECT 1 FROM app_auth.sessions
        WHERE id = :session_id AND account_id = :account_id AND revoked_at IS NULL
          AND idle_expires_at > pg_catalog.now() AND absolute_expires_at > pg_catalog.now()
    )
    """
)


def change_password(
    engine: Engine,
    runtime: AuthRuntime,
    credential: PresentedCredential,
    *,
    current_password: str,
    new_password: str,
    ip: str,
) -> PasswordChanged:
    # 1. Session lookup and the account limit, committed.
    with engine.begin() as connection:
        session = find_session(connection, credential)
        if session is None:
            raise unauthenticated()
        decision = rate_limit.consume(
            connection,
            runtime.rate_limit_key,
            "password_change",
            rate_limit.subjects(account_id=str(session.account_id)),
        )
    if not decision.allowed:
        events.emit(
            "auth.rate_limited",
            account_id=session.account_id,
            ip=ip,
            ip_key=runtime.rate_limit_key,
            reason="password_change",
        )
        raise too_many_attempts(decision.retry_after_seconds or 1)
    account_id = session.account_id

    # 2. Read the credential.
    with engine.begin() as connection:
        row = connection.execute(_READ_CREDENTIAL, {"account_id": account_id}).one()

    # 3. No connection: verify, check and hash.
    current = normalize_password(current_password)
    hasher = runtime.hasher
    try:
        if len(current) > MAX_PASSWORD_LENGTH:
            raise current_password_invalid()
        if row.password_hash is None:
            hasher.verify_unknown_account(current)
            raise current_password_invalid()
        if not hasher.verify(row.password_hash, current):
            raise current_password_invalid()
    except HashingCapacityError:
        raise authentication_busy() from None
    normalized = accept_new_password(runtime, new_password, row.email)
    password_hash = hash_new_password(runtime, normalized)

    # 4. Account lock first, then fresh re-checks, then the change.
    with engine.begin() as connection:
        locked = lock_account(connection, account_id)
        if locked is None or locked.status != "active" or not locked.email_verified:
            raise unauthenticated()
        live = connection.execute(
            _SESSION_LIVE, {"session_id": session.session_id, "account_id": account_id}
        ).scalar_one()
        if not live:
            raise unauthenticated()
        if locked.credential_version != row.version or row.version is None:
            raise credential_conflict()
        if (
            replace_password(connection, account_id, password_hash, expected_version=row.version)
            is None
        ):
            raise credential_conflict()
        revoked = revoke_account_sessions(
            connection, account_id, "password_change", keep=session.session_id
        )
        supersede_tokens(connection, account_id, "password_reset")
        enqueue(connection, account_id, "password_changed")
    events.emit(
        "auth.password.changed", account_id=account_id, ip=ip, ip_key=runtime.rate_limit_key
    )
    if revoked:
        events.emit("auth.session.revoked", account_id=account_id, reason="password_change")
    return PasswordChanged(account_id, session.session_id, revoked)
