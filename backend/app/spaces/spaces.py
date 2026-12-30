"""Personal and family spaces.

* **Personal space:** created once per profile, by ``open_personal_space``, after the user has
  chosen its currency (approved 2026-12-07; never at sign-up, never with a guessed currency).
  Repeating the call returns the existing space unchanged.
* **Family space:** created by request with an idempotency key; the creator becomes its Owner
  in the same transaction. A deferred database trigger checks the one-active-Owner rule at
  commit.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any, Final

from sqlalchemy import Row, text
from sqlalchemy.orm import Session

from app.idempotency import CreateResult, insert_or_replay, request_hash
from app.spaces import audit
from app.spaces.access import not_found

PERSONAL_SPACE_NAME: Final = "Personal"

_VISIBLE: Final = """
    SELECT s.id, s.type, s.name, s.primary_currency, m.role,
           s.archived_at IS NOT NULL AS archived, s.version, s.created_at,
           s.client_request_hash
    FROM app.spaces AS s JOIN app.space_members AS m ON m.space_id = s.id
    WHERE m.profile_id = :caller AND m.status = 'active'
"""
_LIST: Final = text(_VISIBLE + " ORDER BY s.type DESC, s.created_at, s.id")  # personal first
_GET: Final = text(_VISIBLE + " AND s.id = :space_id")
_GET_PERSONAL: Final = text(_VISIBLE + " AND s.type = 'personal' AND s.created_by = :caller")
_GET_BY_KEY: Final = text(_VISIBLE + " AND s.created_by = :caller AND s.client_request_id = :key")

_INSERT_PERSONAL: Final = text(
    """
    INSERT INTO app.spaces (id, type, name, primary_currency, created_by)
    VALUES (:id, 'personal', :name, :currency, :caller)
    ON CONFLICT DO NOTHING
    """
)
_INSERT_FAMILY: Final = text(
    """
    INSERT INTO app.spaces
        (id, type, name, primary_currency, created_by, client_request_id, client_request_hash)
    VALUES (:id, 'family', :name, :currency, :caller, :key, :hash)
    """
)
_INSERT_OWNER: Final = text(
    "INSERT INTO app.space_members (space_id, profile_id, role) VALUES (:id, :caller, 'owner')"
)
_MEMBERS: Final = text(
    "SELECT profile_id, display_name, role, joined_at FROM app.list_space_members(:space_id)"
    " ORDER BY role DESC, joined_at, profile_id"  # the Owner first
)


def list_spaces(session: Session, caller: uuid.UUID) -> Sequence[Row[Any]]:
    return session.execute(_LIST, {"caller": caller}).all()


def get_space(session: Session, caller: uuid.UUID, space_id: uuid.UUID) -> Row[Any]:
    row = session.execute(_GET, {"caller": caller, "space_id": space_id}).one_or_none()
    if row is None:
        raise not_found()
    return row


def list_members(session: Session, space_id: uuid.UUID) -> Sequence[Row[Any]]:
    """Active members. The caller has checked membership (the function checks it again)."""
    return session.execute(_MEMBERS, {"space_id": space_id}).all()


def _add_owner(session: Session, caller: uuid.UUID, space_id: uuid.UUID, currency: str) -> None:
    session.execute(_INSERT_OWNER, {"id": space_id, "caller": caller})
    audit.record(
        session,
        space_id=space_id,
        entity_type="space",
        entity_id=space_id,
        action="create",
        actor=caller,
        after={"primary_currency": currency},
    )


def open_personal_space(
    session: Session, caller: uuid.UUID, currency: str
) -> CreateResult[Row[Any]]:
    space_id = uuid.uuid4()
    # A concurrent first call waits here for the other one, then finds its space.
    inserted = session.execute(
        _INSERT_PERSONAL,
        {"id": space_id, "name": PERSONAL_SPACE_NAME, "currency": currency, "caller": caller},
    ).rowcount  # type: ignore[attr-defined]
    if inserted:
        _add_owner(session, caller, space_id, currency)
    space = session.execute(_GET_PERSONAL, {"caller": caller}).one()
    return CreateResult(space, replayed=not inserted)


def create_family_space(
    session: Session, caller: uuid.UUID, *, key: uuid.UUID, name: str, currency: str
) -> CreateResult[Row[Any]]:
    payload_hash = request_hash({"name": name, "primary_currency": currency}, path_params={})

    def find_existing() -> tuple[Row[Any], bytes] | None:
        row = session.execute(_GET_BY_KEY, {"caller": caller, "key": key}).one_or_none()
        return None if row is None else (row, bytes(row.client_request_hash))

    def insert() -> Row[Any]:
        space_id = uuid.uuid4()
        session.execute(
            _INSERT_FAMILY,
            {
                "id": space_id,
                "name": name,
                "currency": currency,
                "caller": caller,
                "key": key,
                "hash": payload_hash,
            },
        )
        _add_owner(session, caller, space_id, currency)
        return get_space(session, caller, space_id)

    return insert_or_replay(
        session,
        key_constraint="spaces_client_request_key",
        payload_hash=payload_hash,
        insert=insert,
        find_existing=find_existing,
    )
