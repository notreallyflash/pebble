"""Wallets and the currency gate: request bodies, responses and backend decisions.

No database: a stand-in session answers the service's own statements. The gate function, the
triggers, row-level security, the races and the real SQL are tested in
``tests/database/test_wallet_isolation.py`` and ``tests/integration/test_wallets_api.py``.
"""

from __future__ import annotations

import json
import uuid
from contextlib import nullcontext
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.wallets import WalletRequest, WalletUpdate, _total, _view
from app.errors import Problem
from app.finance import currency, wallets
from app.spaces import access, audit

TODAY = datetime.now(UTC).date()
REQUEST: dict[str, Any] = {
    "client_request_id": str(uuid.uuid4()),
    "name": "  Everyday ",
    "opening_balance": "120.50",
    "opening_date": TODAY.isoformat(),
    "expected_primary_currency": "EUR",
}

# ------------------------------------------------------------------ request bodies


def test_a_wallet_request_is_parsed_without_floats() -> None:
    body = WalletRequest.model_validate(REQUEST)
    assert (body.name, body.opening_balance, body.opening_date) == (
        "Everyday",
        Decimal("120.50"),
        TODAY,
    )
    assert isinstance(body.opening_balance, Decimal)


@pytest.mark.parametrize("amount", ["0", "-250.75", "0.01", "999999999999999.99"])
def test_zero_negative_and_large_opening_balances_are_accepted(amount: str) -> None:
    body = WalletRequest.model_validate({**REQUEST, "opening_balance": amount})
    assert body.opening_balance == Decimal(amount)


def test_the_expected_currency_is_required() -> None:
    without = {key: value for key, value in REQUEST.items() if key != "expected_primary_currency"}
    with pytest.raises(ValidationError) as caught:
        WalletRequest.model_validate(without)
    assert [error["loc"] for error in caught.value.errors()] == [("expected_primary_currency",)]


@pytest.mark.parametrize(
    "change",
    [
        {"expected_primary_currency": None},
        {"expected_primary_currency": "eur"},
        {"expected_primary_currency": "XXX"},
        {"opening_balance": 120.5},
        {"opening_balance": 120},
        {"opening_balance": "1e3"},
        {"opening_balance": "0.00001"},
        {"opening_balance": "1000000000000000"},
        {"opening_balance": "NaN"},
        {"opening_balance": None},
        {"opening_date": "yesterday"},
        {"opening_date": None},
        {"name": "   "},
        {"client_request_id": "1"},
        {"balance": "5"},
        {"currency": "EUR"},
    ],
)
def test_invalid_wallet_requests_are_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        WalletRequest.model_validate({**REQUEST, **change})


def test_only_the_submitted_fields_are_changes() -> None:
    body = WalletUpdate.model_validate({"version": 2, "opening_balance": "-5.5"})
    assert body.model_fields_set == {"version", "opening_balance"}
    assert body.opening_balance == Decimal("-5.5")


@pytest.mark.parametrize(
    "body",
    [
        {"version": 1},
        {"name": "Cash"},
        {"version": 0, "name": "Cash"},
        {"version": 1, "name": None},
        {"version": 1, "opening_balance": None},
        {"version": 1, "opening_balance": 5.0},
        {"version": 1, "opening_date": None},
        {"version": 1, "name": "Cash", "balance": "5"},
        {"version": 1, "name": "Cash", "expected_primary_currency": "EUR"},
        {"version": 1, "name": "Cash", "space_id": str(uuid.uuid4())},
    ],
)
def test_invalid_wallet_changes_are_refused(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        WalletUpdate.model_validate(body)


def test_the_contract_sends_amounts_as_decimal_strings_and_stores_no_balance() -> None:
    document = json.loads((Path(__file__).parents[2] / "openapi.json").read_bytes())
    schemas = document["components"]["schemas"]
    for schema, field in (
        ("WalletRequest", "opening_balance"),
        ("WalletUpdate", "opening_balance"),
        ("WalletView", "opening_balance"),
        ("WalletView", "balance"),
        ("WalletList", "total_balance"),
    ):
        described = schemas[schema]["properties"][field]
        assert (described["type"], described["format"]) == ("string", "decimal"), (schema, field)
    assert "expected_primary_currency" in schemas["WalletRequest"]["required"]
    assert "balance" not in schemas["WalletRequest"]["properties"]
    assert "balance" not in schemas["WalletUpdate"]["properties"]
    assert "currency_locked" in schemas["SpaceView"]["required"]


# ----------------------------------------------------------------------- responses


def _row(**changes: Any) -> Any:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "space_id": SPACE,
        "name": "Everyday",
        "opening_balance": Decimal("120.5000"),
        "opening_date": date(2026, 12, 1),
        "balance": Decimal("120.5000"),
        "currency": "EUR",
        "created_by": CALLER,
        "archived": False,
        "version": 1,
        "created_at": datetime.now(UTC),
        "client_request_hash": b"h" * 32,
    }
    return SimpleNamespace(**{**values, **changes})


def test_a_wallet_is_shown_with_its_currency_and_exact_amounts() -> None:
    shown = json.loads(_view(_row()).model_dump_json())
    assert (shown["currency"], shown["opening_balance"], shown["balance"], shown["warnings"]) == (
        "EUR",
        "120.5",
        "120.5",
        [],
    )


def test_a_negative_balance_is_a_warning_not_an_error() -> None:
    shown = json.loads(_view(_row(balance=Decimal("-0.0100"))).model_dump_json())
    assert (shown["balance"], shown["warnings"]) == ("-0.01", ["negative_balance"])
    assert json.loads(_view(_row(balance=Decimal(0))).model_dump_json())["warnings"] == []


def test_the_total_is_an_exact_sum_of_the_wallets_in_use() -> None:
    rows = [
        _row(balance=Decimal("0.1")),
        _row(balance=Decimal("0.2")),
        _row(balance=Decimal("-1000.0001")),
        _row(balance=Decimal("50"), archived=True),
    ]
    assert _total(rows) == Decimal("-999.7001")  # 0.1 + 0.2 is exactly 0.3
    assert _total([]) == Decimal(0)


# ----------------------------------------------------------------- backend decisions

CALLER, OTHER, SPACE = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


class FakeSession:
    """One EUR space, the caller's membership in it, and at most one stored wallet."""

    def __init__(
        self,
        role: str | None = "owner",
        *,
        currency: str | None = "EUR",
        archived: bool = False,
        wallet: Any = None,
        by_key: Any = None,
    ) -> None:
        self.member = role and SimpleNamespace(
            id=SPACE, type="family", role=role, archived=archived
        )
        self.currency = currency
        self.wallet = wallet
        self.by_key = by_key
        self.first_transaction: date | None = None
        self.updated_rows = 1
        self.statements: list[object] = []
        self.writes: list[tuple[str, dict[str, Any]]] = []

    def begin_nested(self) -> Any:
        return nullcontext()

    def execute(self, statement: object, values: dict[str, Any]) -> Any:
        self.statements.append(statement)
        if statement is access._ACCESS:
            return SimpleNamespace(one_or_none=lambda: self.member)
        if statement is currency._GATE:
            assert values == {"space_id": SPACE, "expected": values["expected"]}
            return SimpleNamespace(scalar_one=lambda: self.currency)
        if statement is wallets._GET_BY_KEY:
            return SimpleNamespace(one_or_none=lambda: self.by_key)
        if statement is wallets._GET:
            return SimpleNamespace(one_or_none=lambda: self.wallet)
        if statement is wallets._LOCK_FOR_CHANGE:
            assert values == {"wallet_id": self.wallet.id, "space_id": SPACE}
            return SimpleNamespace()
        if statement is wallets._FIRST_TRANSACTION:
            return SimpleNamespace(scalar_one=lambda: self.first_transaction)
        names = {wallets._INSERT: "insert", wallets._UPDATE: "update", audit._INSERT: "audit"}
        self.writes.append((names[cast(Any, statement)], values))
        if statement is wallets._INSERT:
            self.wallet = _row(id=values["id"], opening_balance=values["opening_balance"])
        return SimpleNamespace(rowcount=self.updated_rows)

    def create(
        self,
        expected: str | None = None,
        amount: str = "0",
        opening_date: date = date(2026, 12, 1),
        latest: date = TODAY,
    ) -> Any:
        """What the route does after validating the body."""
        session = cast(Session, self)
        space = access.require_member(session, CALLER, SPACE)
        return wallets.create_wallet(
            session,
            CALLER,
            space,
            key=uuid.uuid4(),
            name="Everyday",
            opening_balance=Decimal(amount),
            opening_date=opening_date,
            expected_currency=expected or self.currency or "EUR",
            latest_date=latest,
        )

    def change(self, changes: dict[str, Any], version: int = 1, latest: date = TODAY) -> Any:
        session = cast(Session, self)
        space = access.require_member(session, CALLER, SPACE)
        return wallets.update_wallet(
            session,
            CALLER,
            space,
            self.wallet.id,
            version=version,
            changes=changes,
            latest_date=latest,
        )


def _refused(action: Any) -> tuple[int, str]:
    with pytest.raises(Problem) as caught:
        action()
    return caught.value.status, caught.value.slug


@pytest.mark.parametrize("role", ["owner", "member"])
def test_a_member_creates_a_wallet_after_the_gate_and_it_is_audited(role: str) -> None:
    session = FakeSession(role)
    result = session.create(amount="-12.3400")  # trailing zeros are not extra places
    assert result.status_code == 201
    # The gate runs before the insert, and before the idempotency lookup.
    order = [s for s in session.statements if s in (currency._GATE, wallets._INSERT)]
    assert order == [currency._GATE, wallets._INSERT]
    assert session.statements.index(currency._GATE) < session.statements.index(wallets._GET_BY_KEY)
    (first, insert), (second, entry) = session.writes
    assert (first, second) == ("insert", "audit")
    assert (insert["caller"], insert["space_id"]) == (CALLER, SPACE)
    assert insert["opening_balance"] == Decimal("-12.34")
    assert (entry["entity_type"], entry["action"], entry["actor"]) == ("wallet", "create", CALLER)
    assert json.loads(entry["after"]) == {
        "opening_balance": "-12.34",
        "opening_date": "2026-12-01",
    }


def test_another_currency_creates_nothing_and_names_the_current_one() -> None:
    session = FakeSession(currency="SEK")
    with pytest.raises(Problem) as caught:
        session.create(expected="EUR")
    problem = caught.value
    assert (problem.status, problem.slug) == (409, "currency-changed")
    assert problem.body() | {"detail": ""} == {
        "type": "urn:pebble:problem:currency-changed",
        "title": "The currency of this space has changed",
        "status": 409,
        "detail": "",
        "primary_currency": "SEK",
        "expected_primary_currency": "EUR",
    }
    assert session.writes == []
    assert wallets._GET_BY_KEY not in session.statements  # not even a replay is looked up


# (currency, accepted, refused): the places a user may enter, never rounded for them.
PRECISION = [
    ("JPY", ["0", "1500", "-20", "7.00"], ["0.5", "1500.01", "-0.001"]),
    ("EUR", ["0", "0.01", "-250.75", "10.500"], ["0.001", "-0.005", "1.2345"]),
    ("USD", ["19.99", "1000000"], ["19.999"]),
    ("KWD", ["0.001", "-5.125", "12.5"], ["0.0001", "1.2345"]),
]


def _validation_errors(action: Any) -> list[dict[str, Any]]:
    with pytest.raises(Problem) as caught:
        action()
    body = caught.value.body()
    assert (caught.value.status, body["type"], body["title"], body["detail"]) == (
        422,
        "urn:pebble:problem:validation-error",
        "Validation failed",
        "The request is not valid.",
    )
    errors: list[dict[str, Any]] = body["errors"]
    return errors


@pytest.mark.parametrize(("code", "accepted", "refused"), PRECISION)
def test_an_opening_balance_has_no_more_decimal_places_than_its_currency(
    code: str, accepted: list[str], refused: list[str]
) -> None:
    for amount in accepted:
        session = FakeSession(currency=code)
        assert session.create(amount=amount).status_code == 201, (code, amount)
        assert session.writes[0][1]["opening_balance"] == Decimal(amount)  # stored as sent
    for amount in refused:
        session = FakeSession(currency=code)
        (error,) = _validation_errors(
            lambda session=session, amount=amount: session.create(amount=amount)
        )
        assert error["location"] == ["body", "opening_balance"], (code, amount)
        assert code in error["message"]
        assert amount not in error["message"]  # never the submitted value
        # Refused before the space is locked, and nothing is written.
        assert currency._GATE not in session.statements
        assert session.writes == []


@pytest.mark.parametrize(("code", "accepted", "refused"), PRECISION)
def test_a_corrected_opening_balance_follows_the_same_precision(
    code: str, accepted: list[str], refused: list[str]
) -> None:
    for amount in refused:
        session = FakeSession(wallet=_row(currency=code))
        (error,) = _validation_errors(
            lambda session=session, amount=amount: session.change(
                {"opening_balance": Decimal(amount)}
            )
        )
        assert error["location"] == ["body", "opening_balance"]
        assert session.writes == []
    for amount in accepted:
        session = FakeSession(wallet=_row(currency=code, opening_balance=Decimal("99999")))
        session.change({"opening_balance": Decimal(amount)})
        assert session.writes[0][1]["opening_balance"] == Decimal(amount)


def test_the_gate_refuses_outsiders_and_archived_spaces_before_writing() -> None:
    outsider = FakeSession(None)
    assert _refused(outsider.create) == (404, "not-found")
    assert currency._GATE not in outsider.statements
    archived = FakeSession(archived=True)
    assert _refused(archived.create) == (409, "space-archived")
    assert currency._GATE not in archived.statements
    # The membership ended between the check and the lock: the function returns nothing.
    ended = FakeSession(currency=None)
    assert _refused(ended.create) == (404, "not-found")
    assert outsider.writes == archived.writes == ended.writes == []


def test_a_repeated_request_returns_the_wallet_and_writes_nothing() -> None:
    session = FakeSession()
    first = session.create()
    stored_hash = session.writes[0][1]["hash"]
    session.by_key = _row(id=first.record.id, client_request_hash=stored_hash)
    session.writes.clear()
    again = session.create()
    assert (again.status_code, again.headers) == (200, {"Idempotent-Replayed": "true"})
    assert again.record.id == first.record.id
    assert session.writes == []
    session.by_key = _row(client_request_hash=b"x" * 32)  # the key was used for something else
    assert _refused(session.create) == (409, "idempotency-key-reuse")
    assert session.writes == []


def test_the_owner_changes_any_wallet_including_its_opening_balance() -> None:
    session = FakeSession("owner", wallet=_row(created_by=OTHER))
    session.change({"name": "Cash", "opening_balance": Decimal("75"), "opening_date": TODAY})
    (first, update), (second, entry) = session.writes
    assert (first, second) == ("update", "audit")
    assert (update["name"], update["opening_balance"], update["version"]) == (
        "Cash",
        Decimal("75"),
        1,
    )
    assert entry["changed_fields"] == ["name", "opening_balance", "opening_date"]
    assert (json.loads(entry["before"]), json.loads(entry["after"])) == (
        {"opening_balance": "120.5", "opening_date": "2026-12-01"},
        {"opening_balance": "75", "opening_date": TODAY.isoformat()},
    )


def test_a_member_renames_their_own_wallet_and_the_name_is_not_recorded() -> None:
    session = FakeSession("member", wallet=_row(created_by=CALLER))
    session.change({"name": "Cash"})
    (_first, update), (_second, entry) = session.writes
    assert (update["name"], update["opening_balance"]) == ("Cash", Decimal("120.5000"))
    assert (entry["changed_fields"], entry["before"], entry["after"]) == (["name"], None, None)


def test_a_member_cannot_change_an_opening_balance_or_another_members_wallet() -> None:
    own = FakeSession("member", wallet=_row(created_by=CALLER))
    for changes in ({"opening_balance": Decimal("1")}, {"opening_date": date(2026, 11, 1)}):
        assert _refused(lambda changes=changes: own.change(changes)) == (403, "owner-required")
        assert _refused(lambda changes=changes: own.change({"name": "Cash", **changes})) == (
            403,
            "owner-required",
        )
    # Sending the stored opening balance back is not a change.
    own.change({"name": "Cash", "opening_balance": Decimal("120.5")})
    assert [name for name, _values in own.writes] == ["update", "audit"]

    foreign = FakeSession("member", wallet=_row(created_by=OTHER))
    assert _refused(lambda: foreign.change({"name": "Mine"})) == (403, "owner-or-creator-required")
    assert foreign.writes == []


def test_changes_need_access_the_current_version_and_an_active_space() -> None:
    assert _refused(lambda: FakeSession(None, wallet=_row()).change({"name": "x"})) == (
        404,
        "not-found",
    )
    assert _refused(lambda: FakeSession(archived=True, wallet=_row()).change({"name": "x"})) == (
        409,
        "space-archived",
    )
    session = FakeSession(wallet=_row(version=3))
    assert _refused(lambda: session.change({"name": "x"}, version=2)) == (409, "stale-version")
    missing = FakeSession()
    missing.wallet = None
    with pytest.raises(Problem) as caught:
        wallets.get_wallet(
            cast(Session, missing),
            access.require_member(cast(Session, missing), CALLER, SPACE),
            uuid.uuid4(),
        )
    assert caught.value.slug == "not-found"
    assert session.writes == missing.writes == []


def test_submitting_the_stored_values_writes_nothing() -> None:
    session = FakeSession(wallet=_row())
    session.change(
        {"name": "Everyday", "opening_balance": Decimal("120.5"), "opening_date": date(2026, 12, 1)}
    )
    assert session.writes == []


def test_an_update_the_database_refuses_is_neither_reported_nor_audited() -> None:
    session = FakeSession(wallet=_row())
    session.updated_rows = 0
    assert _refused(lambda: session.change({"name": "Cash"})) == (409, "stale-version")
    assert [name for name, _values in session.writes] == ["update"]


# ------------------------------------------------------ opening dates (C9, C10, C32, C49, C55)

OPENED = date(2026, 12, 1)


def test_an_opening_date_after_the_servers_limit_is_refused_before_the_gate() -> None:
    limit = date(2027, 1, 3)
    session = FakeSession()
    assert session.create(opening_date=limit, latest=limit).status_code == 201
    late = FakeSession()
    with pytest.raises(Problem) as caught:
        late.create(opening_date=date(2027, 1, 4), latest=limit)
    assert (caught.value.status, caught.value.slug) == (422, "future-date")
    assert caught.value.body()["latest_accepted_date"] == "2027-01-03"
    assert currency._GATE not in late.statements
    assert late.writes == []

    change = FakeSession(wallet=_row())
    assert _refused(lambda: change.change({"opening_date": date(2027, 1, 4)}, latest=limit)) == (
        422,
        "future-date",
    )
    assert wallets._LOCK_FOR_CHANGE not in change.statements
    assert change.writes == []


def test_an_opening_change_locks_the_wallet_before_it_reads_what_it_checks() -> None:
    session = FakeSession(wallet=_row())
    session.first_transaction = date(2026, 12, 20)
    session.change({"opening_date": date(2026, 12, 10)})
    order = [
        s
        for s in session.statements
        if s in (wallets._LOCK_FOR_CHANGE, wallets._FIRST_TRANSACTION, wallets._UPDATE)
    ]
    assert order == [wallets._LOCK_FOR_CHANGE, wallets._FIRST_TRANSACTION, wallets._UPDATE]
    # The wallet is read again once the lock is held.
    lock = session.statements.index(wallets._LOCK_FOR_CHANGE)
    assert wallets._GET in session.statements[lock:]
    # A rename takes no lock.
    rename = FakeSession(wallet=_row())
    rename.change({"name": "Cash"})
    assert wallets._LOCK_FOR_CHANGE not in rename.statements


def test_an_opening_date_moves_later_only_up_to_the_first_transaction() -> None:
    first = date(2026, 12, 20)
    for new, accepted in ((date(2026, 12, 19), True), (first, True), (date(2026, 12, 21), False)):
        session = FakeSession(wallet=_row())
        session.first_transaction = first
        if accepted:
            session.change({"opening_date": new})  # no balance needed for a later date (C49)
            assert session.writes[0][1]["opening_date"] == new
            continue
        with pytest.raises(Problem) as caught:
            session.change({"opening_date": new})
        assert (caught.value.status, caught.value.slug) == (409, "opening-date-after-transaction")
        assert caught.value.body()["earliest_transaction_date"] == "2026-12-20"
        assert session.writes == []
    # Without transactions any date up to the limit is accepted.
    empty = FakeSession(wallet=_row())
    empty.change({"opening_date": TODAY})
    assert empty.writes[0][1]["opening_date"] == TODAY


def test_an_earlier_opening_date_needs_its_balance_in_the_same_request() -> None:
    earlier = date(2026, 11, 1)
    alone = FakeSession(wallet=_row())
    assert _refused(lambda: alone.change({"opening_date": earlier})) == (
        422,
        "opening-balance-required",
    )
    assert alone.writes == []

    # The stored amount sent again is accepted: it may be the correct one (C10).
    same = FakeSession(wallet=_row())
    same.change({"opening_date": earlier, "opening_balance": Decimal("120.5")})
    (_first, update), (_second, entry) = same.writes
    assert (update["opening_date"], update["opening_balance"]) == (earlier, Decimal("120.5000"))
    assert entry["changed_fields"] == ["opening_date"]
    # The audit entry records the old and new date and balance.
    assert (json.loads(entry["before"]), json.loads(entry["after"])) == (
        {"opening_balance": "120.5", "opening_date": "2026-12-01"},
        {"opening_balance": "120.5", "opening_date": "2026-11-01"},
    )
    assert wallets._FIRST_TRANSACTION not in same.statements  # earlier never strands one

    other = FakeSession(wallet=_row())
    other.change({"opening_date": earlier, "opening_balance": Decimal("80")})
    assert other.writes[0][1]["opening_balance"] == Decimal("80")


def test_a_member_cannot_move_an_opening_date_with_or_without_a_balance() -> None:
    session = FakeSession("member", wallet=_row(created_by=CALLER))
    for changes in (
        {"opening_date": date(2026, 11, 1), "opening_balance": Decimal("120.5")},
        {"opening_date": date(2026, 12, 5)},
    ):
        assert _refused(lambda changes=changes: session.change(changes)) == (403, "owner-required")
    assert wallets._LOCK_FOR_CHANGE not in session.statements
    assert session.writes == []
