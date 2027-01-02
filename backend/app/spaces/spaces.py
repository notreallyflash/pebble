"""Personal and family spaces.

* **Personal space:** created once per profile, by ``open_personal_space``, after the user has
  chosen its currency (approved 2026-12-07; never at sign-up, never with a guessed currency).
  Repeating the call returns the existing space unchanged.
* **Family space:** created by request with an idempotency key; the creator becomes its Owner
  in the same transaction. A deferred database trigger checks the one-active-Owner rule at
  commit.
* **Categories:** both creations give the space its sixteen seeded categories in the same
  transaction (``app.finance.categories.seed``). That is not a financial record: the
  currency stays unlocked.
* **Changes:** the Owner renames a space or changes its currency (D2), with the ``version``
  last read. Once ``currency_locked_at`` is set (the first financial record), the currency
  never changes again; a database trigger enforces the same rule.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any, Final

from sqlalchemy import Row, text
from sqlalchemy.orm import Session

from app.errors import Problem
from app.finance import categories
from app.idempotency import CreateResult, insert_or_replay, request_hash
from app.spaces import audit
from app.spaces.access import SpaceAccess, not_found, stale_version

PERSONAL_SPACE_NAME: Final = "Personal"

_VISIBLE: Final = """
    SELECT s.id, s.type, s.name, s.primary_currency, m.role,
           s.archived_at IS NOT NULL AS archived, s.version, s.created_at,
           s.client_request_hash, s.currency_locked_at,
           s.currency_locked_at IS NOT NULL AS currency_locked
    FROM app.spaces AS s JOIN app.space_members AS m ON m.space_id = s.id
    WHERE m.profile_id = :caller AND m.status = 'active'
"""
_LIST: Final = text(_VISIBLE + " ORDER BY s.type DESC, s.created_at, s.id")  # personal first
_GET: Final = text(_VISIBLE + " AND s.id = :space_id")
# NO KEY: inserts that only reference the space (members, invitations) need not wait.
_LOCK: Final = text(_VISIBLE + " AND s.id = :space_id FOR NO KEY UPDATE OF s")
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
_UPDATE: Final = text(
    """
    UPDATE app.spaces SET name = :name, primary_currency = :currency, updated_by = :caller,
        version = version + 1, updated_at = pg_catalog.now()
    WHERE id = :space_id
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
        categories.seed(session, caller, space_id)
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
        categories.seed(session, caller, space_id)
        return get_space(session, caller, space_id)

    return insert_or_replay(
        session,
        key_constraint="spaces_client_request_key",
        payload_hash=payload_hash,
        insert=insert,
        find_existing=find_existing,
    )


def update_space(
    session: Session,
    caller: uuid.UUID,
    space: SpaceAccess,
    *,
    version: int,
    changes: dict[str, str],
) -> Row[Any]:
    """Apply the submitted ``name`` and ``primary_currency``. The caller passed
    ``require_owner``. Values equal to the stored ones are not changes: nothing is written."""
    if space.archived:
        raise Problem(409, "space-archived", "This space is archived")
    # The row lock also serialises this with the first financial record, which sets the lock
    # column on the same row.
    row = session.execute(_LOCK, {"caller": caller, "space_id": space.space_id}).one_or_none()
    if row is None or row.version != version:
        raise stale_version()
    changed = {key: value for key, value in changes.items() if getattr(row, key) != value}
    if not changed:
        return row
    if "primary_currency" in changed and row.currency_locked_at is not None:
        raise Problem(
            409,
            "currency-locked",
            "The currency can no longer be changed",
            "This space already has financial records.",
        )
    updated = session.execute(
        _UPDATE,
        {
            "space_id": space.space_id,
            "caller": caller,
            "name": changed.get("name", row.name),
            "currency": changed.get("primary_currency", row.primary_currency),
        },
    ).rowcount  # type: ignore[attr-defined]
    if updated != 1:  # row-level security hides the row once the ownership has ended
        raise stale_version()
    # A space name is free text and may name a person, so its values are not recorded.
    recorded = "primary_currency" in changed
    audit.record(
        session,
        space_id=space.space_id,
        entity_type="space",
        entity_id=space.space_id,
        action="update",
        actor=caller,
        changed_fields=sorted(changed),
        before={"primary_currency": row.primary_currency} if recorded else None,
        after={"primary_currency": changed["primary_currency"]} if recorded else None,
    )
    return get_space(session, caller, space.space_id)
