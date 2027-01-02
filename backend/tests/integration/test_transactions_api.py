"""Income and expense transactions through the API (M5 slice 2): creation, refusals,
receipts and retries, the locks on two real connections, and the recent transactions."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.auth_support import current_xid, wait_for_lock_wait_on
from tests.finance_support import (
    SetToday,
    archive_space,
    as_member,
    balance,
    insert_transaction_as,
    join,
    lock_request_key,
    space_state,
    stored_hash,
    take_creation_locks,
    wait_until_blocked_by,
    written,
)
from tests.spaces_support import People, Person, assert_problem

LOCK_NOT_AVAILABLE = "55P03"


class Home:
    """Alice's EUR family space with one wallet (opening balance 100 on 2026-12-01)."""

    def __init__(self, people: People, amount: str = "100") -> None:
        self.people = people
        self.alice = people.add("alice")
        self.space_id = self.alice.family("Home", "EUR")
        self.wallet_id = str(self.alice.wallet(self.space_id, "Everyday", amount)["id"])
        self.path = f"/spaces/{self.space_id}/transactions"
        self.groceries = self.alice.category(self.space_id, "groceries")
        self.salary = self.alice.category(self.space_id, "salary")

    def body(self, amount: str = "10", **changes: Any) -> dict[str, Any]:
        kind = changes.pop("kind", "expense")
        category = changes.pop("category_id", self.salary if kind == "income" else self.groceries)
        body = self.alice.transaction_body(self.wallet_id, category, amount, kind=kind)
        return {**body, **changes}

    def written(self) -> tuple[int, int, int]:
        return written(self.people, self.space_id)

    def balance(self) -> str:
        return balance(self.alice, self.space_id, self.wallet_id)

    def member(self, name: str = "bob") -> Person:
        person = self.people.add(name)
        join(self.alice, person, self.space_id)
        return person


# -------------------------------------------------------------------------- creating


def test_a_member_records_an_expense_and_gets_the_four_parts_back(people: People) -> None:
    home = Home(people)
    bob = home.member()
    body = home.body("12.50", note="  Market  ")
    created = bob.post(home.path, body)
    assert created.status_code == 201, created.text
    assert created.headers["Cache-Control"] == "no-store"
    assert "Idempotent-Replayed" not in created.headers
    answer = created.json()
    assert set(answer) == {"transaction", "wallet_balance", "currency", "warnings"}
    assert (answer["wallet_balance"], answer["currency"], answer["warnings"]) == ("87.5", "EUR", [])
    transaction = answer["transaction"]
    assert transaction | {"id": "", "created_at": ""} == {
        "id": "", "created_at": "", "space_id": home.space_id, "type": "expense",
        "amount": "12.5", "occurred_on": "2026-12-15", "wallet_id": home.wallet_id,
        "category_id": home.groceries, "note": "Market", "created_by": str(bob.id),
    }  # fmt: skip

    # The balance in the answer is the one a read returns straight after it.
    assert home.balance() == "87.5" == balance(bob, home.space_id, home.wallet_id)
    assert home.written() == (1, 1, 1)
    ((amount, occurred_on, created_by, note),) = people.rows(
        "SELECT amount, occurred_on, created_by, note FROM app.transactions WHERE id = :id",
        id=transaction["id"],
    )
    assert (str(amount), occurred_on, created_by, note) == (
        "12.5000",
        date(2026, 12, 15),
        bob.id,
        "Market",
    )
    ((entry,),) = people.rows(
        "SELECT to_jsonb(a) FROM app.audit_log AS a WHERE entity_id = :id", id=transaction["id"]
    )
    assert (entry["action"], entry["actor_profile_id"], entry["before"]) == (
        "create",
        str(bob.id),
        None,
    )
    assert entry["after"] == {
        "type": "expense", "amount": "12.5", "occurred_on": "2026-12-15",
        "wallet_id": home.wallet_id, "category_id": home.groceries,
    }  # fmt: skip
    assert "Market" not in str(entry)  # the note is never recorded
    ((stored_balance, warnings),) = people.rows(
        "SELECT wallet_balance, warnings FROM app.transaction_receipts WHERE transaction_id = :id",
        id=transaction["id"],
    )
    assert (str(stored_balance), warnings) == ("87.5000", [])

    # The Member recorded in the Owner's wallet, and still cannot change it.
    renamed = bob.call(
        "PATCH", f"/spaces/{home.space_id}/wallets/{home.wallet_id}", {"version": 1, "name": "x"}
    )
    assert_problem(renamed, 403, "owner-or-creator-required")


def test_income_raises_the_balance_and_a_negative_balance_is_a_warning(people: People) -> None:
    home = Home(people, "10")
    earned = home.alice.post(home.path, home.body("0.1", kind="income"))
    assert (earned.status_code, earned.json()["wallet_balance"]) == (201, "10.1")
    again = home.alice.post(home.path, home.body("0.2", kind="income"))
    assert again.json()["wallet_balance"] == "10.3"  # exactly
    spent = home.alice.post(home.path, home.body("10.3"))
    assert (spent.json()["wallet_balance"], spent.json()["warnings"]) == ("0", [])
    short = home.alice.post(home.path, home.body("0.01"))
    assert short.status_code == 201, short.text
    assert (short.json()["wallet_balance"], short.json()["warnings"]) == (
        "-0.01",
        ["negative_balance"],
    )
    wallet = home.alice.get(f"/spaces/{home.space_id}/wallets/{home.wallet_id}").json()
    assert (wallet["balance"], wallet["warnings"]) == ("-0.01", ["negative_balance"])
    listed = home.alice.get(f"/spaces/{home.space_id}/wallets").json()
    assert listed["total_balance"] == "-0.01"
    assert home.written() == (4, 4, 4)


def test_a_personal_space_records_transactions_the_same_way(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.post("/me/personal-space", {"primary_currency": "EUR"}).json()["id"]
    wallet_id = alice.wallet(space_id, "Cash", "5")["id"]
    assert alice.spend(space_id, wallet_id, "2")["wallet_balance"] == "3"
    assert alice.earn(space_id, wallet_id, "10")["wallet_balance"] == "13"


@pytest.mark.parametrize(
    "change",
    [
        {"amount": "0"},
        {"amount": "-5"},
        {"amount": 5},
        {"amount": "1e2"},
        {"amount": "0.00001"},
        {"type": "transfer"},
        {"type": "contribution"},
        {"occurred_on": "today"},
        {"wallet_id": None},
        {"category_id": "groceries"},
        {"expected_primary_currency": None},
        {"note": "x" * 501},
        {"paid_by": str(uuid.uuid4())},
        {"funding_source": "personal"},
        {"created_by": str(uuid.uuid4())},
        {"client_request_id": "1"},
    ],
)
def test_invalid_transaction_requests_write_nothing(people: People, change: dict[str, Any]) -> None:
    home = Home(people)
    refused = home.alice.post(home.path, {**home.body(), **change})
    assert_problem(refused, 422, "validation-error")
    assert home.written() == (0, 0, 0)
    assert home.balance() == "100"


@pytest.mark.parametrize("missing", ["wallet_id", "expected_primary_currency", "category_id"])
def test_the_wallet_the_category_and_the_expected_currency_are_required(
    people: People, missing: str
) -> None:
    home = Home(people)
    body = {key: value for key, value in home.body().items() if key != missing}
    assert_problem(home.alice.post(home.path, body), 422, "validation-error")
    assert home.written() == (0, 0, 0)


# (currency, at the limit, one place more)
@pytest.mark.parametrize(
    ("currency", "accepted", "refused"),
    [("JPY", "1500", "0.5"), ("EUR", "0.01", "0.001"), ("KWD", "0.001", "0.0001")],
)
def test_an_amount_follows_the_precision_of_the_space_currency(
    people: People, currency: str, accepted: str, refused: str
) -> None:
    alice = people.add("alice")
    space_id = alice.family("Home", currency)
    wallet = alice.post(f"/spaces/{space_id}/wallets", alice.wallet_body(currency=currency))
    assert wallet.status_code == 201, wallet.text
    wallet_id, groceries = wallet.json()["id"], alice.category(space_id, "groceries")
    path = f"/spaces/{space_id}/transactions"

    too_fine = alice.post(
        path, alice.transaction_body(wallet_id, groceries, refused, currency=currency)
    )
    assert_problem(too_fine, 422, "validation-error")
    (error,) = too_fine.json()["errors"]
    assert error["location"] == ["body", "amount"]
    assert currency in error["message"] and refused not in too_fine.text
    assert written(people, space_id) == (0, 0, 0)

    created = alice.post(
        path, alice.transaction_body(wallet_id, groceries, accepted, currency=currency)
    )
    assert created.status_code == 201, created.text
    assert created.json()["transaction"]["amount"] == accepted  # nothing is rounded
    assert created.json()["currency"] == currency
    ((stored,),) = people.rows(
        "SELECT amount::text FROM app.transactions WHERE space_id = :id", id=space_id
    )
    assert stored.rstrip("0").rstrip(".") == accepted


def test_every_refusal_of_a_first_creation_writes_nothing(
    people: People, server_today: SetToday
) -> None:
    home = Home(people)
    alice = home.alice
    holiday_id = alice.family("Holiday", "EUR")
    other_wallet = alice.wallet(holiday_id)["id"]
    other_category = alice.category(holiday_id, "groceries")
    archived = alice.category(home.space_id, "travel")
    assert alice.post(f"/spaces/{home.space_id}/categories/{archived}/archive").status_code == 200
    server_today(date(2027, 1, 3))
    before = people.actions(home.space_id)

    cases: list[tuple[dict[str, Any], int, str, tuple[str, str] | None]] = [
        (home.body(occurred_on="2027-01-04"), 422, "future-date",
         ("latest_accepted_date", "2027-01-03")),
        (home.body(occurred_on="2026-11-30"), 409, "before-opening-date",
         ("opening_date", "2026-12-01")),
        (home.body(expected_primary_currency="SEK"), 409, "currency-changed",
         ("primary_currency", "EUR")),
        (home.body(category_id=archived), 409, "category-archived", None),
        (home.body(category_id=home.salary), 422, "category-type-mismatch", None),
        (home.body(kind="income", category_id=home.groceries), 422, "category-type-mismatch", None),
        (home.body(wallet_id=other_wallet), 422, "unknown-wallet", None),
        (home.body(wallet_id=str(uuid.uuid4())), 422, "unknown-wallet", None),
        (home.body(category_id=other_category), 422, "unknown-category", None),
        (home.body(category_id=str(uuid.uuid4())), 422, "unknown-category", None),
    ]  # fmt: skip
    for body, status, slug, extension in cases:
        refused = alice.post(home.path, body)
        assert_problem(refused, status, slug)
        if extension:
            assert refused.json()[extension[0]] == extension[1], slug
        assert home.written() == (0, 0, 0), slug
    assert people.actions(home.space_id) == before
    assert home.balance() == "100"
    assert written(people, holiday_id) == (0, 0, 0)
    # The refused requests took no part of their keys: each can be sent again, corrected.
    body = cases[0][0]
    assert alice.post(home.path, {**body, "occurred_on": "2027-01-03"}).status_code == 201


def test_the_opening_date_and_the_servers_today_are_the_first_and_last_dates_accepted(
    people: People, server_today: SetToday
) -> None:
    home = Home(people)
    server_today(date(2027, 1, 3))
    for day in ("2026-12-01", "2027-01-03"):
        created = home.alice.post(home.path, home.body("1", occurred_on=day))
        assert created.status_code == 201, created.text
        assert created.json()["transaction"]["occurred_on"] == day  # returned as entered
    stored = people.rows(
        "SELECT occurred_on::text FROM app.transactions WHERE space_id = :id ORDER BY 1",
        id=home.space_id,
    )
    assert [row[0] for row in stored] == ["2026-12-01", "2027-01-03"]
    # The limit moves with the server's calendar.
    assert_problem(
        home.alice.post(home.path, home.body(occurred_on="2027-01-04")), 422, "future-date"
    )
    server_today(date(2027, 1, 4))
    assert home.alice.post(home.path, home.body(occurred_on="2027-01-04")).status_code == 201


def test_an_archived_space_takes_no_new_transaction(people: People) -> None:
    home = Home(people)
    archive_space(people, home.space_id, home.alice)
    assert_problem(home.alice.post(home.path, home.body()), 409, "space-archived")
    assert home.written() == (0, 0, 0)


def test_an_outsider_and_a_former_member_reach_no_transaction(people: People) -> None:
    home = Home(people)
    carol, dave = home.member("carol"), people.add("dave")
    kept = home.body("3")
    first = carol.post(home.path, kept)
    assert first.status_code == 201, first.text
    people.end_membership(home.space_id, carol)
    for outsider in (carol, dave):
        assert_problem(outsider.post(home.path, home.body()), 404, "not-found")
        assert_problem(outsider.get(home.path), 404, "not-found")
    # A repeat by the former member gets 404 and none of the stored data.
    repeated = carol.post(home.path, kept)
    assert_problem(repeated, 404, "not-found")
    assert first.json()["transaction"]["id"] not in repeated.text
    assert "wallet_balance" not in repeated.text
    assert home.written() == (1, 1, 1)
    for method in ("GET", "POST"):
        response = people.stack.client.request(method, f"/v1{home.path}", json={})
        assert response.status_code == 401, (method, response.text)


def test_nothing_edits_or_deletes_a_transaction(people: People) -> None:
    home = Home(people)
    created = home.alice.post(home.path, home.body()).json()["transaction"]
    path = f"{home.path}/{created['id']}"
    for method in ("GET", "PATCH", "PUT", "DELETE"):
        assert home.alice.call(method, path, {"amount": "1"}).status_code in (404, 405), method
    for method in ("PATCH", "PUT", "DELETE"):
        assert home.alice.call(method, home.path, {}).status_code == 405, method
    assert home.written() == (1, 1, 1)
    assert home.balance() == "90"


# --------------------------------------------------------------------------- retries


def test_a_repeated_request_returns_the_first_response_and_writes_nothing(
    people: People,
) -> None:
    home = Home(people)
    body = home.body("30", note="Market")
    first = home.alice.post(home.path, body)
    assert first.status_code == 201, first.text
    again = home.alice.post(home.path, body)
    assert (again.status_code, again.json()) == (200, first.json())
    assert again.headers["Idempotent-Replayed"] == "true"
    assert again.headers["Cache-Control"] == "no-store"
    assert home.written() == (1, 1, 1)
    assert home.balance() == "70"

    # The same amount written differently is the same request.
    assert home.alice.post(home.path, {**body, "amount": "30.00"}).status_code == 200
    for change in (
        {"amount": "31"},
        {"note": "Other"},
        {"occurred_on": "2026-12-16"},
        {"category_id": home.alice.category(home.space_id, "transport")},
        {"type": "income", "category_id": home.salary},
    ):
        assert_problem(home.alice.post(home.path, {**body, **change}), 409, "idempotency-key-reuse")
    without_note = {key: value for key, value in body.items() if key != "note"}
    assert_problem(home.alice.post(home.path, without_note), 409, "idempotency-key-reuse")
    assert home.written() == (1, 1, 1)


def test_a_repeat_returns_the_original_balance_whatever_changed_since(
    people: People, server_today: SetToday
) -> None:
    home = Home(people, "20")
    alice = home.alice
    server_today(date(2027, 1, 3))
    body = home.body("30", occurred_on="2027-01-03")
    first = alice.post(home.path, body)
    assert first.status_code == 201, first.text
    original = first.json()
    assert (original["wallet_balance"], original["warnings"]) == ("-10", ["negative_balance"])

    def repeat() -> None:
        again = alice.post(home.path, body)
        assert (again.status_code, again.json()) == (200, original)
        assert again.headers["Idempotent-Replayed"] == "true"
        assert home.written()[1] == home.written()[0]  # one receipt per transaction, always

    # A later transaction.
    assert alice.post(home.path, home.body("500", kind="income")).status_code == 201
    repeat()
    assert home.balance() == "490"
    # A corrected opening balance.
    wallet_path = f"/spaces/{home.space_id}/wallets/{home.wallet_id}"
    corrected = alice.call("PATCH", wallet_path, {"version": 1, "opening_balance": "1000"})
    assert corrected.status_code == 200, corrected.text
    repeat()
    assert home.balance() == "1470"  # the latest balance comes from a read of the wallet
    # An archived category.
    assert (
        alice.post(f"/spaces/{home.space_id}/categories/{home.groceries}/archive").status_code
        == 200
    )
    assert_problem(alice.post(home.path, home.body()), 409, "category-archived")
    repeat()
    # A calendar on which the original date would be refused (only a test can go back).
    server_today(date(2027, 1, 1))
    repeat()
    # An archived space: a new creation is refused, the repeat still answers.
    archive_space(people, home.space_id, alice)
    assert_problem(alice.post(home.path, home.body(kind="income")), 409, "space-archived")
    repeat()
    assert home.written() == (2, 2, 2)
    ((stored,),) = people.rows(
        "SELECT wallet_balance::text FROM app.transaction_receipts WHERE transaction_id = :id",
        id=original["transaction"]["id"],
    )
    assert stored == "-10.0000"  # the receipt itself never changed


def test_a_transaction_without_a_receipt_is_a_server_error_not_todays_balance(
    people: People,
) -> None:
    home = Home(people)
    body = home.body("30")
    created = home.alice.post(home.path, body).json()
    with people.owner.begin() as connection:
        connection.execute(
            text("DELETE FROM app.transaction_receipts WHERE transaction_id = :id"),
            {"id": created["transaction"]["id"]},
        )
    broken = home.alice.post(home.path, body)
    assert broken.status_code == 500
    assert "wallet_balance" not in broken.text
    assert home.written() == (1, 0, 1)


def test_two_identical_requests_at_once_give_one_transaction_and_one_answer(
    people: People,
) -> None:
    home = Home(people)
    body = home.body("30")
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: home.alice.post(home.path, body), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 201]
    assert responses[0].json() == responses[1].json()
    assert responses[0].json()["wallet_balance"] == "70"
    assert home.written() == (1, 1, 1)
    assert home.balance() == "70"


def test_a_repeat_that_arrives_before_the_first_has_committed_returns_its_answer(
    people: People,
) -> None:
    home = Home(people)
    body = home.body("30")
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            transaction_id = insert_transaction_as(connection, home.alice, home.space_id, body)
            pending = pool.submit(home.alice.post, home.path, body)
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        again = pending.result()
    assert again.status_code == 200, again.text
    assert again.headers["Idempotent-Replayed"] == "true"
    assert (again.json()["transaction"]["id"], again.json()["wallet_balance"]) == (
        transaction_id,
        "70",
    )
    assert home.written()[:2] == (1, 1)
    assert home.balance() == "70"


def test_a_repeat_waiting_for_a_first_attempt_that_is_rolled_back_creates(
    people: People,
) -> None:
    home = Home(people)
    body = home.body("30")
    with ThreadPoolExecutor(1) as pool:
        with people.owner.connect() as connection:
            lost_id = insert_transaction_as(connection, home.alice, home.space_id, body)
            pending = pool.submit(home.alice.post, home.path, body)
            wait_for_lock_wait_on(people.owner, current_xid(connection))
            connection.rollback()
        created = pending.result()
    assert created.status_code == 201, created.text
    assert "Idempotent-Replayed" not in created.headers
    assert created.json()["transaction"]["id"] != lost_id
    assert created.json()["wallet_balance"] == "70"
    assert home.written() == (1, 1, 1)


# ------------------------------------------------- one key, two spaces of one creator


def test_the_same_key_in_another_space_is_refused_and_that_space_stays_unlocked(
    people: People,
) -> None:
    home = Home(people)
    alice = home.alice
    holiday_id = alice.family("Holiday", "EUR")  # no wallet yet: its currency is not locked
    body = home.body("30")
    assert stored_hash(body, home.space_id) != stored_hash(body, holiday_id)
    created = alice.post(home.path, body)
    assert created.status_code == 201, created.text
    before = people.actions(holiday_id)

    refused = alice.post(f"/spaces/{holiday_id}/transactions", body)
    assert_problem(refused, 409, "idempotency-key-reuse")
    assert created.json()["transaction"]["id"] not in refused.text
    assert "wallet_balance" not in refused.text
    assert written(people, holiday_id) == (0, 0, 0)
    assert space_state(people, holiday_id) == ("EUR", False, 1)
    assert people.actions(holiday_id) == before
    assert home.written() == (1, 1, 1)
    # The first space still answers its own repeat.
    again = alice.post(home.path, body)
    assert (again.status_code, again.json()) == (200, created.json())


def _two_spaces(people: People) -> tuple[Home, str, dict[str, Any], dict[str, Any]]:
    """Two spaces of one creator, and one key used for a valid request in each."""
    home = Home(people)
    alice = home.alice
    holiday_id = alice.family("Holiday", "EUR")
    holiday_wallet = alice.wallet(holiday_id, "Trip", "50")["id"]
    first = home.body("30")
    second = alice.transaction_body(holiday_wallet, alice.category(holiday_id, "groceries"), "30")
    second["client_request_id"] = first["client_request_id"]
    return home, holiday_id, first, second


def test_the_same_key_sent_to_two_spaces_at_once_creates_one_transaction(people: People) -> None:
    home, holiday_id, first, second = _two_spaces(people)
    paths = [home.path, f"/spaces/{holiday_id}/transactions"]
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(home.alice.post, paths, [first, second]))
    assert sorted(response.status_code for response in responses) == [201, 409]
    (lost,) = [response for response in responses if response.status_code == 409]
    assert_problem(lost, 409, "idempotency-key-reuse")
    assert "wallet_balance" not in lost.text
    totals = [home.written(), written(people, holiday_id)]
    assert sorted(totals) == [(0, 0, 0), (1, 1, 1)]


def test_a_request_waiting_for_the_same_key_in_another_space_is_refused_when_that_commits(
    people: People,
) -> None:
    """The unique constraint on (creator, key) decides between two spaces, whose locks do
    not wait for each other."""
    home, holiday_id, first, second = _two_spaces(people)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            transaction_id = insert_transaction_as(connection, home.alice, home.space_id, first)
            pending = pool.submit(home.alice.post, f"/spaces/{holiday_id}/transactions", second)
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        refused = pending.result()
    assert_problem(refused, 409, "idempotency-key-reuse")
    assert transaction_id not in refused.text
    assert (home.written()[:2], written(people, holiday_id)) == ((1, 1), (0, 0, 0))
    assert balance(home.alice, holiday_id, second["wallet_id"]) == "50"


def test_a_request_waiting_for_the_same_key_in_another_space_creates_when_that_rolls_back(
    people: People,
) -> None:
    home, holiday_id, first, second = _two_spaces(people)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.connect() as connection:
            insert_transaction_as(connection, home.alice, home.space_id, first)
            pending = pool.submit(home.alice.post, f"/spaces/{holiday_id}/transactions", second)
            wait_for_lock_wait_on(people.owner, current_xid(connection))
            connection.rollback()
        created = pending.result()
    assert created.status_code == 201, created.text
    assert (home.written(), written(people, holiday_id)) == ((0, 0, 0), (1, 1, 1))


# One request, as a client that repeats it to the wrong space would send it: the same key
# and the same body, which names the first space's wallet and category. On its own the
# second space refuses it for a reason of its own. Once the key is in use, by a finished
# request or by one still open, the answer is the key's: 409 idempotency-key-reuse.
#
# (what the second space is, and what it answers while the key is free)
SECOND_SPACES = [
    ("no wallet", 422, "unknown-wallet"),
    ("a wallet of its own", 422, "unknown-wallet"),
    ("another currency", 409, "currency-changed"),
    ("archived", 409, "space-archived"),
]


def _second_space(home: Home, kind: str) -> tuple[str, str]:
    """A second space of the same creator, and the path of its transactions."""
    alice = home.alice
    space_id = alice.family("Holiday", "SEK" if kind == "another currency" else "EUR")
    if kind == "a wallet of its own":
        alice.wallet(space_id, "Trip", "50")
    if kind == "archived":
        archive_space(home.people, space_id, alice)
    return space_id, f"/spaces/{space_id}/transactions"


def _stored(people: People, space_id: str) -> tuple[Any, ...]:
    """Everything a creation could leave in a space: its currency lock and version, its
    transactions and receipts, and its audit entries."""
    return space_state(people, space_id), written(people, space_id), people.actions(space_id)


@pytest.mark.parametrize(("kind", "status", "slug"), SECOND_SPACES)
def test_one_request_sent_to_two_spaces_one_after_the_other(
    people: People, kind: str, status: int, slug: str
) -> None:
    home = Home(people)
    other_id, other_path = _second_space(home, kind)
    body = home.body("30")
    before = _stored(people, other_id)

    # While the key is free the second space gives its own refusal, and takes no key.
    assert_problem(home.alice.post(other_path, body), status, slug)
    assert _stored(people, other_id) == before
    created = home.alice.post(home.path, body)
    assert created.status_code == 201, created.text

    # Once it is used, the key is what is refused.
    refused = home.alice.post(other_path, body)
    assert_problem(refused, 409, "idempotency-key-reuse")
    assert created.json()["transaction"]["id"] not in refused.text
    assert _stored(people, other_id) == before
    assert home.written() == (1, 1, 1)


@pytest.mark.parametrize(("kind", "status", "slug"), SECOND_SPACES)
def test_one_request_sent_to_two_spaces_at_once(
    people: People, kind: str, status: int, slug: str
) -> None:
    home = Home(people)
    other_id, other_path = _second_space(home, kind)
    body = home.body("30")
    before = _stored(people, other_id)
    with ThreadPoolExecutor(2) as pool:
        created, other = pool.map(home.alice.post, [home.path, other_path], [body, body])
    assert created.status_code == 201, created.text
    # Either the second space was answered before the key was in use, or it lost the key.
    # There is no third answer, and whichever it was, nothing was written there.
    answer = (other.status_code, other.json()["type"].rsplit(":", 1)[-1])
    assert answer in {(status, slug), (409, "idempotency-key-reuse")}, other.text
    assert created.json()["transaction"]["id"] not in other.text
    assert _stored(people, other_id) == before
    assert home.written() == (1, 1, 1)


@pytest.mark.parametrize(("kind", "status", "slug"), SECOND_SPACES)
def test_a_request_waits_for_its_key_in_another_space_and_is_refused_when_that_commits(
    people: People, kind: str, status: int, slug: str
) -> None:
    """The first request is still open, so its row is invisible to the second. The second
    must wait for it instead of answering with a refusal of its own space."""
    home = Home(people)
    other_id, other_path = _second_space(home, kind)
    body = home.body("30")
    before = _stored(people, other_id)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            lock_request_key(connection, home.alice, body["client_request_id"])
            transaction_id = insert_transaction_as(connection, home.alice, home.space_id, body)
            pending = pool.submit(home.alice.post, other_path, body)
            wait_until_blocked_by(people.owner, connection, pending)
        refused = pending.result()
    assert_problem(refused, 409, "idempotency-key-reuse")
    assert transaction_id not in refused.text
    assert "wallet_balance" not in refused.text
    # Nothing of the losing request stayed: no transaction, receipt or audit entry, and a
    # currency that was not locked is still not locked.
    assert _stored(people, other_id) == before
    assert home.written()[:2] == (1, 1)


@pytest.mark.parametrize(("kind", "status", "slug"), SECOND_SPACES)
def test_a_request_waits_for_its_key_in_another_space_and_is_judged_alone_when_that_rolls_back(
    people: People, kind: str, status: int, slug: str
) -> None:
    home = Home(people)
    other_id, other_path = _second_space(home, kind)
    body = home.body("30")
    before = _stored(people, other_id)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.connect() as connection:
            lock_request_key(connection, home.alice, body["client_request_id"])
            insert_transaction_as(connection, home.alice, home.space_id, body)
            pending = pool.submit(home.alice.post, other_path, body)
            wait_until_blocked_by(people.owner, connection, pending)
            connection.rollback()
        answered = pending.result()
    # The key was never used, so the second space answers for itself.
    assert_problem(answered, status, slug)
    assert _stored(people, other_id) == before
    assert home.written() == (0, 0, 0)
    # And the key is still free for the space the request was meant for.
    created = home.alice.post(home.path, body)
    assert created.status_code == 201, created.text
    assert "Idempotent-Replayed" not in created.headers


def test_the_key_of_one_creator_never_delays_another_creator(people: People) -> None:
    home = Home(people)
    bob = people.add("bob")
    bob_space = bob.family("Flat", "EUR")
    bob_wallet = str(bob.wallet(bob_space, "Cash", "20")["id"])
    first = home.body("30")
    second = bob.transaction_body(bob_wallet, bob.category(bob_space, "groceries"), "5")
    second["client_request_id"] = first["client_request_id"]
    with people.owner.begin() as connection:
        lock_request_key(connection, home.alice, first["client_request_id"])
        insert_transaction_as(connection, home.alice, home.space_id, first)
        # Answered while the first is still open: a wait would end in a lock timeout.
        created = bob.post(f"/spaces/{bob_space}/transactions", second)
        assert created.status_code == 201, created.text
    assert (home.written()[:2], written(people, bob_space)) == ((1, 1), (1, 1, 1))


# ------------------------------------------------------------- locking (two connections)


def _wallet_path(home: Home) -> str:
    return f"/spaces/{home.space_id}/wallets/{home.wallet_id}"


def _change_wallet_in(connection: Any, home: Home, assignment: str, **values: Any) -> None:
    """What an opening change does, in an open transaction: the lock first (C55)."""
    as_member(connection, home.alice)
    connection.execute(
        text("SELECT id FROM app.wallets WHERE id = :id FOR NO KEY UPDATE"), {"id": home.wallet_id}
    )
    connection.execute(
        text(
            f"UPDATE app.wallets SET {assignment}, updated_by = :by,"  # noqa: S608 - fixed text
            " version = version + 1 WHERE id = :id"
        ),
        {"id": home.wallet_id, "by": home.alice.id, **values},
    )


def test_a_creation_waiting_for_an_opening_date_change_that_excludes_it_is_refused(
    people: People,
) -> None:
    home = Home(people)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            _change_wallet_in(connection, home, "opening_date = :on", on=date(2026, 12, 20))
            pending = pool.submit(home.alice.post, home.path, home.body(occurred_on="2026-12-15"))
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        refused = pending.result()
    assert_problem(refused, 409, "before-opening-date")
    assert refused.json()["opening_date"] == "2026-12-20"
    assert home.written() == (0, 0, 0)


def test_an_opening_date_change_waiting_for_a_creation_it_would_strand_is_refused(
    people: People,
) -> None:
    home = Home(people)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            insert_transaction_as(
                connection, home.alice, home.space_id, home.body(occurred_on="2026-12-15")
            )
            pending = pool.submit(
                home.alice.call, "PATCH", _wallet_path(home),
                {"version": 1, "opening_date": "2026-12-20"},
            )  # fmt: skip
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        refused = pending.result()
    assert_problem(refused, 409, "opening-date-after-transaction")
    assert refused.json()["earliest_transaction_date"] == "2026-12-15"
    wallet = home.alice.get(_wallet_path(home)).json()
    assert (wallet["opening_date"], wallet["version"]) == ("2026-12-01", 1)


def test_a_creation_and_an_opening_date_change_that_do_not_conflict_both_succeed(
    people: People,
) -> None:
    # The change first: the creation waits, and its date is still inside the wallet's life.
    home = Home(people)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            _change_wallet_in(connection, home, "opening_date = :on", on=date(2026, 12, 10))
            pending = pool.submit(home.alice.post, home.path, home.body(occurred_on="2026-12-15"))
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        created = pending.result()
    assert created.status_code == 201, created.text
    assert home.alice.get(_wallet_path(home)).json()["opening_date"] == "2026-12-10"

    # The creation first: the change waits, and the new date is not past the transaction.
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            insert_transaction_as(
                connection, home.alice, home.space_id, home.body(occurred_on="2026-12-14")
            )
            pending = pool.submit(
                home.alice.call, "PATCH", _wallet_path(home),
                {"version": 2, "opening_date": "2026-12-12"},
            )  # fmt: skip
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        changed = pending.result()
    assert changed.status_code == 200, changed.text
    assert changed.json()["opening_date"] == "2026-12-12"
    ((earliest,),) = people.rows(
        "SELECT min(occurred_on)::text FROM app.transactions WHERE wallet_id = :id",
        id=home.wallet_id,
    )
    assert earliest == "2026-12-14"  # no transaction is dated before the opening date


@pytest.mark.parametrize("same_wallet", [True, False])
def test_two_creations_in_one_space_wait_for_each_other(people: People, same_wallet: bool) -> None:
    home = Home(people)
    other_wallet = str(home.alice.wallet(home.space_id, "Savings", "1000")["id"])
    second = home.body("20", wallet_id=home.wallet_id if same_wallet else other_wallet)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            insert_transaction_as(connection, home.alice, home.space_id, home.body("30"))
            pending = pool.submit(home.alice.post, home.path, second)
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        created = pending.result()
    assert created.status_code == 201, created.text
    # Where they share the wallet, the second balance includes the first transaction.
    assert created.json()["wallet_balance"] == ("50" if same_wallet else "980")
    assert home.balance() == ("50" if same_wallet else "70")
    assert home.written()[:2] == (2, 2)


def test_a_creation_waiting_for_a_corrected_opening_balance_reports_the_balance_after_it(
    people: People,
) -> None:
    home = Home(people)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            _change_wallet_in(connection, home, "opening_balance = 500")
            pending = pool.submit(home.alice.post, home.path, home.body("20"))
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        created = pending.result()
    assert (created.status_code, created.json()["wallet_balance"]) == (201, "480")
    assert home.balance() == "480"


def test_a_corrected_opening_balance_waiting_for_a_creation_applies_after_it(
    people: People,
) -> None:
    home = Home(people)
    body = home.body("30")
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            transaction_id = insert_transaction_as(connection, home.alice, home.space_id, body)
            pending = pool.submit(
                home.alice.call, "PATCH", _wallet_path(home),
                {"version": 1, "opening_balance": "500"},
            )  # fmt: skip
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        changed = pending.result()
    assert (changed.status_code, changed.json()["balance"]) == (200, "470")
    # The creation's own answer is the balance before the correction, as its receipt says.
    repeated = home.alice.post(home.path, body)
    assert (repeated.status_code, repeated.json()["wallet_balance"]) == (200, "70")
    assert repeated.json()["transaction"]["id"] == transaction_id
    assert home.balance() == "470"


def test_a_creation_waiting_for_a_rename_of_the_space_succeeds(people: People) -> None:
    home = Home(people)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            connection.execute(
                text(
                    "UPDATE app.spaces SET name = 'Renamed', version = version + 1 WHERE id = :id"
                ),
                {"id": home.space_id},
            )
            pending = pool.submit(home.alice.post, home.path, home.body("30"))
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        created = pending.result()
    assert (created.status_code, created.json()["wallet_balance"]) == (201, "70")
    assert space_state(people, home.space_id) == ("EUR", True, 2)


def test_a_currency_change_waiting_for_a_creation_is_refused(people: People) -> None:
    home = Home(people)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            insert_transaction_as(connection, home.alice, home.space_id, home.body("30"))
            pending = pool.submit(
                home.alice.call, "PATCH", f"/spaces/{home.space_id}",
                {"version": 1, "primary_currency": "SEK"},
            )  # fmt: skip
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        refused = pending.result()
    assert_problem(refused, 409, "currency-locked")
    assert space_state(people, home.space_id) == ("EUR", True, 1)
    assert home.balance() == "70"


def _refused_nowait(people: People, statement: str, **values: Any) -> bool:
    """Whether another connection is refused this row lock right now."""
    with people.owner.connect() as connection:
        try:
            connection.execute(text(statement + " NOWAIT"), values)
        except DBAPIError as error:
            assert getattr(error.orig, "sqlstate", None) == LOCK_NOT_AVAILABLE, error
            return True
        finally:
            connection.rollback()
    return False


def test_a_creation_that_loses_an_idempotency_race_keeps_both_locks(people: People) -> None:
    """C56: the locks are taken outside the savepoint of the insert, so rolling that savepoint
    back (a lost race on the key) does not release them."""
    home = Home(people)
    taken = home.body("30")
    assert home.alice.post(home.path, taken).status_code == 201
    space_lock = "SELECT id FROM app.spaces WHERE id = :id FOR NO KEY UPDATE"
    wallet_lock = "SELECT id FROM app.wallets WHERE id = :id FOR NO KEY UPDATE"
    with people.owner.connect() as connection:
        take_creation_locks(connection, home.alice, home.space_id, taken)
        savepoint = connection.begin_nested()
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO app.transactions (id, space_id, type, amount, occurred_on,"
                    " wallet_id, category_id, created_by, client_request_id,"
                    " client_request_hash)"
                    " VALUES (gen_random_uuid(), :s, 'expense', 30, DATE '2026-12-15', :w, :c,"
                    " :by, :key, :hash)"
                ),
                {
                    "s": home.space_id, "w": home.wallet_id, "c": home.groceries,
                    "by": home.alice.id, "key": taken["client_request_id"], "hash": b"x" * 32,
                },
            )  # fmt: skip
        savepoint.rollback()
        assert _refused_nowait(people, space_lock, id=home.space_id)
        assert _refused_nowait(people, wallet_lock, id=home.wallet_id)
        connection.rollback()
    assert not _refused_nowait(people, space_lock, id=home.space_id)
    assert not _refused_nowait(people, wallet_lock, id=home.wallet_id)

    # Why the order matters: a lock taken inside the savepoint goes with it.
    with people.owner.connect() as connection:
        savepoint = connection.begin_nested()
        take_creation_locks(connection, home.alice, home.space_id, taken)
        assert _refused_nowait(people, wallet_lock, id=home.wallet_id)
        savepoint.rollback()
        assert not _refused_nowait(people, space_lock, id=home.space_id)
        assert not _refused_nowait(people, wallet_lock, id=home.wallet_id)
        connection.rollback()


def test_the_wallet_lock_sees_a_membership_that_ended_during_the_wait(people: People) -> None:
    home = Home(people)
    bob = home.member()

    def lock_as_bob() -> Any:
        with people.owner.begin() as connection:
            as_member(connection, bob)
            return connection.execute(
                text("SELECT app.lock_wallet_for_record(:s, :w)"),
                {"s": home.space_id, "w": home.wallet_id},
            ).scalar_one()

    assert lock_as_bob() == date(2026, 12, 1)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            connection.execute(
                text("SELECT id FROM app.wallets WHERE id = :id FOR UPDATE"),
                {"id": home.wallet_id},
            )
            connection.execute(
                text(
                    "UPDATE app.space_members SET status = 'removed', ended_at = now()"
                    " WHERE space_id = :s AND profile_id = :p"
                ),
                {"s": home.space_id, "p": bob.id},
            )
            pending = pool.submit(lock_as_bob)
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        assert pending.result() is None  # a member when it started, not when it got the lock
    assert_problem(bob.post(home.path, home.body()), 404, "not-found")


# ---------------------------------------------------------------- recent transactions


def test_recent_transactions_are_ordered_by_date_then_by_when_they_were_recorded(
    people: People,
) -> None:
    home = Home(people)
    alice, bob = home.alice, home.member()
    assert alice.get(home.path).json() == {"currency": "EUR", "transactions": []}
    recorded = [
        alice.post(home.path, home.body("1", occurred_on="2026-12-10")),
        bob.post(home.path, home.body("2", occurred_on="2026-12-20", note="Market")),
        alice.post(home.path, home.body("3", occurred_on="2026-12-10")),
        alice.post(home.path, home.body("4", kind="income", occurred_on="2026-12-15")),
    ]
    assert [response.status_code for response in recorded] == [201] * 4
    listed = alice.get(home.path)
    assert listed.status_code == 200, listed.text
    assert listed.headers["Cache-Control"] == "no-store"
    answer = listed.json()
    assert answer["currency"] == "EUR"
    # By date, latest first; within a date, the one recorded later first.
    assert [t["amount"] for t in answer["transactions"]] == ["2", "4", "3", "1"]
    assert answer == bob.get(home.path).json() == alice.get(home.path).json()
    first = answer["transactions"][0]
    assert first == {
        **recorded[1].json()["transaction"],
        "category_name": "Groceries", "category_icon_key": "basket",
        "category_archived": False, "wallet_name": "Everyday",
    }  # fmt: skip
    assert first["created_by"] == str(bob.id)
    # Transactions only: no balance, no audit or security history.
    for key in ("wallet_balance", "warnings", "action", "actor_type", "client_request_id"):
        assert f'"{key}"' not in listed.text

    # A new transaction appears at once, and the page size is the client's to choose.
    alice.post(home.path, home.body("5", occurred_on="2026-12-25"))
    assert alice.get(home.path).json()["transactions"][0]["amount"] == "5"
    assert [t["amount"] for t in alice.get(f"{home.path}?limit=2").json()["transactions"]] == [
        "5",
        "2",
    ]
    for limit in ("0", "101", "many"):
        assert_problem(alice.get(f"{home.path}?limit={limit}"), 422, "validation-error")
    assert len(alice.get(f"{home.path}?limit=100").json()["transactions"]) == 5


def test_the_same_date_and_moment_are_ordered_by_id(people: People) -> None:
    home = Home(people)
    ids = sorted(
        home.alice.post(home.path, home.body(str(n))).json()["transaction"]["id"]
        for n in range(1, 5)
    )
    with people.owner.begin() as connection:
        connection.execute(
            text(
                "UPDATE app.transactions SET created_at = TIMESTAMPTZ '2026-12-15 12:00+00'"
                " WHERE space_id = :id"
            ),
            {"id": home.space_id},
        )
    for _ in range(3):  # the same on every read
        listed = home.alice.get(home.path).json()["transactions"]
        assert [t["id"] for t in listed] == sorted(ids, key=uuid.UUID, reverse=True)
        assert len({t["created_at"] for t in listed}) == 1


def test_an_archived_category_still_labels_its_transactions(people: People) -> None:
    home = Home(people)
    alice = home.alice
    assert alice.post(home.path, home.body("7")).status_code == 201
    renamed = alice.call(
        "PATCH",
        f"/spaces/{home.space_id}/categories/{home.groceries}",
        {"version": 1, "name": "Food"},
    )
    assert renamed.status_code == 200, renamed.text
    assert (
        alice.post(f"/spaces/{home.space_id}/categories/{home.groceries}/archive").status_code
        == 200
    )
    (shown,) = alice.get(home.path).json()["transactions"]
    assert (shown["category_name"], shown["category_archived"], shown["category_id"]) == (
        "Food",
        True,
        home.groceries,
    )


def test_recent_transactions_never_cross_between_spaces(people: People) -> None:
    home = Home(people)
    alice, bob = home.alice, home.member()
    personal_id = alice.post("/me/personal-space", {"primary_currency": "EUR"}).json()["id"]
    personal_wallet = alice.wallet(personal_id, "Cash", "5")["id"]
    own = alice.spend(personal_id, personal_wallet, "2")["transaction"]["id"]
    shared = alice.post(home.path, home.body("3")).json()["transaction"]["id"]
    personal = alice.get(f"/spaces/{personal_id}/transactions").json()["transactions"]
    assert [t["id"] for t in personal] == [own]
    assert [t["id"] for t in alice.get(home.path).json()["transactions"]] == [shared]
    assert [t["id"] for t in bob.get(home.path).json()["transactions"]] == [shared]
    assert_problem(bob.get(f"/spaces/{personal_id}/transactions"), 404, "not-found")
