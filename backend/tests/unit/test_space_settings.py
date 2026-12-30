"""Renaming a space and changing its currency: request body and backend decisions.

No database: a stand-in session answers the service's own statements. Row-level security, the
currency trigger and the real SQL are tested in ``tests/database/test_space_isolation.py`` and
``tests/integration/test_spaces_api.py``.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.spaces import SpaceUpdate
from app.errors import Problem
from app.spaces import access, audit, spaces


def test_only_the_submitted_fields_are_changes() -> None:
    body = SpaceUpdate.model_validate({"version": 3, "name": "  Home "})
    assert body.model_dump(exclude_unset=True) == {"version": 3, "name": "Home"}


@pytest.mark.parametrize(
    "body",
    [
        {"version": 1},
        {"name": "Home"},
        {"version": 0, "name": "Home"},
        {"version": 1, "name": None},
        {"version": 1, "name": "  "},
        {"version": 1, "name": "Home", "primary_currency": None},
        {"version": 1, "primary_currency": "XXX"},
        {"version": 1, "primary_currency": "eur"},
        {"version": 1, "name": "Home", "currency_locked_at": None},
        {"version": 1, "name": "Home", "type": "personal"},
    ],
)
def test_invalid_changes_are_refused(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SpaceUpdate.model_validate(body)


def test_the_contract_offers_no_null_fields() -> None:
    document = json.loads((Path(__file__).parents[2] / "openapi.json").read_bytes())
    properties = document["components"]["schemas"]["SpaceUpdate"]["properties"]
    assert {name: value["type"] for name, value in properties.items()} == {
        "version": "integer",
        "name": "string",
        "primary_currency": "string",
    }


# ----------------------------------------------------------------- backend decisions

CALLER, SPACE = uuid.uuid4(), uuid.uuid4()


class FakeSession:
    """One space (version 4, "Home", EUR) and the caller's membership in it."""

    def __init__(
        self, role: str | None = "owner", *, locked: bool = False, archived: bool = False
    ) -> None:
        self.member = role and SimpleNamespace(
            id=SPACE, type="family", role=role, archived=archived
        )
        self.space = SimpleNamespace(
            name="Home",
            primary_currency="EUR",
            version=4,
            currency_locked_at=datetime.now(UTC) if locked else None,
        )
        self.updated_rows = 1
        self.writes: list[tuple[str, dict[str, Any]]] = []

    def execute(self, statement: object, values: dict[str, Any]) -> Any:
        if statement is access._ACCESS:
            return SimpleNamespace(one_or_none=lambda: self.member)
        if statement in (spaces._LOCK, spaces._GET):
            return SimpleNamespace(one_or_none=lambda: self.space)
        assert statement in (spaces._UPDATE, audit._INSERT)
        self.writes.append(("update" if statement is spaces._UPDATE else "audit", values))
        return SimpleNamespace(rowcount=self.updated_rows)

    def change(self, changes: dict[str, str], version: int = 4) -> None:
        """What the route does after validating the body."""
        session = cast(Session, self)
        space = access.require_owner(session, CALLER, SPACE)
        spaces.update_space(session, CALLER, space, version=version, changes=changes)

    def refused(self, changes: dict[str, str], version: int = 4) -> tuple[int, str]:
        with pytest.raises(Problem) as caught:
            self.change(changes, version)
        assert self.writes == []
        return caught.value.status, caught.value.slug


CHANGES: list[dict[str, str]] = [{"name": "New"}, {"primary_currency": "SEK"}]


@pytest.mark.parametrize("changes", CHANGES)
def test_only_the_owner_passes(changes: dict[str, str]) -> None:
    assert FakeSession("member").refused(changes) == (403, "owner-required")
    assert FakeSession(None).refused(changes) == (404, "not-found")
    assert FakeSession(archived=True).refused(changes) == (409, "space-archived")
    assert FakeSession().refused(changes, version=3) == (409, "stale-version")


def test_an_owner_change_is_written_and_audited_without_the_name() -> None:
    session = FakeSession()
    session.change({"name": "New", "primary_currency": "SEK"})
    (first, update), (second, entry) = session.writes
    assert (first, second) == ("update", "audit")
    assert (update["name"], update["currency"], update["caller"]) == ("New", "SEK", CALLER)
    assert (entry["action"], entry["actor"]) == ("update", CALLER)
    assert entry["changed_fields"] == ["name", "primary_currency"]
    assert (json.loads(entry["before"]), json.loads(entry["after"])) == (
        {"primary_currency": "EUR"},
        {"primary_currency": "SEK"},
    )


def test_a_locked_currency_is_refused_but_the_name_still_changes() -> None:
    locked = FakeSession(locked=True)
    assert locked.refused({"primary_currency": "SEK"}) == (409, "currency-locked")
    assert locked.refused({"name": "New", "primary_currency": "SEK"}) == (409, "currency-locked")
    locked.change({"name": "New", "primary_currency": "EUR"})  # the stored currency is not a change
    assert locked.writes[0][1]["currency"] == "EUR"
    assert locked.writes[1][1]["changed_fields"] == ["name"]


def test_submitting_the_stored_values_writes_nothing() -> None:
    session = FakeSession()
    session.change({"name": "Home", "primary_currency": "EUR"})
    assert session.writes == []


def test_an_update_the_database_refuses_is_neither_reported_nor_audited() -> None:
    """The ownership ended after the check: row-level security updates no row."""
    session = FakeSession()
    session.updated_rows = 0
    with pytest.raises(Problem) as caught:
        session.change({"name": "New"})
    assert caught.value.slug == "stale-version"
    assert [name for name, _values in session.writes] == ["update"]
