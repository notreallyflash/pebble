"""The currency gate: what every creation of a monetary object passes first (D2).

The client sends ``expected_primary_currency``, the currency it last displayed. Before
anything is inserted, ``app.lock_space_currency`` locks the space row (``FOR NO KEY UPDATE``,
the lock a currency change takes) and returns the stored currency:

* another currency: ``409 currency-changed``. Nothing is written, and the request transaction
  is rolled back, so the user reviews the amount in the new currency. This also applies once
  the currency is locked, when the client simply displayed something else;
* the same currency: the function has set ``currency_locked_at`` if this is the space's first
  financial record. The lock is part of the request transaction: if the creation fails, the
  space stays unlocked.

The space ``version`` plays no part, so a rename never invalidates a creation.
"""

from __future__ import annotations

from typing import Final

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.errors import Problem
from app.spaces.access import SpaceAccess, not_found

_GATE: Final = text("SELECT app.lock_space_currency(:space_id, :expected)")


def space_archived() -> Problem:
    return Problem(409, "space-archived", "This space is archived")


def currency_changed(current: str, expected: str) -> Problem:
    return Problem(
        409,
        "currency-changed",
        "The currency of this space has changed",
        f"This space now uses {current}. Check the amount and submit it again.",
        extensions={"primary_currency": current, "expected_primary_currency": expected},
    )


def require_expected_currency(session: Session, space: SpaceAccess, expected: str) -> str:
    """Lock the space for a monetary creation and return its currency, or refuse.

    The caller has passed ``require_member``. Call this before inserting anything."""
    if space.archived:
        raise space_archived()
    current: str | None = session.execute(
        _GATE, {"space_id": space.space_id, "expected": expected}
    ).scalar_one()
    if current is None:  # the membership ended, or the space was archived, meanwhile
        raise not_found()
    if current != expected:
        raise currency_changed(current, expected)
    return current
