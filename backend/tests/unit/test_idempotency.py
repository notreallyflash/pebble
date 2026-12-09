"""Idempotency helpers: canonical hashing, replay results and the savepoint create flow.

There are no application tables in T2, so the create flow runs against controlled fakes: a
savepoint-capable session whose rollback discards the row and audit record written inside it,
and IntegrityErrors carrying a PostgreSQL SQLSTATE and constraint name.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.exc import IntegrityError

from app.errors import Problem
from app.idempotency import (
    IDEMPOTENT_REPLAY_HEADER,
    CanonicalizationError,
    CreateResult,
    ReplayTargetUnavailable,
    canonical_json,
    canonical_request,
    insert_or_replay,
    is_unique_violation_on,
    request_hash,
)

SPACE = UUID("00000000-0000-4000-8000-0000000000aa")
OTHER_SPACE = UUID("00000000-0000-4000-8000-0000000000bb")
KEY_CONSTRAINT = "wallets_created_by_client_request_id_key"
NO_PATH: dict[str, Any] = {}


def h(body: dict[str, Any], path: dict[str, Any] | None = None) -> bytes:
    return request_hash(body, path_params=NO_PATH if path is None else path)


# --------------------------------------------------------- canonical JSON and hashing


def test_canonical_json_is_key_order_independent() -> None:
    a = {"b": 1, "a": {"y": "2", "x": [1, 2]}, "space_id": SPACE}
    b = {"space_id": SPACE, "a": {"x": [1, 2], "y": "2"}, "b": 1}
    assert canonical_json(a) == canonical_json(b)
    assert canonical_json(a) == (
        b'{"a":{"x":[1,2],"y":"2"},"b":1,"space_id":"00000000-0000-4000-8000-0000000000aa"}'
    )


def test_equal_decimals_hash_equal() -> None:
    assert h({"amount": Decimal("10.50")}) == h({"amount": Decimal("10.5")})
    assert h({"amount": Decimal("1E+2")}) == h({"amount": Decimal("100")})
    assert canonical_json({"amount": Decimal("1E+2")}) == b'{"amount":"100"}'


def test_different_payloads_hash_differently() -> None:
    assert h({"amount": Decimal("10.5")}) != h({"amount": Decimal("10.51")})


def test_hash_is_sha256_of_the_canonical_request() -> None:
    body = {"name": "Home budget", "on": date(2026, 12, 7)}
    path = {"space_id": SPACE}
    expected = hashlib.sha256(canonical_json(canonical_request(body, path_params=path))).digest()
    assert h(body, path) == expected
    assert len(expected) == 32
    assert canonical_request(body, path_params=path) == {"body": body, "path": path}


def test_path_parameters_are_part_of_the_hash() -> None:
    body = {"name": "Groceries", "amount": Decimal("12.00")}
    assert h(body, {"space_id": SPACE}) != h(body, {"space_id": OTHER_SPACE})
    assert h(body, {"space_id": SPACE}) == h(body, {"space_id": SPACE})


def test_a_body_field_cannot_impersonate_a_path_parameter() -> None:
    assert h({"space_id": SPACE}) != h({}, {"space_id": SPACE})


def test_path_parameters_must_be_given_explicitly() -> None:
    with pytest.raises(TypeError):
        request_hash({"name": "A"})  # type: ignore[call-arg]


def test_the_idempotency_key_itself_is_never_hashed() -> None:
    with pytest.raises(ValueError, match="client_request_id"):
        h({"client_request_id": str(SPACE), "name": "A"})


@pytest.mark.parametrize(
    "bad",
    [
        {"amount": 10.5},
        {"when": datetime(2026, 12, 7, 12, 0)},  # naive
        {"value": {1, 2}},
        {"value": b"bytes"},
        {"nested": {1: "non-string key"}},
        {"nested": [{"amount": 0.1}]},
    ],
)
def test_canonical_json_rejects_values_without_canonical_form(bad: dict[str, Any]) -> None:
    with pytest.raises(CanonicalizationError):
        canonical_json(bad)


def test_aware_datetime_allowed() -> None:
    assert b"2026-12-07T12:00:00+00:00" in canonical_json(
        {"at": datetime(2026, 12, 7, 12, tzinfo=UTC)}
    )


def test_create_result_status_and_header() -> None:
    assert (CreateResult("r", replayed=False).status_code, CreateResult("r", False).headers) == (
        201,
        {},
    )
    replay = CreateResult("r", replayed=True)
    assert replay.status_code == 200
    assert replay.headers == {IDEMPOTENT_REPLAY_HEADER: "true"}
    assert IDEMPOTENT_REPLAY_HEADER == "Idempotent-Replayed"


# ------------------------------------------------------- PostgreSQL errors (fakes)


class Diagnostic:
    def __init__(self, constraint_name: str | None) -> None:
        self.constraint_name = constraint_name


class FakeDbError(Exception):
    def __init__(self, sqlstate: str, constraint: str | None) -> None:
        super().__init__(f"{sqlstate} on {constraint}")
        self.sqlstate = sqlstate
        self.diag = Diagnostic(constraint)


def integrity_error(sqlstate: str, constraint: str | None) -> IntegrityError:
    return IntegrityError("INSERT INTO app.wallets ...", {}, FakeDbError(sqlstate, constraint))


@pytest.mark.parametrize(
    ("sqlstate", "constraint", "expected"),
    [
        ("23505", KEY_CONSTRAINT, True),
        ("23505", "wallets_space_id_name_key", False),  # another unique constraint
        ("23505", None, False),
        ("23503", KEY_CONSTRAINT, False),  # foreign key, not unique
        ("23514", KEY_CONSTRAINT, False),  # check constraint
    ],
)
def test_only_the_named_unique_constraint_matches(
    sqlstate: str, constraint: str | None, expected: bool
) -> None:
    assert is_unique_violation_on(integrity_error(sqlstate, constraint), KEY_CONSTRAINT) is expected


# ------------------------------------------------------------ the create flow


class FakeSession:
    """Savepoints whose rollback discards everything written inside them."""

    def __init__(self) -> None:
        self.rows: dict[str, tuple[dict[str, Any], bytes]] = {}
        self.audit: list[str] = []
        self.log: list[str] = []

    @contextmanager
    def begin_nested(self) -> Iterator[None]:
        rows, audit = dict(self.rows), list(self.audit)
        self.log.append("savepoint")
        try:
            yield
        except BaseException:
            self.rows, self.audit = rows, audit
            self.log.append("rollback to savepoint")
            raise
        self.log.append("release savepoint")


class Table:
    """A table with UNIQUE (actor, client_request_id) named KEY_CONSTRAINT."""

    def __init__(self, session: FakeSession) -> None:
        self.session = session
        self.inserts = 0

    def create(
        self, key: str, body: dict[str, Any], path: dict[str, Any] | None = None
    ) -> CreateResult[dict[str, Any]]:
        digest = h(body, path)

        def insert() -> dict[str, Any]:
            self.session.audit.append(f"audit:{key}")  # same savepoint as the row
            if key in self.session.rows:
                raise integrity_error("23505", KEY_CONSTRAINT)
            self.inserts += 1
            record = {"id": self.inserts, **body}
            self.session.rows[key] = (record, digest)
            return record

        return insert_or_replay(
            self.session,
            key_constraint=KEY_CONSTRAINT,
            payload_hash=digest,
            insert=insert,
            find_existing=lambda: self.session.rows.get(key),
        )


def test_new_key_creates_with_one_audit_record() -> None:
    session = FakeSession()
    result = Table(session).create("k1", {"name": "A"})
    assert (result.status_code, result.replayed, result.headers) == (201, False, {})
    assert session.audit == ["audit:k1"]
    assert session.log == ["savepoint", "release savepoint"]


def test_same_key_same_request_replays_without_writing_or_auditing() -> None:
    session = FakeSession()
    table = Table(session)
    first = table.create("k1", {"name": "A", "amount": Decimal("5.0")}, {"space_id": SPACE})
    again = table.create("k1", {"amount": Decimal("5"), "name": "A"}, {"space_id": SPACE})
    assert again.status_code == 200
    assert again.headers == {IDEMPOTENT_REPLAY_HEADER: "true"}
    assert again.record == first.record
    assert table.inserts == 1
    assert session.audit == ["audit:k1"]  # the replay wrote no audit record


def test_same_key_different_body_conflicts() -> None:
    table = Table(FakeSession())
    table.create("k1", {"name": "A"})
    with pytest.raises(Problem) as excinfo:
        table.create("k1", {"name": "B"})
    assert (excinfo.value.status, excinfo.value.slug) == (409, "idempotency-key-reuse")
    assert table.inserts == 1


def test_same_key_and_body_for_another_space_conflicts() -> None:
    table = Table(FakeSession())
    table.create("k1", {"name": "A"}, {"space_id": SPACE})
    with pytest.raises(Problem, match="Idempotency key reused"):
        table.create("k1", {"name": "A"}, {"space_id": OTHER_SPACE})


def _race(
    session: FakeSession, stored: tuple[dict[str, Any], bytes] | None, error: IntegrityError
) -> CreateResult[dict[str, Any]]:
    """The row is absent at the first lookup, then a concurrent request's insert wins."""
    lookups = iter([None, stored])

    def insert() -> dict[str, Any]:
        session.audit.append("audit:loser")
        raise error

    return insert_or_replay(
        session,
        key_constraint=KEY_CONSTRAINT,
        payload_hash=h({"name": "A"}),
        insert=insert,
        find_existing=lambda: next(lookups),
    )


def test_lost_race_on_the_key_replays_and_leaves_no_audit_record() -> None:
    session = FakeSession()
    winner = ({"id": 1, "name": "A"}, h({"name": "A"}))
    result = _race(session, winner, integrity_error("23505", KEY_CONSTRAINT))
    assert result.replayed
    assert result.record == winner[0]
    assert session.audit == []  # rolled back with the savepoint
    assert session.log == ["savepoint", "rollback to savepoint"]


def test_lost_race_with_a_different_request_conflicts() -> None:
    session = FakeSession()
    with pytest.raises(Problem, match="Idempotency key reused"):
        _race(session, ({"id": 1}, h({"name": "other"})), integrity_error("23505", KEY_CONSTRAINT))
    assert session.audit == []


@pytest.mark.parametrize(
    ("sqlstate", "constraint"),
    [
        ("23505", "invitations_one_pending_per_email"),  # natural key -> invitation-pending
        ("23505", "budgets_space_id_key"),  # natural key -> already-exists
        ("23503", "wallets_space_id_fkey"),
    ],
)
def test_other_integrity_errors_propagate_unchanged(sqlstate: str, constraint: str) -> None:
    session = FakeSession()
    error = integrity_error(sqlstate, constraint)
    with pytest.raises(IntegrityError) as excinfo:
        _race(session, None, error)
    assert excinfo.value is error
    assert session.audit == []


def test_unreadable_original_is_an_explicit_open_decision_not_a_guess() -> None:
    """Membership-loss replay: the response is a pending product decision (not T2)."""
    session = FakeSession()
    with pytest.raises(ReplayTargetUnavailable):
        _race(session, None, integrity_error("23505", KEY_CONSTRAINT))
    assert session.audit == []


def test_a_key_constraint_name_is_required() -> None:
    with pytest.raises(ValueError, match="key_constraint"):
        insert_or_replay(
            FakeSession(),
            key_constraint="",
            payload_hash=h({}),
            insert=dict,
            find_existing=lambda: None,
        )


class SavepointOnlySession:
    """Fails the test if the helper uses the session for anything but a savepoint."""

    def __init__(self) -> None:
        self.inner = FakeSession()

    def begin_nested(self) -> Any:
        return self.inner.begin_nested()

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"insert_or_replay must not use session.{name}")


def test_the_helper_touches_the_session_only_through_a_savepoint() -> None:
    session = SavepointOnlySession()
    result = insert_or_replay(
        session,
        key_constraint=KEY_CONSTRAINT,
        payload_hash=h({"name": "A"}),
        insert=lambda: {"id": 1},
        find_existing=lambda: None,
    )
    assert result.status_code == 201
    assert session.inner.log == ["savepoint", "release savepoint"]


@pytest.mark.parametrize(
    "failure",
    [RuntimeError("flush failed"), Problem(404, "not-found", "Not found")],
    ids=["unexpected-error", "authorisation-problem-inside-insert"],
)
def test_any_failure_inside_the_insert_rolls_back_the_savepoint_and_propagates(
    failure: Exception,
) -> None:
    session = FakeSession()

    def insert() -> dict[str, Any]:
        session.rows["k1"] = ({"id": 1}, h({"name": "A"}))
        session.audit.append("audit:k1")
        raise failure

    with pytest.raises(type(failure)) as excinfo:
        insert_or_replay(
            session,
            key_constraint=KEY_CONSTRAINT,
            payload_hash=h({"name": "A"}),
            insert=insert,
            find_existing=lambda: None,
        )
    assert excinfo.value is failure
    assert session.rows == {}  # no partial row
    assert session.audit == []  # no partial audit record
    assert session.log == ["savepoint", "rollback to savepoint"]


def test_find_existing_is_consulted_before_any_write() -> None:
    order: list[str] = []

    def insert() -> dict[str, Any]:
        order.append("insert")
        return {"id": 1}

    def find_existing() -> tuple[dict[str, Any], bytes] | None:
        order.append("find")
        return None

    insert_or_replay(
        FakeSession(),
        key_constraint=KEY_CONSTRAINT,
        payload_hash=h({}),
        insert=insert,
        find_existing=find_existing,
    )
    assert order == ["find", "insert"]
