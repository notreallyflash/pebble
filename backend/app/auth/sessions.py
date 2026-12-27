"""Server-side sessions in ``app_auth.sessions`` (O1, §6.2; corrections B and C).

* **Lifetimes (O1):** Web idle 12 hours and absolute 7 days; Android idle 30 days and
  absolute 90 days. Database time is authoritative for every expiry.
* **Lookup** runs inside the request's own transaction, on the request's single connection:
  the token digest must match a session that is not revoked, not idle-expired, not
  absolute-expired, of the client type that the transport implies, whose account is active
  and verified. Only then is the identity bound.
* **Sliding refresh:** ``last_seen_at`` is written at most every 15 minutes, by a conditional
  update that also sets ``idle_expires_at = LEAST(now() + idle, absolute_expires_at)``. It is
  the request transaction's LAST statement, run just before commit (``refresh_session``), so
  the session row is locked only for that instant and always after any account lock the
  endpoint took: the account-row-first order holds and two requests cannot deadlock. The row
  is claimed with ``FOR UPDATE SKIP LOCKED``, so a request never waits for another one on the
  same session. The refresh is lost if the request fails; the next request refreshes. Values
  returned to the client are those read at lookup.
* **Account lock order (correction B):** every transaction that creates sessions or changes
  credentials or session state for an account first locks the account row
  (``lock_account``), then touches credentials and sessions. Sign-in re-checks the account
  state and the credential version under that lock, so a sign-in that verified an old
  password can never create a session after a password reset or change has committed.
* **Session cap (correction C):** at most 10 active sessions per account. Under the account
  lock, the least recently used active sessions beyond the newest 9 are revoked
  (``session_cap``) before the new one is inserted, so concurrent sign-ins serialise and the
  cap holds. The victims are locked when chosen and re-checked (``revoked_at IS NULL``) when
  updated, so a sign-out that commits meanwhile keeps its own reason and time. Signing in
  never fails because of the cap.

``VerifiedIdentity`` is constructed only here, from a session row found by its digest.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, Literal

from sqlalchemy import Connection, text

from app.auth.transport import ClientType, PresentedCredential, Transport
from app.db.identity import VerifiedIdentity

LAST_SEEN_INTERVAL: Final = timedelta(minutes=15)
MAX_ACTIVE_SESSIONS: Final = 10

RevocationReason = Literal[
    "sign_out", "other_sessions_revoked", "password_reset", "password_change", "session_cap"
]


@dataclass(frozen=True, slots=True)
class Lifetime:
    idle: timedelta
    absolute: timedelta


LIFETIMES: Final[dict[ClientType, Lifetime]] = {
    "web": Lifetime(idle=timedelta(hours=12), absolute=timedelta(days=7)),
    "android": Lifetime(idle=timedelta(days=30), absolute=timedelta(days=90)),
}


@dataclass(frozen=True, slots=True)
class AuthenticatedSession:
    """The caller's verified session. The digest is kept for the CSRF token only."""

    session_id: uuid.UUID
    account_id: uuid.UUID
    client_type: ClientType
    transport: Transport
    created_at: datetime
    idle_expires_at: datetime
    absolute_expires_at: datetime
    token_digest: bytes = field(repr=False)
    refresh_due: bool = False

    @property
    def identity(self) -> VerifiedIdentity:
        return VerifiedIdentity(self.account_id)


@dataclass(frozen=True, slots=True)
class NewSession:
    session_id: uuid.UUID
    created_at: datetime
    idle_expires_at: datetime
    absolute_expires_at: datetime
    capped: int = 0  # sessions revoked by the cap to make room for this one


@dataclass(frozen=True, slots=True)
class LockedAccount:
    status: str
    email_verified: bool
    credential_version: int | None


def _seconds(delta: timedelta) -> int:
    return int(delta.total_seconds())


_LOOKUP: Final = text(
    """
    SELECT s.id, s.account_id, s.client_type, s.created_at, s.idle_expires_at,
           s.absolute_expires_at,
           s.last_seen_at <= pg_catalog.now() - pg_catalog.make_interval(secs => :interval)
               AS refresh_due
    FROM app_auth.sessions AS s
    JOIN app_auth.accounts AS a ON a.id = s.account_id
    WHERE s.token_hash = :token_hash
      AND s.client_type = :client_type
      AND s.revoked_at IS NULL
      AND s.idle_expires_at > pg_catalog.now()
      AND s.absolute_expires_at > pg_catalog.now()
      AND a.status = 'active'
      AND a.email_verified_at IS NOT NULL
    """
)

_REFRESH: Final = text(
    """
    UPDATE app_auth.sessions AS s SET last_seen_at = pg_catalog.now(),
        idle_expires_at = LEAST(
            pg_catalog.now() + pg_catalog.make_interval(secs => :idle), s.absolute_expires_at
        )
    WHERE s.id = (
        SELECT c.id FROM app_auth.sessions AS c
        WHERE c.id = :session_id
          AND c.revoked_at IS NULL
          AND c.last_seen_at <= pg_catalog.now() - pg_catalog.make_interval(secs => :interval)
        FOR UPDATE SKIP LOCKED
    )
    RETURNING s.idle_expires_at
    """
)


def find_session(
    connection: Connection, credential: PresentedCredential
) -> AuthenticatedSession | None:
    """The live session for a presented credential, or None. Takes no lock."""
    client_type = credential.client_type
    row = connection.execute(
        _LOOKUP,
        {
            "token_hash": credential.token_digest,
            "client_type": client_type,
            "interval": _seconds(LAST_SEEN_INTERVAL),
        },
    ).one_or_none()
    if row is None:
        return None
    return AuthenticatedSession(
        session_id=row.id,
        account_id=row.account_id,
        client_type=client_type,
        transport=credential.transport,
        created_at=row.created_at,
        idle_expires_at=row.idle_expires_at,
        absolute_expires_at=row.absolute_expires_at,
        token_digest=credential.token_digest,
        refresh_due=bool(row.refresh_due),
    )


def refresh_session(connection: Connection, session: AuthenticatedSession) -> None:
    """Slide the idle expiry if due. Call it as the last statement before commit."""
    if not session.refresh_due:
        return
    connection.execute(
        _REFRESH,
        {
            "session_id": session.session_id,
            "idle": _seconds(LIFETIMES[session.client_type].idle),
            "interval": _seconds(LAST_SEEN_INTERVAL),
        },
    )


_LOCK_ACCOUNT: Final = text(
    "SELECT a.id FROM app_auth.accounts AS a WHERE a.id = :account_id FOR UPDATE"
)

# Read in a separate statement AFTER the lock is held. Under READ COMMITTED each statement
# takes a new snapshot, so this one sees everything committed before the lock was granted.
# (Reading in the locking statement would not: after a lock wait PostgreSQL re-checks only
# the locked row, and a joined credential row would still come from the old snapshot. The
# concurrency tests caught exactly that: a reset committed during the wait went unseen.)
_ACCOUNT_STATE: Final = text(
    """
    SELECT a.status, a.email_verified_at IS NOT NULL AS email_verified, c.version
    FROM app_auth.accounts AS a
    LEFT JOIN app_auth.password_credentials AS c ON c.account_id = a.id
    WHERE a.id = :account_id
    """
)


def lock_account(connection: Connection, account_id: uuid.UUID) -> LockedAccount | None:
    """Lock the account row (always the first lock an account-changing transaction takes),
    then return its state as committed at that point, or None if it no longer exists."""
    if connection.execute(_LOCK_ACCOUNT, {"account_id": account_id}).one_or_none() is None:
        return None
    row = connection.execute(_ACCOUNT_STATE, {"account_id": account_id}).one()
    return LockedAccount(row.status, row.email_verified, row.version)


_ENFORCE_CAP: Final = text(
    """
    UPDATE app_auth.sessions SET revoked_at = pg_catalog.now(), revoked_reason = 'session_cap'
    WHERE revoked_at IS NULL AND id IN (
        SELECT id FROM app_auth.sessions
        WHERE account_id = :account_id
          AND revoked_at IS NULL
          AND idle_expires_at > pg_catalog.now()
          AND absolute_expires_at > pg_catalog.now()
        ORDER BY last_seen_at DESC, created_at DESC, id
        OFFSET :keep
        FOR UPDATE
    )
    """
)

_INSERT_SESSION: Final = text(
    """
    INSERT INTO app_auth.sessions
        (id, token_hash, account_id, client_type, created_at, last_seen_at,
         idle_expires_at, absolute_expires_at)
    VALUES (:id, :token_hash, :account_id, :client_type, pg_catalog.now(), pg_catalog.now(),
            pg_catalog.now() + pg_catalog.make_interval(secs => :idle),
            pg_catalog.now() + pg_catalog.make_interval(secs => :absolute))
    RETURNING created_at, idle_expires_at, absolute_expires_at
    """
)


def create_session(
    connection: Connection, account_id: uuid.UUID, client_type: ClientType, token_hash: bytes
) -> NewSession:
    """Insert a new session. The caller must already hold ``lock_account`` for the account
    in this transaction: the cap is only safe under that lock."""
    capped = connection.execute(
        _ENFORCE_CAP, {"account_id": account_id, "keep": MAX_ACTIVE_SESSIONS - 1}
    ).rowcount
    lifetime = LIFETIMES[client_type]
    session_id = uuid.uuid4()
    row = connection.execute(
        _INSERT_SESSION,
        {
            "id": session_id,
            "token_hash": token_hash,
            "account_id": account_id,
            "client_type": client_type,
            "idle": _seconds(lifetime.idle),
            "absolute": _seconds(lifetime.absolute),
        },
    ).one()
    return NewSession(
        session_id, row.created_at, row.idle_expires_at, row.absolute_expires_at, capped
    )


_REVOKE_ONE: Final = text(
    """
    UPDATE app_auth.sessions SET revoked_at = pg_catalog.now(), revoked_reason = :reason
    WHERE id = :session_id AND revoked_at IS NULL
    """
)

_REVOKE_OTHERS: Final = text(
    """
    UPDATE app_auth.sessions SET revoked_at = pg_catalog.now(), revoked_reason = :reason
    WHERE account_id = :account_id AND revoked_at IS NULL
      AND (CAST(:keep AS uuid) IS NULL OR id <> CAST(:keep AS uuid))
    """
)


def revoke_session(connection: Connection, session_id: uuid.UUID, reason: RevocationReason) -> bool:
    return (
        connection.execute(_REVOKE_ONE, {"session_id": session_id, "reason": reason}).rowcount == 1
    )


def revoke_account_sessions(
    connection: Connection,
    account_id: uuid.UUID,
    reason: RevocationReason,
    *,
    keep: uuid.UUID | None = None,
) -> int:
    """Revoke every unrevoked session of the account except ``keep``. The caller must hold
    ``lock_account`` (so that no sign-in completes in between)."""
    return connection.execute(
        _REVOKE_OTHERS,
        {"account_id": account_id, "reason": reason, "keep": keep},
    ).rowcount
