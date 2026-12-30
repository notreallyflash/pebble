"""The caller's own profile. It is created with the account (``app.auth.registration``)."""

from __future__ import annotations

import uuid
from typing import Any, Final

from sqlalchemy import Row, text
from sqlalchemy.orm import Session

from app.errors import Problem

_COLUMNS: Final = "id, display_name, preferred_display_currency, version"

_SELECT: Final = text(f"SELECT {_COLUMNS} FROM app.profiles WHERE id = :id")  # noqa: S608

_UPDATE: Final = text(
    f"""
    UPDATE app.profiles SET
        display_name = CASE WHEN :set_name THEN :name ELSE display_name END,
        preferred_display_currency =
            CASE WHEN :set_currency THEN :currency ELSE preferred_display_currency END,
        version = version + 1, updated_at = pg_catalog.now()
    WHERE id = :id AND version = :version
    RETURNING {_COLUMNS}
    """  # noqa: S608 - fixed column list
)


def get_profile(session: Session, caller: uuid.UUID) -> Row[Any]:
    return session.execute(_SELECT, {"id": caller}).one()


def update_profile(
    session: Session, caller: uuid.UUID, *, version: int, changes: dict[str, str | None]
) -> Row[Any]:
    """Apply only the submitted fields; ``409 stale-version`` if ``version`` is not current."""
    row = session.execute(
        _UPDATE,
        {
            "id": caller,
            "version": version,
            "set_name": "display_name" in changes,
            "name": changes.get("display_name"),
            "set_currency": "preferred_display_currency" in changes,
            "currency": changes.get("preferred_display_currency"),
        },
    ).one_or_none()
    if row is None:
        raise Problem(
            409,
            "stale-version",
            "Changed since you loaded it",
            "Fetch the current version and try again.",
        )
    return row
