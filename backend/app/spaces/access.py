"""Space authorisation, checked by the backend before anything else.

Non-members get ``404`` (the space's existence is not revealed); members without the needed
role get ``403``. The membership must be active: an ended one gives no access.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Final

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.errors import Problem


@dataclass(frozen=True, slots=True)
class SpaceAccess:
    space_id: uuid.UUID
    type: str
    role: str
    archived: bool


_ACCESS: Final = text(
    """
    SELECT s.id, s.type, m.role, s.archived_at IS NOT NULL AS archived
    FROM app.space_members AS m JOIN app.spaces AS s ON s.id = m.space_id
    WHERE m.space_id = :space_id AND m.profile_id = :profile_id AND m.status = 'active'
    """
)


def not_found() -> Problem:
    return Problem(404, "not-found", "Not found")


def stale_version() -> Problem:
    return Problem(
        409,
        "stale-version",
        "Changed since you loaded it",
        "Fetch the current version and try again.",
    )


def require_member(session: Session, caller: uuid.UUID, space_id: uuid.UUID) -> SpaceAccess:
    row = session.execute(_ACCESS, {"space_id": space_id, "profile_id": caller}).one_or_none()
    if row is None:
        raise not_found()
    return SpaceAccess(row.id, row.type, row.role, row.archived)


def require_owner(session: Session, caller: uuid.UUID, space_id: uuid.UUID) -> SpaceAccess:
    access = require_member(session, caller, space_id)
    if access.role != "owner":
        raise Problem(403, "owner-required", "Only the Owner can do this")
    return access
