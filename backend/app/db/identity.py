"""Transaction-local request identity (transition record §5.4, §5.5).

The verified caller's ID is set inside each request transaction with::

    SELECT pg_catalog.set_config('pebble.user_id', :user_id, true)

The third argument makes the setting transaction-local: it disappears at COMMIT or ROLLBACK,
so a pooled server connection never carries one request's identity into the next. Session-level
``SET`` is never used. ``app.current_user_id()`` reads the value for RLS policies.

Only a ``VerifiedIdentity`` can reach the database. It is produced solely by the
authentication layer, which arrives in T3; until then ``get_verified_identity`` returns
``None`` and requests run without identity (``app.current_user_id()`` is NULL). No user ID is
ever taken from headers, cookies, query parameters or bodies. Tests inject an identity by
overriding the ``get_verified_identity`` dependency.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final
from uuid import UUID

from sqlalchemy import Connection, event, text
from sqlalchemy.orm import Session, SessionTransaction

IDENTITY_SETTING: Final = "pebble.user_id"
_SET_IDENTITY: Final = text("SELECT pg_catalog.set_config('pebble.user_id', :user_id, true)")


@dataclass(frozen=True, slots=True)
class VerifiedIdentity:
    """The caller, as proven by the authentication layer (T3). Never built from request data."""

    user_id: UUID

    def __post_init__(self) -> None:
        if not isinstance(self.user_id, UUID):
            raise TypeError("VerifiedIdentity.user_id must be a uuid.UUID")


def get_verified_identity() -> VerifiedIdentity | None:
    """FastAPI dependency: the verified caller, or ``None``.

    T2 has no authentication, so this always returns ``None``. T3 replaces it with session
    verification. It takes no request input on purpose.
    """
    return None


def bind_identity(session: Session, identity: VerifiedIdentity | None) -> None:
    """Set the identity inside the session's request transaction.

    ``after_begin`` fires when the transaction acquires its connection, before any statement
    of the request runs, so no query in the transaction can run without it. Request sessions
    have ``autobegin=False`` and exactly one transaction, so there is no second transaction
    that could run without identity. The listener belongs to this session object only.
    """
    if identity is None:
        return
    if not isinstance(identity, VerifiedIdentity):
        raise TypeError("identity must be a VerifiedIdentity")
    user_id = str(identity.user_id)

    def _set_identity(
        _session: Session, _transaction: SessionTransaction, connection: Connection
    ) -> None:
        connection.execute(_SET_IDENTITY, {"user_id": user_id})

    event.listen(session, "after_begin", _set_identity)
