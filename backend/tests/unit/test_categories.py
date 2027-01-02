"""Categories: the seeded list, request bodies and backend decisions.

No database: a stand-in session answers the service's own statements. Uniqueness, the
last-active rule, row-level security, the order of the list and the races are tested against
PostgreSQL in ``tests/database/test_finance_isolation.py`` and
``tests/integration/test_categories_api.py``.
"""

from __future__ import annotations

import json
import re
import uuid
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.categories import CategoryRename, CategoryRequest, _view
from app.errors import Problem
from app.finance import categories
from app.spaces import access, audit, spaces

BACKEND_DIR = Path(__file__).resolve().parents[2]
CALLER, SPACE = uuid.uuid4(), uuid.uuid4()

# ---------------------------------------------------------------- the seeded list


def test_sixteen_categories_are_seeded_twelve_expense_and_four_income() -> None:
    kinds = [row[0] for row in categories.SEEDED]
    assert (kinds.count("expense"), kinds.count("income"), len(kinds)) == (12, 4, 16)
    for kind in categories.KINDS:
        positions = [row[1] for row in categories.SEEDED if row[0] == kind]
        assert positions == list(range(1, len(positions) + 1))
    assert [row[2] for row in categories.SEEDED if row[1] == 1] == ["Groceries", "Salary or wages"]
    assert [row[2] for row in categories.SEEDED][11::4] == ["Other expenses", "Other income"]


def test_domain_keys_are_distinct_snake_case_and_icon_keys_may_repeat() -> None:
    domain_keys = [row[3] for row in categories.SEEDED]
    icon_keys = [row[4] for row in categories.SEEDED]
    assert len(set(domain_keys)) == 16
    for key in domain_keys + icon_keys:
        assert re.fullmatch(r"[a-z][a-z_]{0,39}", key), key
    assert (icon_keys.count("gift"), icon_keys.count("dots")) == (2, 2)
    assert categories.GENERIC_ICON not in icon_keys
    # Active names differ within a kind whatever the letter case (C43).
    for kind in categories.KINDS:
        names = [row[2].lower() for row in categories.SEEDED if row[0] == kind]
        assert len(set(names)) == len(names)


def test_the_backfill_revision_holds_the_same_list() -> None:
    directory = ScriptDirectory.from_config(Config(str(BACKEND_DIR / "alembic.ini")))
    revision = directory.get_revision("c7e1a4d95b38")
    assert revision is not None
    assert revision.module.SEEDED == categories.SEEDED
    assert directory.get_heads() == ["c7e1a4d95b38"]


# ------------------------------------------------------------------ request bodies


def test_a_category_request_takes_a_kind_and_a_cleaned_name_only() -> None:
    body = CategoryRequest.model_validate(
        {"client_request_id": str(uuid.uuid4()), "kind": "expense", "name": "  Pets "}
    )
    assert (body.kind, body.name) == ("expense", "Pets")


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "transfer"},
        {"kind": None},
        {"name": "   "},
        {"name": "x" * 101},
        {"name": "two\nlines"},
        {"client_request_id": "1"},
        {"icon_key": "basket"},
        {"domain_key": "pets"},
        {"position": 1},
    ],
)
def test_invalid_category_requests_are_refused(change: dict[str, Any]) -> None:
    valid = {"client_request_id": str(uuid.uuid4()), "kind": "income", "name": "Pets"}
    with pytest.raises(ValidationError):
        CategoryRequest.model_validate({**valid, **change})


@pytest.mark.parametrize(
    "body",
    [
        {"name": "Pets"},
        {"version": 1},
        {"version": 0, "name": "Pets"},
        {"version": 1, "name": None},
        {"version": 1, "name": "Pets", "icon_key": "bag"},
        {"version": 1, "name": "Pets", "domain_key": "pets"},
        {"version": 1, "name": "Pets", "kind": "income"},
        {"version": 1, "name": "Pets", "archived": True},
    ],
)
def test_a_rename_changes_the_name_and_nothing_else(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CategoryRename.model_validate(body)


def test_the_contract_has_no_delete_or_restore_and_no_settable_keys() -> None:
    document = json.loads((BACKEND_DIR / "openapi.json").read_bytes())
    paths = {path: set(item) for path, item in document["paths"].items() if "categor" in path}
    assert paths == {
        "/v1/spaces/{space_id}/categories": {"get", "post"},
        "/v1/spaces/{space_id}/categories/{category_id}": {"patch"},
        "/v1/spaces/{space_id}/categories/{category_id}/archive": {"post"},
    }
    schemas = document["components"]["schemas"]
    assert set(schemas["CategoryRequest"]["properties"]) == {"client_request_id", "kind", "name"}
    assert set(schemas["CategoryRename"]["properties"]) == {"version", "name"}
    assert {"domain_key", "icon_key", "recently_used"} <= set(schemas["CategoryView"]["required"])


# ----------------------------------------------------------------- backend decisions


def _row(**changes: Any) -> Any:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "space_id": SPACE,
        "kind": "expense",
        "name": "Groceries",
        "domain_key": "groceries",
        "icon_key": "basket",
        "position": 1,
        "recently_used": False,
        "archived": False,
        "version": 1,
        "created_at": datetime.now(UTC),
        "client_request_hash": b"h" * 32,
    }
    return SimpleNamespace(**{**values, **changes})


class _DbError(Exception):
    def __init__(self, sqlstate: str, constraint: str) -> None:
        super().__init__(constraint)
        self.sqlstate = sqlstate
        self.diag = SimpleNamespace(constraint_name=constraint)


def _integrity(sqlstate: str, constraint: str) -> IntegrityError:
    return IntegrityError("UPDATE app.categories ...", {}, _DbError(sqlstate, constraint))


class FakeSession:
    """One space, the caller's membership in it and at most one stored category."""

    def __init__(
        self, role: str | None = "owner", *, archived: bool = False, category: Any = None
    ) -> None:
        self.member = role and SimpleNamespace(
            id=SPACE, type="family", role=role, archived=archived
        )
        self.category = category
        self.by_key: Any = None
        self.fails_with: IntegrityError | None = None
        self.updated_rows = 1
        self.statements: list[object] = []
        self.writes: list[tuple[str, Any]] = []

    def begin_nested(self) -> Any:
        return nullcontext()

    def execute(self, statement: object, values: Any) -> Any:
        self.statements.append(statement)
        if statement is access._ACCESS:
            return SimpleNamespace(one_or_none=lambda: self.member)
        if statement is categories._GET_BY_KEY:
            return SimpleNamespace(one_or_none=lambda: self.by_key)
        if statement is categories._GET:
            return SimpleNamespace(one_or_none=lambda: self.category)
        names = {
            categories._SEED: "seed",
            categories._INSERT: "insert",
            categories._RENAME: "rename",
            categories._ARCHIVE: "archive",
            audit._INSERT: "audit",
        }
        name = names[cast(Any, statement)]
        if self.fails_with is not None and name != "audit":
            raise self.fails_with
        self.writes.append((name, values))
        if name == "insert":
            self.category = _row(
                id=values["id"], kind=values["kind"], name=values["name"],
                icon_key=values["icon_key"], domain_key=None, position=None,
            )  # fmt: skip
        return SimpleNamespace(rowcount=self.updated_rows)

    def owner(self) -> Any:
        return access.require_owner(cast(Session, self), CALLER, SPACE)

    def add(self, name: str = "Pets", kind: Any = "expense") -> Any:
        return categories.create_category(
            cast(Session, self), CALLER, self.owner(), key=uuid.uuid4(), kind=kind, name=name
        )

    def rename(self, name: str, version: int = 1) -> Any:
        return categories.rename_category(
            cast(Session, self), CALLER, self.owner(), self.category.id, version=version,
            name=name,
        )  # fmt: skip

    def archive(self) -> Any:
        return categories.archive_category(
            cast(Session, self), CALLER, self.owner(), self.category.id
        )


def _refused(action: Any) -> tuple[int, str]:
    with pytest.raises(Problem) as caught:
        action()
    return caught.value.status, caught.value.slug


def test_seeding_inserts_the_sixteen_rows_for_the_creator_and_nothing_else() -> None:
    session = FakeSession()
    categories.seed(cast(Session, session), CALLER, SPACE)
    ((name, rows),) = session.writes  # one statement; no audit entry, no currency gate
    assert name == "seed"
    assert [
        (r["kind"], r["position"], r["name"], r["domain_key"], r["icon_key"]) for r in rows
    ] == list(categories.SEEDED)
    assert {(r["space_id"], r["caller"]) for r in rows} == {(SPACE, CALLER)}
    assert all("key" not in r and "hash" not in r for r in rows)  # no idempotency columns


def test_both_space_creations_seed_their_categories(monkeypatch: pytest.MonkeyPatch) -> None:
    seeded: list[uuid.UUID] = []
    monkeypatch.setattr(spaces, "_add_owner", lambda *_args: None)
    monkeypatch.setattr(spaces, "get_space", lambda _s, _c, space_id: space_id)
    monkeypatch.setattr(
        categories, "seed", lambda _session, _caller, space_id: seeded.append(space_id)
    )

    class Creating:
        rowcount = 1

        def begin_nested(self) -> Any:
            return nullcontext()

        def execute(self, statement: object, _values: Any) -> Any:
            if statement is spaces._GET_BY_KEY:
                return SimpleNamespace(one_or_none=lambda: None)
            return SimpleNamespace(rowcount=self.rowcount, one=lambda: "personal")

    session = Creating()
    created = spaces.create_family_space(
        cast(Session, session), CALLER, key=uuid.uuid4(), name="Home", currency="EUR"
    )
    assert seeded == [created.record]
    spaces.open_personal_space(cast(Session, session), CALLER, "EUR")
    assert len(seeded) == 2
    # A repeated personal-space request inserts no space and therefore seeds nothing.
    session.rowcount = 0
    assert spaces.open_personal_space(cast(Session, session), CALLER, "EUR").replayed
    assert len(seeded) == 2


def test_the_owner_adds_a_category_with_the_generic_icon_and_no_name_in_the_audit() -> None:
    session = FakeSession()
    result = session.add("Pets", "income")
    assert result.status_code == 201
    (first, insert), (second, entry) = session.writes
    assert (first, second) == ("insert", "audit")
    assert (insert["kind"], insert["name"], insert["icon_key"]) == ("income", "Pets", "generic")
    assert "domain_key" not in insert
    assert (entry["entity_type"], entry["action"], entry["actor"]) == ("category", "create", CALLER)
    assert "Pets" not in json.dumps({k: str(v) for k, v in entry.items()})
    view = _view(result.record)
    assert (view.domain_key, view.icon_key, view.recently_used) == (None, "generic", False)


def test_a_repeated_add_returns_the_category_and_writes_nothing() -> None:
    session = FakeSession()
    first = session.add()
    stored_hash = session.writes[0][1]["hash"]
    session.by_key = _row(id=first.record.id, client_request_hash=stored_hash)
    session.writes.clear()
    again = session.add()
    assert (again.status_code, again.headers) == (200, {"Idempotent-Replayed": "true"})
    assert session.writes == []
    assert _refused(lambda: session.add("Something else")) == (409, "idempotency-key-reuse")


def test_only_the_owner_of_an_active_space_manages_categories() -> None:
    member = FakeSession("member", category=_row())
    outsider = FakeSession(None, category=_row())
    archived = FakeSession(archived=True, category=_row())
    for action in ("add", "archive"):
        assert _refused(getattr(member, action)) == (403, "owner-required")
        assert _refused(getattr(outsider, action)) == (404, "not-found")
        assert _refused(getattr(archived, action)) == (409, "space-archived")
    assert _refused(lambda: member.rename("x")) == (403, "owner-required")
    assert _refused(lambda: outsider.rename("x")) == (404, "not-found")
    assert _refused(lambda: archived.rename("x")) == (409, "space-archived")
    assert member.writes == outsider.writes == archived.writes == []


def test_a_name_the_database_refuses_is_reported_as_taken() -> None:
    session = FakeSession(category=_row())
    session.fails_with = _integrity("23505", categories.NAME_INDEX)
    assert _refused(session.add) == (409, "category-name-taken")
    assert _refused(lambda: session.rename("Transport")) == (409, "category-name-taken")
    # Any other database refusal is not disguised.
    session.fails_with = _integrity("23505", "categories_pkey")
    with pytest.raises(IntegrityError):
        session.add()
    with pytest.raises(IntegrityError):
        session.rename("Transport")
    assert [name for name, _values in session.writes] == []


def test_a_rename_needs_the_current_version_and_keeps_the_keys() -> None:
    session = FakeSession(category=_row(version=3))
    assert _refused(lambda: session.rename("Food", version=2)) == (409, "stale-version")
    session.rename("Food", version=3)
    (first, update), (second, entry) = session.writes
    assert (first, second) == ("rename", "audit")
    assert set(update) == {"category_id", "space_id", "version", "caller", "name"}
    assert (entry["action"], entry["changed_fields"]) == ("update", ["name"])
    assert (entry["before"], entry["after"]) == (None, None)  # a name is never recorded

    same = FakeSession(category=_row())
    same.rename("Groceries")
    assert same.writes == []

    lost = FakeSession(category=_row())
    lost.updated_rows = 0  # renamed or archived by another request meanwhile
    assert _refused(lambda: lost.rename("Food")) == (409, "stale-version")
    assert [name for name, _values in lost.writes] == ["rename"]

    gone = FakeSession(category=_row(archived=True))
    assert _refused(lambda: gone.rename("Food")) == (409, "category-archived")
    missing = FakeSession(category=_row())
    missing_id = missing.category.id
    missing.category = None
    with pytest.raises(Problem) as caught:
        categories.get_category(cast(Session, missing), missing.owner(), missing_id)
    assert caught.value.slug == "not-found"


def test_archiving_is_audited_once_and_repeating_it_writes_nothing() -> None:
    session = FakeSession(category=_row())
    session.archive()
    (first, _update), (second, entry) = session.writes
    assert (first, second) == ("archive", "audit")
    assert (entry["entity_type"], entry["action"]) == ("category", "archive")

    again = FakeSession(category=_row(archived=True))
    assert again.archive().archived is True
    assert again.writes == []

    # Another request archived it between the read and the update: the same success.
    raced = FakeSession(category=_row())
    raced.updated_rows = 0
    raced.archive()
    assert [name for name, _values in raced.writes] == ["archive"]


def test_the_last_active_category_of_a_kind_is_not_archived() -> None:
    session = FakeSession(category=_row())
    session.fails_with = _integrity("23514", categories.LAST_ACTIVE_CONSTRAINT)
    assert _refused(session.archive) == (409, "last-active-category")
    session.fails_with = _integrity("23514", "categories_name_check")
    with pytest.raises(IntegrityError):
        session.archive()
    assert session.writes == []
