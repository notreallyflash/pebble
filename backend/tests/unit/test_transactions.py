"""Income and expense transactions: request bodies, responses and backend decisions.

No database: a stand-in session answers the service's own statements and records their
order. The locks, the triggers, row-level security, receipts, balances and the races are
tested against PostgreSQL in ``tests/database/test_finance_isolation.py`` and
``tests/integration/test_transactions_api.py``.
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

from app.api.transactions import TransactionRequest, _created, _recent
from app.errors import Problem
from app.finance import currency, transactions
from app.spaces import access, audit

CALLER, SPACE, WALLET, CATEGORY = (uuid.uuid4() for _ in range(4))
OPENED, LIMIT = date(2026, 12, 1), date(2027, 1, 3)
REQUEST: dict[str, Any] = {
    "client_request_id": str(uuid.uuid4()),
    "type": "expense",
    "amount": "12.50",
    "category_id": str(CATEGORY),
    "wallet_id": str(WALLET),
    "occurred_on": "2026-12-24",
    "expected_primary_currency": "EUR",
}

# ------------------------------------------------------------------ request bodies


def test_a_transaction_request_is_parsed_without_floats() -> None:
    body = TransactionRequest.model_validate({**REQUEST, "note": "  Market  "})
    assert (body.type, body.amount, body.occurred_on, body.note) == (
        "expense",
        Decimal("12.50"),
        date(2026, 12, 24),
        "Market",
    )
    assert isinstance(body.amount, Decimal)
    assert TransactionRequest.model_validate(REQUEST).note is None
    for blank in ("", "   ", None):
        assert TransactionRequest.model_validate({**REQUEST, "note": blank}).note is None


@pytest.mark.parametrize(
    "change",
    [
        {"type": "transfer"},
        {"type": "contribution"},
        {"type": None},
        {"amount": "0"},
        {"amount": "0.00"},
        {"amount": "-5"},
        {"amount": 12.5},
        {"amount": 12},
        {"amount": "1e3"},
        {"amount": "0.00001"},
        {"amount": "1000000000000000"},
        {"amount": None},
        {"occurred_on": "yesterday"},
        {"occurred_on": "2026-12-24T10:00:00Z"},
        {"occurred_on": None},
        {"wallet_id": None},
        {"wallet_id": "everyday"},
        {"category_id": None},
        {"expected_primary_currency": None},
        {"expected_primary_currency": "eur"},
        {"note": "x" * 501},
        {"note": "two\nlines"},
        {"client_request_id": "1"},
        # No payer, no funding source, no balance and no author from the client (C2, C22).
        {"paid_by": str(uuid.uuid4())},
        {"funding_source": "personal"},
        {"created_by": str(uuid.uuid4())},
        {"wallet_balance": "5"},
        {"currency": "EUR"},
    ],
)
def test_invalid_transaction_requests_are_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        TransactionRequest.model_validate({**REQUEST, **change})


@pytest.mark.parametrize(
    "missing", ["type", "amount", "category_id", "wallet_id", "occurred_on",
                "expected_primary_currency", "client_request_id"],
)  # fmt: skip
def test_every_field_but_the_note_is_required(missing: str) -> None:
    body = {key: value for key, value in REQUEST.items() if key != missing}
    with pytest.raises(ValidationError) as caught:
        TransactionRequest.model_validate(body)
    assert [error["loc"] for error in caught.value.errors()] == [(missing,)]


def test_the_contract_names_the_four_parts_and_sends_amounts_as_decimal_strings() -> None:
    document = json.loads((Path(__file__).parents[2] / "openapi.json").read_bytes())
    schemas = document["components"]["schemas"]
    created = schemas["TransactionCreated"]
    assert set(created["required"]) == {"transaction", "wallet_balance", "currency", "warnings"}
    for schema, field in (
        ("TransactionRequest", "amount"),
        ("TransactionView", "amount"),
        ("TransactionCreated", "wallet_balance"),
        ("RecentTransaction", "amount"),
    ):
        described = schemas[schema]["properties"][field]
        assert (described["type"], described["format"]) == ("string", "decimal"), (schema, field)
    # The created transaction refers to its wallet and category by ID only.
    assert set(schemas["TransactionView"]["properties"]) == {
        "id", "space_id", "type", "amount", "occurred_on", "wallet_id", "category_id", "note",
        "created_by", "created_at",
    }  # fmt: skip
    assert "balance" not in json.dumps(schemas["TransactionView"])
    assert "expected_primary_currency" in schemas["TransactionRequest"]["required"]
    operations = document["paths"]["/v1/spaces/{space_id}/transactions"]
    assert set(operations) == {"get", "post"}  # nothing edits or deletes (C30)
    responses = operations["post"]["responses"]
    assert {"200", "201", "409", "422", "default"} <= set(responses)
    declared = responses["409"]["description"] + responses["422"]["description"]
    for slug in (
        "currency-changed", "before-opening-date", "future-date", "idempotency-key-reuse",
        "space-archived", "category-archived", "category-type-mismatch", "unknown-wallet",
        "unknown-category",
    ):  # fmt: skip
        assert f"urn:pebble:problem:{slug}`" in declared, slug
    limit = next(p for p in operations["get"]["parameters"] if p["name"] == "limit")["schema"]
    assert (limit["default"], limit["minimum"], limit["maximum"]) == (30, 1, 100)


# ----------------------------------------------------------------------- responses


def _stored(**changes: Any) -> Any:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "space_id": SPACE,
        "type": "expense",
        "amount": Decimal("12.5000"),
        "occurred_on": date(2026, 12, 24),
        "wallet_id": WALLET,
        "category_id": CATEGORY,
        "note": None,
        "created_by": CALLER,
        "created_at": datetime.now(UTC),
        "currency": "EUR",
        "client_request_hash": b"h" * 32,
        "wallet_balance": Decimal("-2.5000"),
        "warnings": ["negative_balance"],
        "has_receipt": True,
    }
    return SimpleNamespace(**{**values, **changes})


def test_the_response_carries_the_receipts_balance_and_warnings() -> None:
    shown = json.loads(_created(_stored()).model_dump_json())
    assert set(shown) == {"transaction", "wallet_balance", "currency", "warnings"}
    assert (shown["wallet_balance"], shown["currency"], shown["warnings"]) == (
        "-2.5",
        "EUR",
        ["negative_balance"],
    )
    assert (shown["transaction"]["amount"], shown["transaction"]["occurred_on"]) == (
        "12.5",
        "2026-12-24",
    )
    plain = _created(_stored(wallet_balance=Decimal("0.0000"), warnings=[]))
    assert json.loads(plain.model_dump_json())["warnings"] == []


def test_a_recent_transaction_shows_todays_labels() -> None:
    row = _stored(
        category_name="Groceries", category_icon_key="basket", category_archived=True,
        wallet_name="Everyday",
    )  # fmt: skip
    shown = json.loads(_recent(row).model_dump_json())
    assert (shown["category_name"], shown["category_archived"], shown["wallet_name"]) == (
        "Groceries",
        True,
        "Everyday",
    )
    assert "wallet_balance" not in shown


# ----------------------------------------------------------------- backend decisions


class FakeSession:
    """One space with one wallet and one category; at most one stored transaction."""

    def __init__(
        self,
        role: str | None = "member",
        *,
        currency: str | None = "EUR",
        archived: bool = False,
        category: Any = ("expense", False),
        opening_date: date | None = OPENED,
        opening_balance: str = "0",
    ) -> None:
        self.member = role and SimpleNamespace(
            id=SPACE, type="family", role=role, archived=archived
        )
        self.currency = currency
        self.category = category and SimpleNamespace(kind=category[0], archived=category[1])
        self.opening_date = opening_date
        self.balance = Decimal(opening_balance)
        self.by_key: list[Any] = []  # answers to successive key lookups; the last one repeats
        self.lookups = 0
        self.stored: Any = None
        self.statements: list[object] = []
        self.writes: list[tuple[str, dict[str, Any]]] = []
        self.savepoints = 0
        self.key = uuid.uuid4()

    def begin_nested(self) -> Any:
        self.savepoints += 1
        self.statements.append("savepoint")
        return nullcontext()

    def execute(self, statement: object, values: dict[str, Any]) -> Any:
        self.statements.append(statement)
        if statement is access._ACCESS:
            return SimpleNamespace(one_or_none=lambda: self.member)
        if statement is currency._GATE:
            return SimpleNamespace(scalar_one=lambda: self.currency)
        if statement is transactions._LOCK_KEY:
            # The creator and the key only: the same lock wherever the request is sent.
            assert values == {"name": transactions.request_key_lock_name(CALLER, self.key)}
            return SimpleNamespace()
        if statement is transactions._GET_BY_KEY:
            assert set(values) == {"caller", "key"}  # never narrowed to the space (C53)
            answer = self.by_key[min(self.lookups, len(self.by_key) - 1)] if self.by_key else None
            self.lookups += 1
            return SimpleNamespace(one_or_none=lambda: answer)
        if statement is transactions._LOCK_WALLET:
            assert values["space_id"] == SPACE
            return SimpleNamespace(scalar_one=lambda: self.opening_date)
        if statement is transactions._CATEGORY:
            return SimpleNamespace(one_or_none=lambda: self.category)
        if statement is transactions._BALANCE:
            return SimpleNamespace(scalar_one=lambda: self.balance)
        if statement is transactions._GET_CREATED:
            return SimpleNamespace(one=lambda: self.stored)
        names = {
            transactions._INSERT: "insert",
            transactions._INSERT_RECEIPT: "receipt",
            audit._INSERT: "audit",
        }
        name = names[cast(Any, statement)]
        self.writes.append((name, values))
        if name == "insert":
            sign = 1 if values["type"] == "income" else -1
            self.balance += sign * values["amount"]
            self.stored = _stored(
                id=values["id"], type=values["type"], amount=values["amount"],
                occurred_on=values["occurred_on"], note=values["note"],
                client_request_hash=values["hash"],
            )  # fmt: skip
        if name == "receipt":
            self.stored.wallet_balance = values["wallet_balance"]
            self.stored.warnings = values["warnings"]
        return SimpleNamespace(rowcount=1)

    def create(self, key: uuid.UUID | None = None, **changes: Any) -> Any:
        """What the route does after validating the body."""
        session = cast(Session, self)
        space = access.require_member(session, CALLER, SPACE)
        request: dict[str, Any] = {
            "transaction_type": "expense",
            "amount": Decimal("12.50"),
            "category_id": CATEGORY,
            "wallet_id": WALLET,
            "occurred_on": date(2026, 12, 24),
            "note": None,
            "expected_currency": self.currency or "EUR",
            "latest_date": LIMIT,
            **changes,
        }
        self.key = key or uuid.uuid4()
        return transactions.create_transaction(session, CALLER, space, key=self.key, **request)


def _refused(action: Any) -> Problem:
    with pytest.raises(Problem) as caught:
        action()
    return caught.value


def _order(session: FakeSession, *wanted: object) -> list[object]:
    return [statement for statement in session.statements if statement in wanted]


@pytest.mark.parametrize("role", ["owner", "member"])
def test_any_member_creates_and_the_steps_run_in_the_decided_order(role: str) -> None:
    session = FakeSession(role)
    result = session.create(note="Market")
    assert result.status_code == 201
    # C53 and C39: key, key lock and key again, space lock, key again, wallet lock, checks;
    # C56: the savepoint comes after every lock and holds the three writes.
    assert session.statements[1:] == [
        transactions._GET_BY_KEY,
        transactions._LOCK_KEY,
        transactions._GET_BY_KEY,
        currency._GATE,
        transactions._GET_BY_KEY,
        transactions._LOCK_WALLET,
        transactions._CATEGORY,
        transactions._GET_BY_KEY,
        "savepoint",
        transactions._INSERT,
        audit._INSERT,
        transactions._BALANCE,
        transactions._INSERT_RECEIPT,
        transactions._GET_CREATED,
    ]
    (first, insert), (second, entry), (third, receipt) = session.writes
    assert (first, second, third) == ("insert", "audit", "receipt")
    assert (insert["caller"], insert["space_id"], insert["amount"]) == (
        CALLER,
        SPACE,
        Decimal("12.50"),
    )
    assert (entry["entity_type"], entry["action"], entry["actor"]) == (
        "transaction",
        "create",
        CALLER,
    )
    assert json.loads(entry["after"]) == {
        "type": "expense",
        "amount": "12.5",
        "occurred_on": "2026-12-24",
        "wallet_id": str(WALLET),
        "category_id": str(CATEGORY),
    }
    assert "Market" not in json.dumps({k: str(v) for k, v in entry.items()})  # never the note
    assert (receipt["wallet_balance"], receipt["warnings"]) == (
        Decimal("-12.50"),
        ["negative_balance"],
    )
    assert receipt["transaction_id"] == insert["id"]


def test_the_balance_is_read_after_the_insert_and_a_negative_one_is_a_warning() -> None:
    income = FakeSession(opening_balance="-20", category=("income", False))
    created = income.create(transaction_type="income", amount=Decimal("20")).record
    assert (created.wallet_balance, created.warnings) == (Decimal("0"), [])  # zero is not negative
    short = FakeSession(opening_balance="10")
    created = short.create(amount=Decimal("10.01")).record
    assert (created.wallet_balance, created.warnings) == (Decimal("-0.01"), ["negative_balance"])


def test_a_repeat_answers_from_the_first_lookup_without_any_lock_or_check() -> None:
    first = FakeSession()
    key = uuid.uuid4()
    original = first.create(key).record

    # Everything a first creation checks has changed since; the repeat does not look.
    later = FakeSession(archived=True, currency="SEK", category=("income", True))
    later.opening_date = date(2027, 6, 1)
    later.by_key = [original]
    again = later.create(key, expected_currency="EUR", latest_date=date(2026, 1, 1))
    assert (again.status_code, again.headers) == (200, {"Idempotent-Replayed": "true"})
    assert again.record is original
    assert later.statements[1:] == [transactions._GET_BY_KEY]
    assert later.writes == [] and later.savepoints == 0

    other = FakeSession()
    other.by_key = [original]
    problem = _refused(lambda: other.create(key, amount=Decimal("99")))
    assert (problem.status, problem.slug) == (409, "idempotency-key-reuse")
    assert currency._GATE not in other.statements
    assert transactions._LOCK_KEY not in other.statements
    assert other.writes == []


def test_a_request_that_committed_during_the_wait_is_found_by_the_second_lookup() -> None:
    first = FakeSession()
    key = uuid.uuid4()
    original = first.create(key).record

    # Not there; there once the key lock was granted. The request it waited for may have
    # been sent to any space, so nothing of this space is locked or checked first: every
    # refusal of a first creation would be wrong here.
    waited = FakeSession(archived=True, currency="SEK", category=None, opening_date=None)
    waited.by_key = [None, original]
    again = waited.create(key, expected_currency="EUR")
    assert (again.status_code, again.record) == (200, original)
    assert waited.statements[1:] == [
        transactions._GET_BY_KEY,
        transactions._LOCK_KEY,
        transactions._GET_BY_KEY,
    ]
    assert waited.writes == [] and waited.savepoints == 0

    # The same key with other content, found after the wait: the key's refusal, not this
    # space's.
    other = FakeSession(currency="SEK", opening_date=None)
    other.by_key = [None, original]
    problem = _refused(lambda: other.create(key, amount=Decimal("99"), expected_currency="EUR"))
    assert (problem.status, problem.slug) == (409, "idempotency-key-reuse")
    assert currency._GATE not in other.statements

    # C53, step 4 is kept: a row that appears only after the space lock is still found.
    late = FakeSession()
    late.by_key = [None, None, original]
    again = late.create(key)
    assert (again.status_code, again.record) == (200, original)
    assert late.statements[1:] == [
        transactions._GET_BY_KEY,
        transactions._LOCK_KEY,
        transactions._GET_BY_KEY,
        currency._GATE,
        transactions._GET_BY_KEY,
    ]
    assert late.writes == [] and late.savepoints == 0


def test_the_key_lock_is_the_creators_and_comes_before_the_space_lock() -> None:
    key, other = uuid.uuid4(), uuid.uuid4()
    name = transactions.request_key_lock_name(CALLER, key)
    assert name == f"pebble:transaction-key:{CALLER}:{key}"
    assert str(SPACE) not in name  # the same lock in every space of the creator
    assert name != transactions.request_key_lock_name(CALLER, other)
    assert name != transactions.request_key_lock_name(uuid.uuid4(), key)  # never another user's
    # A transaction-level lock: it ends with the request and needs no session state.
    assert "pg_advisory_xact_lock" in str(transactions._LOCK_KEY)

    session = FakeSession()
    session.create(key)
    assert _order(
        session, transactions._LOCK_KEY, currency._GATE, transactions._LOCK_WALLET, "savepoint"
    ) == [transactions._LOCK_KEY, currency._GATE, transactions._LOCK_WALLET, "savepoint"]


def test_a_transaction_without_a_receipt_is_a_server_error_not_a_rebuilt_answer() -> None:
    session = FakeSession()
    session.by_key = [_stored(has_receipt=False, wallet_balance=None, warnings=None)]
    with pytest.raises(transactions.ReceiptMissing):
        session.create()
    assert transactions._BALANCE not in session.statements
    assert session.writes == []


def test_outsiders_archived_spaces_and_other_currencies_write_nothing() -> None:
    outsider = FakeSession(None)
    assert _refused(outsider.create).slug == "not-found"
    assert transactions._GET_BY_KEY not in outsider.statements  # authorised first (C38)
    assert transactions._LOCK_KEY not in outsider.statements

    archived = FakeSession(archived=True)
    assert (_refused(archived.create).status, _refused(archived.create).slug) == (
        409,
        "space-archived",
    )
    changed = FakeSession(currency="SEK")
    problem = _refused(lambda: changed.create(expected_currency="EUR"))
    assert (problem.status, problem.slug) == (409, "currency-changed")
    assert problem.body()["primary_currency"] == "SEK"
    ended = FakeSession(currency=None)  # the membership ended during the wait for the lock
    assert _refused(ended.create).slug == "not-found"
    for session in (outsider, archived, changed, ended):
        assert session.writes == [] and session.savepoints == 0
        assert transactions._LOCK_WALLET not in session.statements


@pytest.mark.parametrize(
    ("setup", "changes", "status", "slug", "extension"),
    [
        ({"opening_date": None}, {}, 422, "unknown-wallet", None),
        ({}, {"occurred_on": date(2027, 1, 4)}, 422, "future-date",
         ("latest_accepted_date", "2027-01-03")),
        ({}, {"occurred_on": date(2026, 11, 30)}, 409, "before-opening-date",
         ("opening_date", "2026-12-01")),
        ({"category": None}, {}, 422, "unknown-category", None),
        ({"category": ("expense", True)}, {}, 409, "category-archived", None),
        ({"category": ("income", False)}, {}, 422, "category-type-mismatch", None),
        ({"category": ("expense", False)}, {"transaction_type": "income"}, 422,
         "category-type-mismatch", None),
    ],
)  # fmt: skip
def test_a_first_creation_is_refused_after_the_locks_and_writes_nothing(
    setup: dict[str, Any],
    changes: dict[str, Any],
    status: int,
    slug: str,
    extension: tuple[str, str] | None,
) -> None:
    session = FakeSession(**setup)
    problem = _refused(lambda: session.create(**changes))
    assert (problem.status, problem.slug) == (status, slug)
    if extension:
        assert problem.body()[extension[0]] == extension[1]
    assert _order(session, currency._GATE, transactions._LOCK_WALLET) == [
        currency._GATE,
        transactions._LOCK_WALLET,
    ]
    assert session.writes == [] and session.savepoints == 0


def test_the_opening_date_and_the_servers_limit_are_both_accepted() -> None:
    for day in (OPENED, LIMIT):
        session = FakeSession()
        assert session.create(occurred_on=day).status_code == 201
        assert session.writes[0][1]["occurred_on"] == day  # stored as entered


# (currency, accepted, refused): the places a user may enter, never rounded for them.
PRECISION = [
    ("JPY", ["1", "1500", "7.00"], ["0.5", "1500.01"]),
    ("EUR", ["0.01", "250.75", "10.500"], ["0.001", "1.2345"]),
    ("KWD", ["0.001", "5.125", "12.5"], ["0.0001", "1.2345"]),
]


@pytest.mark.parametrize(("code", "accepted", "refused"), PRECISION)
def test_an_amount_has_no_more_decimal_places_than_its_currency(
    code: str, accepted: list[str], refused: list[str]
) -> None:
    for amount in accepted:
        session = FakeSession(currency=code)
        assert session.create(amount=Decimal(amount)).status_code == 201, (code, amount)
        assert session.writes[0][1]["amount"] == Decimal(amount)  # stored as sent
    for amount in refused:
        session = FakeSession(currency=code)
        problem = _refused(lambda session=session, amount=amount: session.create(
            amount=Decimal(amount)))  # fmt: skip
        body = problem.body()
        assert (problem.status, body["type"]) == (422, "urn:pebble:problem:validation-error")
        (error,) = body["errors"]
        assert error["location"] == ["body", "amount"], (code, amount)
        assert code in error["message"] and amount not in error["message"]
        assert session.writes == [] and session.savepoints == 0


def test_the_fingerprint_covers_every_field_and_the_space() -> None:
    def stored_hash(**changes: Any) -> bytes:
        session = FakeSession(category=(changes.get("transaction_type", "expense"), False))
        session.create(**changes)
        return bytes(session.writes[0][1]["hash"])

    base = stored_hash()
    assert base == stored_hash() and len(base) == 32
    assert base == stored_hash(amount=Decimal("12.5"))  # the same amount, written differently
    for changes in (
        {"amount": Decimal("12.51")},
        {"transaction_type": "income"},
        {"occurred_on": date(2026, 12, 25)},
        {"note": "Market"},
        {"wallet_id": uuid.uuid4()},
        {"category_id": uuid.uuid4()},
    ):
        assert stored_hash(**changes) != base, changes
