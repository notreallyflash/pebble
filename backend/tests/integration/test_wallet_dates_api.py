"""Opening dates through the API (M5 slice 2): the server's date limit, and moving an opening
date earlier or later once a wallet has transactions (C9, C10, C32, C49).

The races between an opening change and a creation are in ``test_transactions_api.py``.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from tests.finance_support import SetToday, join, space_state
from tests.spaces_support import People, assert_problem


def _opening_entries(people: People, wallet_id: str) -> list[tuple[Any, ...]]:
    return [
        tuple(row)
        for row in people.rows(
            "SELECT changed_fields, before, after FROM app.audit_log"
            " WHERE entity_id = :id AND action = 'update' ORDER BY occurred_at, id",
            id=wallet_id,
        )
    ]


def test_an_opening_date_after_the_servers_limit_is_refused_on_creation(
    people: People, server_today: SetToday
) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    path = f"/spaces/{space_id}/wallets"
    server_today(date(2027, 1, 3))
    late = alice.post(path, {**alice.wallet_body(), "opening_date": "2027-01-04"})
    assert_problem(late, 422, "future-date")
    assert late.json()["latest_accepted_date"] == "2027-01-03"
    assert alice.get(path).json()["wallets"] == []
    assert space_state(people, space_id) == ("EUR", False, 1)  # nothing locked by a refusal

    body = {**alice.wallet_body(), "opening_date": "2027-01-03"}
    created = alice.post(path, body)
    assert (created.status_code, created.json()["opening_date"]) == (201, "2027-01-03")
    # A repeat on a later calendar date is still the same wallet.
    server_today(date(2027, 2, 1))
    assert alice.post(path, body).status_code == 200


def test_an_opening_date_after_the_servers_limit_is_refused_on_change(
    people: People, server_today: SetToday
) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    wallet = alice.wallet(space_id)
    path = f"/spaces/{space_id}/wallets/{wallet['id']}"
    server_today(date(2027, 1, 3))
    for body in (
        {"version": 1, "opening_date": "2027-01-04"},
        {"version": 1, "opening_date": "2027-01-04", "opening_balance": "5"},
        {"version": 9, "opening_date": "2027-01-04"},  # refused before anything is read
    ):
        late = alice.call("PATCH", path, body)
        assert_problem(late, 422, "future-date")
        assert late.json()["latest_accepted_date"] == "2027-01-03"
    assert alice.get(path).json() == wallet
    moved = alice.call("PATCH", path, {"version": 1, "opening_date": "2027-01-03"})
    assert (moved.status_code, moved.json()["opening_date"]) == (200, "2027-01-03")


def test_an_earlier_opening_date_needs_the_owner_and_a_balance(people: People) -> None:
    alice, bob = people.add("alice"), people.add("bob")
    space_id = alice.family()
    join(alice, bob, space_id)
    wallet = bob.wallet(space_id, "Bob's", "20")  # the Member's own wallet
    path = f"/spaces/{space_id}/wallets/{wallet['id']}"

    for body in (
        {"version": 1, "opening_date": "2026-11-01"},
        {"version": 1, "opening_date": "2026-11-01", "opening_balance": "20"},
        {"version": 1, "opening_date": "2026-12-05"},
    ):
        assert_problem(bob.call("PATCH", path, body), 403, "owner-required")

    alone = alice.call("PATCH", path, {"version": 1, "opening_date": "2026-11-01"})
    assert_problem(alone, 422, "opening-balance-required")
    assert alice.get(path).json() == wallet
    assert _opening_entries(people, wallet["id"]) == []

    # The stored amount sent again is accepted: it may be the right one for the new date.
    same = alice.call(
        "PATCH", path, {"version": 1, "opening_date": "2026-11-01", "opening_balance": "20.00"}
    )
    assert same.status_code == 200, same.text
    assert (
        same.json()["opening_date"],
        same.json()["opening_balance"],
        same.json()["version"],
    ) == (
        "2026-11-01",
        "20",
        2,
    )
    other = alice.call(
        "PATCH", path, {"version": 2, "opening_date": "2026-10-01", "opening_balance": "-3.5"}
    )
    assert (other.status_code, other.json()["balance"]) == (200, "-3.5")
    # The audit entries record the old and new date and balance.
    assert _opening_entries(people, wallet["id"]) == [
        (
            ["opening_date"],
            {"opening_balance": "20", "opening_date": "2026-12-01"},
            {"opening_balance": "20", "opening_date": "2026-11-01"},
        ),
        (
            ["opening_balance", "opening_date"],
            {"opening_balance": "20", "opening_date": "2026-11-01"},
            {"opening_balance": "-3.5", "opening_date": "2026-10-01"},
        ),
    ]


def test_an_opening_date_moves_later_only_up_to_the_first_transaction(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    wallet = alice.wallet(space_id, "Everyday", "100")
    path = f"/spaces/{space_id}/wallets/{wallet['id']}"

    # Without transactions, later needs the Owner and no balance.
    moved = alice.call("PATCH", path, {"version": 1, "opening_date": "2026-12-05"})
    assert (moved.status_code, moved.json()["opening_date"]) == (200, "2026-12-05")

    alice.spend(space_id, wallet["id"], "10", on="2026-12-20")
    alice.spend(space_id, wallet["id"], "10", on="2026-12-10")
    for day in ("2026-12-11", "2026-12-20", "2026-12-31"):
        for extra in ({}, {"opening_balance": "100"}, {"opening_balance": "7"}):
            past = alice.call("PATCH", path, {"version": 2, "opening_date": day, **extra})
            assert_problem(past, 409, "opening-date-after-transaction")
            assert past.json()["earliest_transaction_date"] == "2026-12-10"
    unchanged = alice.get(path).json()
    assert (unchanged["opening_date"], unchanged["opening_balance"], unchanged["version"]) == (
        "2026-12-05",
        "100",
        2,
    )

    # Up to the first transaction itself.
    exact = alice.call("PATCH", path, {"version": 2, "opening_date": "2026-12-10"})
    assert (exact.status_code, exact.json()["opening_date"]) == (200, "2026-12-10")
    assert exact.json()["balance"] == "80"
    # Earlier again needs the balance; a transaction is then never before the opening date.
    assert_problem(
        alice.call("PATCH", path, {"version": 3, "opening_date": "2026-12-01"}),
        422,
        "opening-balance-required",
    )
    back = alice.call(
        "PATCH", path, {"version": 3, "opening_date": "2026-12-01", "opening_balance": "50"}
    )
    assert (back.status_code, back.json()["balance"]) == (200, "30")
    ((stranded,),) = people.rows(
        "SELECT count(*) FROM app.transactions AS t JOIN app.wallets AS w ON w.id = t.wallet_id"
        " WHERE w.id = :id AND t.occurred_on < w.opening_date",
        id=wallet["id"],
    )
    assert stranded == 0
    # A transaction on the new first day is accepted, one before it is not.
    body = alice.transaction_body(wallet["id"], alice.category(space_id, "groceries"), "1")
    path_t = f"/spaces/{space_id}/transactions"
    assert alice.post(path_t, {**body, "occurred_on": "2026-12-01"}).status_code == 201
    early = alice.transaction_body(wallet["id"], alice.category(space_id, "groceries"), "1")
    assert_problem(
        alice.post(path_t, {**early, "occurred_on": "2026-11-30"}), 409, "before-opening-date"
    )


def test_an_opening_balance_changes_alone_and_moves_every_balance_with_it(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    wallet = alice.wallet(space_id, "Everyday", "100")
    path = f"/spaces/{space_id}/wallets/{wallet['id']}"
    alice.spend(space_id, wallet["id"], "30")
    changed = alice.call("PATCH", path, {"version": 1, "opening_balance": "10"})
    assert changed.status_code == 200, changed.text
    assert (changed.json()["balance"], changed.json()["warnings"]) == ("-20", ["negative_balance"])
    too_fine = alice.call("PATCH", path, {"version": 2, "opening_balance": "10.001"})
    assert_problem(too_fine, 422, "validation-error")
    assert alice.get(path).json()["opening_balance"] == "10"
