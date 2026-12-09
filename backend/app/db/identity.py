"""Transaction-local request identity (transition record §5.4, §5.5; T3 B2).

The verified caller's ID is set inside the request transaction with::

    SELECT pg_catalog.set_config('pebble.user_id', :user_id, true)

The third argument makes the setting transaction-local: it disappears at COMMIT or ROLLBACK,
so a pooled server connection never carries one request's identity into the next. Session-level
``SET`` is never used. ``app.current_user_id()`` reads the value for RLS policies.

Only a ``VerifiedIdentity`` can reach the database, and only ``app.auth.sessions`` builds one,
from a session row found by the SHA-256 digest of a presented token. The request session
(``app.db.session``) looks the session up as the first statement of the request transaction,
binds the identity immediately after, and only then runs the endpoint, so no ``app.*`` query
of the request can run without it. No user ID is ever taken from headers, cookies, query
parameters or bodies.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

IDENTITY_SETTING: Final = "pebble.user_id"
_SET_IDENTITY: Final = text("SELECT pg_catalog.set_config('pebble.user_id', :user_id, true)")


@dataclass(frozen=True, slots=True)
class VerifiedIdentity:
    """The caller, as proven by a live session. Never built from request data."""

    user_id: UUID

    def __post_init__(self) -> None:
        if not isinstance(self.user_id, UUID):
            raise TypeError("VerifiedIdentity.user_id must be a uuid.UUID")


def bind_identity(session: Session, identity: VerifiedIdentity) -> None:
    """Set the identity in the session's current transaction (transaction-local)."""
    if not isinstance(identity, VerifiedIdentity):
        raise TypeError("identity must be a VerifiedIdentity")
    if not session.in_transaction():
        raise RuntimeError("the identity can only be bound inside the request transaction")
    session.execute(_SET_IDENTITY, {"user_id": str(identity.user_id)})
