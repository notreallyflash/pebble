"""Family invitations: a shareable link, usable only by the verified invited address (D12).

* The token is random (256 bits), returned once and stored only as SHA-256. Pebble sends no
  email; the Owner shares the link. A lost link is replaced with ``reissue``, which ends the
  old one at once.
* **Owner operations** (create, list, revoke, reissue) require the active Owner.
* **Invitee operations** (view, accept, decline) need the token, a session and a verified
  address equal to the invited one. An unknown token is ``404``; another address is ``403``
  and learns nothing about the space, not even when it belongs to the Owner.
* **State changes** are conditional updates of a pending, unexpired row, so of two racing
  requests exactly one wins and the other reads the committed result. Repeating a request that
  succeeded returns the same answer and writes nothing.
* **Expiry:** seven days. Reads report it without writing; the stored status changes only when
  a replacement invitation is created, audited as a system change.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from sqlalchemy import Row, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.crypto import is_well_formed_token, new_session_token, token_digest
from app.errors import Problem
from app.idempotency import CreateResult, insert_or_replay, is_unique_violation_on, request_hash
from app.spaces import audit
from app.spaces.access import SpaceAccess, not_found

EXPIRY_DAYS: Final = 7

# The status a reader sees: a pending invitation past its expiry is expired.
_EFFECTIVE_STATUS: Final = (
    "CASE WHEN i.status = 'pending' AND i.expires_at <= pg_catalog.now()"
    " THEN 'expired' ELSE i.status END"
)
_FIELDS: Final = (
    f"i.id, i.space_id, i.invited_email::text AS invited_email, {_EFFECTIVE_STATUS} AS status,"
    " i.created_at, i.expires_at, i.accepted_profile_id, i.client_request_hash"
)

# ruff: noqa: S608 - the statements are built from the fixed fragments above only
_LIST_PENDING: Final = text(
    f"SELECT {_FIELDS} FROM app.invitations AS i"
    " WHERE i.space_id = :space_id AND i.status = 'pending' ORDER BY i.created_at, i.id"
)
_GET: Final = text(
    f"SELECT {_FIELDS} FROM app.invitations AS i WHERE i.space_id = :space_id AND i.id = :id"
)
_GET_BY_KEY: Final = text(
    f"SELECT {_FIELDS} FROM app.invitations AS i"
    " WHERE i.invited_by = :caller AND i.client_request_id = :key"
)
_GET_BY_TOKEN: Final = text(
    f"SELECT {_FIELDS}, app.is_invitee(i.invited_email) AS is_invitee"
    " FROM app.invitations AS i WHERE i.token_hash = :token_hash"
)
_EXISTS: Final = text("SELECT app.invitation_exists(:token_hash)")
_PREVIEW: Final = text("SELECT space_name, invited_by_name FROM app.invitation_preview(:id)")

_IS_MEMBER_EMAIL: Final = text(
    """
    SELECT EXISTS (
        SELECT 1 FROM app_auth.accounts AS a
        JOIN app.space_members AS m ON m.profile_id = a.id
        WHERE a.email = CAST(:email AS public.citext)
          AND m.space_id = :space_id AND m.status = 'active'
    )
    """
)
_EXPIRE_STALE: Final = text(
    """
    UPDATE app.invitations SET status = 'expired'
    WHERE space_id = :space_id AND invited_email = CAST(:email AS public.citext)
      AND status = 'pending' AND expires_at <= pg_catalog.now()
    RETURNING id
    """
)
_INSERT: Final = text(
    """
    INSERT INTO app.invitations
        (id, space_id, invited_email, token_hash, invited_by, created_at, expires_at,
         client_request_id, client_request_hash)
    VALUES (:id, :space_id, CAST(:email AS public.citext), :token_hash, :caller,
            pg_catalog.now(), pg_catalog.now() + pg_catalog.make_interval(days => :days),
            :key, :hash)
    """
)
_REVOKE: Final = text(
    "UPDATE app.invitations SET status = 'revoked' WHERE id = :id AND space_id = :space_id"
    " AND status = 'pending' AND expires_at > pg_catalog.now()"
)
_REISSUE: Final = text(
    "UPDATE app.invitations SET token_hash = :token_hash WHERE id = :id"
    " AND space_id = :space_id AND status = 'pending' AND expires_at > pg_catalog.now()"
)
# The token is part of the condition: a link reissued meanwhile no longer works.
_RESPOND: Final = text(
    """
    UPDATE app.invitations SET status = :status, responded_at = pg_catalog.now(),
        accepted_profile_id = CAST(:accepted_by AS uuid)
    WHERE id = :id AND token_hash = :token_hash
      AND status = 'pending' AND expires_at > pg_catalog.now()
    """
)

_MEMBERSHIP: Final = text(
    "SELECT space_id, role, status, joined_at FROM app.space_members"
    " WHERE space_id = :space_id AND profile_id = :caller"
)
_REJOIN: Final = text(
    "UPDATE app.space_members SET status = 'active', joined_at = pg_catalog.now(),"
    " ended_at = NULL, ended_by = NULL"
    " WHERE space_id = :space_id AND profile_id = :caller AND status <> 'active'"
)
_JOIN: Final = text(
    "INSERT INTO app.space_members (space_id, profile_id, role)"
    " VALUES (:space_id, :caller, 'member')"
)


@dataclass(frozen=True, slots=True)
class IssuedInvitation:
    """``token`` is present only in the response that created or reissued the link."""

    row: Row[Any]
    token: str | None = field(repr=False)


@dataclass(frozen=True, slots=True)
class InvitationPreview:
    space_name: str
    invited_by_name: str | None
    status: str
    expires_at: datetime


def _state_conflict(status: str) -> Problem:
    """409 naming the invitation's current state, for example ``invitation-expired``."""
    return Problem(409, f"invitation-{status}", f"This invitation is {status}")


def _already_member() -> Problem:
    return Problem(409, "already-member", "Already a member of this space")


def _changed(session: Session, statement: Any, values: dict[str, Any]) -> bool:
    return bool(session.execute(statement, values).rowcount == 1)  # type: ignore[attr-defined]


# ------------------------------------------------------------------------ Owner


def _require_invitable(space: SpaceAccess) -> None:
    if space.type != "family":
        raise Problem(409, "personal-space", "A personal space cannot have other members")
    if space.archived:
        raise Problem(409, "space-archived", "This space is archived")


def list_pending(session: Session, space: SpaceAccess) -> Sequence[Row[Any]]:
    return session.execute(_LIST_PENDING, {"space_id": space.space_id}).all()


def create_invitation(
    session: Session, caller: uuid.UUID, space: SpaceAccess, *, key: uuid.UUID, email: str
) -> CreateResult[IssuedInvitation]:
    """``email`` is canonical (``app.auth.emails``). The caller has passed ``require_owner``."""
    payload_hash = request_hash({"email": email}, path_params={"space_id": space.space_id})

    def find_existing() -> tuple[IssuedInvitation, bytes] | None:
        row = session.execute(_GET_BY_KEY, {"caller": caller, "key": key}).one_or_none()
        return None if row is None else (IssuedInvitation(row, None), bytes(row[-1]))

    def insert() -> IssuedInvitation:
        _require_invitable(space)
        target = {"space_id": space.space_id, "email": email}
        if session.execute(_IS_MEMBER_EMAIL, target).scalar_one():
            raise _already_member()
        for stale in session.execute(_EXPIRE_STALE, target).scalars().all():
            audit.record(
                session,
                space_id=space.space_id,
                entity_type="invitation",
                entity_id=stale,
                action="expire",
                actor=None,
                before={"status": "pending"},
                after={"status": "expired"},
            )
        invitation_id = uuid.uuid4()
        token = new_session_token()
        session.execute(
            _INSERT,
            {
                **target,
                "id": invitation_id,
                "token_hash": token_digest(token),
                "caller": caller,
                "days": EXPIRY_DAYS,
                "key": key,
                "hash": payload_hash,
            },
        )
        audit.record(
            session,
            space_id=space.space_id,
            entity_type="invitation",
            entity_id=invitation_id,
            action="create",
            actor=caller,
            after={"status": "pending"},
        )
        row = session.execute(_GET, {"space_id": space.space_id, "id": invitation_id}).one()
        return IssuedInvitation(row, token)

    try:
        return insert_or_replay(
            session,
            key_constraint="invitations_client_request_key",
            payload_hash=payload_hash,
            insert=insert,
            find_existing=find_existing,
        )
    except IntegrityError as error:
        if is_unique_violation_on(error, "invitations_one_pending_key"):
            raise Problem(
                409,
                "invitation-pending",
                "Already invited",
                "This address already has a pending invitation. Reissue its link instead.",
            ) from None
        raise


def _current(session: Session, space: SpaceAccess, invitation_id: uuid.UUID) -> Row[Any]:
    row = session.execute(_GET, {"space_id": space.space_id, "id": invitation_id}).one_or_none()
    if row is None:
        raise not_found()
    return row


def revoke_invitation(
    session: Session, caller: uuid.UUID, space: SpaceAccess, invitation_id: uuid.UUID
) -> None:
    if _changed(session, _REVOKE, {"id": invitation_id, "space_id": space.space_id}):
        audit.record(
            session,
            space_id=space.space_id,
            entity_type="invitation",
            entity_id=invitation_id,
            action="revoke",
            actor=caller,
            before={"status": "pending"},
            after={"status": "revoked"},
        )
        return
    current = _current(session, space, invitation_id)
    if current.status != "revoked":
        raise _state_conflict(current.status)


def reissue_link(
    session: Session, caller: uuid.UUID, space: SpaceAccess, invitation_id: uuid.UUID
) -> IssuedInvitation:
    """A new link for a pending invitation; the old one stops working. The expiry stays."""
    token = new_session_token()
    values = {
        "id": invitation_id,
        "space_id": space.space_id,
        "token_hash": token_digest(token),
    }
    changed = _changed(session, _REISSUE, values)
    current = _current(session, space, invitation_id)
    if not changed:
        raise _state_conflict(current.status)
    audit.record(
        session,
        space_id=space.space_id,
        entity_type="invitation",
        entity_id=invitation_id,
        action="reissue",
        actor=caller,
    )
    return IssuedInvitation(current, token)


# ---------------------------------------------------------------------- invitee


def _for_invitee(session: Session, token: str) -> Row[Any]:
    if not is_well_formed_token(token):
        raise not_found()
    digest = token_digest(token)
    row = session.execute(_GET_BY_TOKEN, {"token_hash": digest}).one_or_none()
    if row is not None and row.is_invitee:
        return row
    # The row is hidden by RLS from everyone but the invitee and the Owner.
    if row is None and not session.execute(_EXISTS, {"token_hash": digest}).scalar_one():
        raise not_found()
    raise Problem(
        403,
        "invitation-email-mismatch",
        "This invitation is for another email address",
        "Sign in with the address that was invited.",
    )


def preview(session: Session, token: str) -> InvitationPreview:
    row = _for_invitee(session, token)
    shown = session.execute(_PREVIEW, {"id": row.id}).one()
    return InvitationPreview(shown.space_name, shown.invited_by_name, row.status, row.expires_at)


def _membership(session: Session, caller: uuid.UUID, space_id: uuid.UUID) -> Row[Any] | None:
    return session.execute(_MEMBERSHIP, {"space_id": space_id, "caller": caller}).one_or_none()


def accept(session: Session, caller: uuid.UUID, token: str) -> Row[Any]:
    """The caller's membership. Repeating a successful accept returns it again."""
    row = _for_invitee(session, token)
    member = _membership(session, caller, row.space_id)
    active = member is not None and member.status == "active"
    if active and row.status == "pending":
        raise _already_member()
    answer = {"id": row.id, "token_hash": token_digest(token), "accepted_by": caller}
    if _changed(session, _RESPOND, {**answer, "status": "accepted"}):
        where = {"space_id": row.space_id, "caller": caller}
        if not _changed(session, _REJOIN, where):
            session.execute(_JOIN, where)
        audit.record(
            session,
            space_id=row.space_id,
            entity_type="invitation",
            entity_id=row.id,
            action="accept",
            actor=caller,
            before={"status": "pending"},
            after={"status": "accepted", "profile_id": str(caller), "role": "member"},
        )
    else:
        # Not pending any more, or a concurrent request got there first: read again.
        row = _for_invitee(session, token)
        if row.status != "accepted" or row.accepted_profile_id != caller:
            raise _state_conflict(row.status)
    member = _membership(session, caller, row.space_id)
    if member is None or member.status != "active":
        raise _state_conflict("accepted")  # accepted earlier, but the membership has ended
    return member


def decline(session: Session, caller: uuid.UUID, token: str) -> InvitationPreview:
    row = _for_invitee(session, token)
    answer = {"id": row.id, "token_hash": token_digest(token), "accepted_by": None}
    if _changed(session, _RESPOND, {**answer, "status": "declined"}):
        audit.record(
            session,
            space_id=row.space_id,
            entity_type="invitation",
            entity_id=row.id,
            action="decline",
            actor=caller,
            before={"status": "pending"},
            after={"status": "declined"},
        )
    else:
        row = _for_invitee(session, token)
        if row.status != "declined":
            raise _state_conflict(row.status)
    return preview(session, token)
