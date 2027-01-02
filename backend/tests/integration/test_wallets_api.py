"""Wallets, opening balances and the currency gate through the API (M5 slice 1)."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from app.idempotency import request_hash
from tests.auth_support import current_xid, wait_for_lock_wait_on
from tests.spaces_support import People, Person, assert_problem


def _space_state(people: People, space_id: str) -> tuple[Any, ...]:
    """(currency, locked, version) as stored."""
    ((currency, locked, version),) = people.rows(
        "SELECT primary_currency::text, currency_locked_at IS NOT NULL, version"
        " FROM app.spaces WHERE id = :id",
        id=space_id,
    )
    return currency, locked, version


def _wallet_count(people: People, space_id: str) -> int:
    ((count,),) = people.rows("SELECT count(*) FROM app.wallets WHERE space_id = :id", id=space_id)
    return int(count)


def _join(owner: Person, member: Person, space_id: str) -> None:
    accepted = member.post(f"/invitations/{owner.invite(space_id, member.email)[1]}/accept")
    assert accepted.status_code == 200, accepted.text


# ------------------------------------------------------------------- the first wallet


def test_the_first_wallet_fixes_the_currency_even_with_a_zero_balance(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family("Home", "EUR")
    home = f"/spaces/{space_id}"
    assert alice.get(home).json()["currency_locked"] is False
    assert alice.get(f"{home}/wallets").json() == {
        "primary_currency": "EUR",
        "currency_locked": False,
        "total_balance": "0",
        "wallets": [],
    }

    created = alice.post(f"{home}/wallets", alice.wallet_body("  Everyday ", "0"))
    assert created.status_code == 201, created.text
    assert created.headers["Cache-Control"] == "no-store"
    wallet = created.json()
    assert wallet | {"id": "", "created_at": ""} == {
        "id": "", "created_at": "", "space_id": space_id, "name": "Everyday",
        "currency": "EUR", "opening_balance": "0", "opening_date": "2026-12-01",
        "balance": "0", "warnings": [], "created_by": str(alice.id), "archived": False,
        "version": 1,
    }  # fmt: skip

    # Locked for good, and the space's version did not move: its open edits stay valid.
    assert _space_state(people, space_id) == ("EUR", True, 1)
    space = alice.get(home).json()
    assert (space["currency_locked"], space["version"]) == (True, 1)
    assert alice.get(f"{home}/wallets").json()["currency_locked"] is True
    refused = alice.call("PATCH", home, {"version": 1, "primary_currency": "SEK"})
    assert_problem(refused, 409, "currency-locked")
    renamed = alice.call("PATCH", home, {"version": 1, "name": "Our home"})
    assert (renamed.status_code, renamed.json()["version"]) == (200, 2)
    assert people.actions(space_id) == [
        ("space", "create", "user"),
        ("wallet", "create", "user"),
        ("space", "update", "user"),
    ]
    assert alice.get(f"{home}/wallets/{wallet['id']}").json() == wallet


def test_a_personal_space_gets_wallets_the_same_way(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.post("/me/personal-space", {"primary_currency": "GBP"}).json()["id"]
    body = alice.wallet_body("Cash", "12.34", currency="GBP")
    created = alice.post(f"/spaces/{space_id}/wallets", body)
    assert (created.status_code, created.json()["currency"]) == (201, "GBP")
    assert _space_state(people, space_id) == ("GBP", True, 1)


def test_balances_are_derived_exactly_and_negative_ones_are_allowed(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    for name, amount in (("Bank", "100.50"), ("Card", "-250.75"), ("Jar", "0.01")):
        alice.wallet(space_id, name, amount)
    listed = alice.get(f"/spaces/{space_id}/wallets").json()
    assert [
        (w["name"], w["opening_balance"], w["balance"], w["currency"], w["warnings"])
        for w in listed["wallets"]
    ] == [
        ("Bank", "100.5", "100.5", "EUR", []),
        ("Card", "-250.75", "-250.75", "EUR", ["negative_balance"]),
        ("Jar", "0.01", "0.01", "EUR", []),
    ]  # in the order they were created: no wallet is picked for the user
    assert listed["total_balance"] == "-150.24"
    stored = people.rows(
        "SELECT opening_balance::text FROM app.wallets WHERE space_id = :id ORDER BY created_at",
        id=space_id,
    )
    assert [row[0] for row in stored] == ["100.5000", "-250.7500", "0.0100"]


@pytest.mark.parametrize(
    "change",
    [
        {"expected_primary_currency": None},
        {"expected_primary_currency": "eur"},
        {"opening_balance": 12.5},
        {"opening_balance": "0.00001"},
        {"opening_balance": "0.001"},  # EUR has two decimal places
        {"opening_balance": None},
        {"opening_date": "soon"},
        {"name": ""},
        {"client_request_id": None},
        {"balance": "5"},
    ],
)
def test_invalid_wallet_requests_change_nothing(people: People, change: dict[str, Any]) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    body = {**alice.wallet_body(), **change}
    body = {key: value for key, value in body.items() if value is not None}
    response = alice.post(f"/spaces/{space_id}/wallets", body)
    assert_problem(response, 422, "validation-error")
    assert _wallet_count(people, space_id) == 0
    assert _space_state(people, space_id) == ("EUR", False, 1)


@pytest.mark.parametrize(
    ("currency", "accepted", "refused"),
    [("JPY", "1500", "1500.5"), ("EUR", "19.99", "19.999"), ("KWD", "1.234", "1.2345")],
)
def test_an_opening_balance_follows_the_precision_of_the_space_currency(
    people: People, currency: str, accepted: str, refused: str
) -> None:
    alice = people.add("alice")
    space_id = alice.family("Home", currency)
    path = f"/spaces/{space_id}/wallets"
    response = alice.post(path, alice.wallet_body("Bank", refused, currency=currency))
    assert_problem(response, 422, "validation-error")
    assert response.json()["errors"][0]["location"] == ["body", "opening_balance"]
    assert refused not in response.text
    assert _wallet_count(people, space_id) == 0
    assert _space_state(people, space_id) == (currency, False, 1)  # refused before the lock

    created = alice.post(path, alice.wallet_body("Bank", accepted, currency=currency))
    assert (created.status_code, created.json()["balance"]) == (201, accepted)
    wallet = created.json()
    # A correction is held to the same precision, and is never rounded into place.
    corrected = alice.call(
        "PATCH", f"{path}/{wallet['id']}", {"version": 1, "opening_balance": refused}
    )
    assert_problem(corrected, 422, "validation-error")
    assert alice.get(f"{path}/{wallet['id']}").json() == wallet


def test_an_archived_space_takes_no_new_wallet_and_no_wallet_change(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    wallet = alice.wallet(space_id, "Bank", "10")
    with people.owner.begin() as connection:
        connection.execute(
            text("UPDATE app.spaces SET archived_at = now(), archived_by = :by WHERE id = :id"),
            {"by": alice.id, "id": space_id},
        )
    path = f"/spaces/{space_id}/wallets"
    assert_problem(alice.post(path, alice.wallet_body()), 409, "space-archived")
    changed = alice.call("PATCH", f"{path}/{wallet['id']}", {"version": 1, "name": "Cash"})
    assert_problem(changed, 409, "space-archived")
    assert alice.get(path).json()["wallets"] == [wallet]  # still readable


# --------------------------------------------------------------- the expected currency


def test_another_currency_creates_nothing_before_and_after_the_lock(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family("Home", "EUR")
    path = f"/spaces/{space_id}/wallets"
    before = people.actions(space_id)

    refused = alice.post(path, alice.wallet_body(currency="SEK"))
    assert_problem(refused, 409, "currency-changed")
    assert (refused.json()["primary_currency"], refused.json()["expected_primary_currency"]) == (
        "EUR",
        "SEK",
    )
    assert _wallet_count(people, space_id) == 0
    assert _space_state(people, space_id) == ("EUR", False, 1)  # a refusal locks nothing
    assert people.actions(space_id) == before

    alice.wallet(space_id)
    again = alice.post(path, alice.wallet_body(currency="SEK"))
    assert_problem(again, 409, "currency-changed")
    assert again.json()["primary_currency"] == "EUR"
    assert _wallet_count(people, space_id) == 1


def test_an_amount_entered_before_the_owner_changed_the_currency_is_refused(
    people: People,
) -> None:
    alice, bob = people.add("alice"), people.add("bob")
    space_id = alice.family("Home", "EUR")
    _join(alice, bob, space_id)
    path = f"/spaces/{space_id}/wallets"
    stale = bob.wallet_body("Trip", "500")  # typed while the space showed EUR
    changed = alice.call("PATCH", f"/spaces/{space_id}", {"version": 1, "primary_currency": "SEK"})
    assert changed.status_code == 200

    refused = bob.post(path, stale)
    assert_problem(refused, 409, "currency-changed")
    assert refused.json()["primary_currency"] == "SEK"
    assert _wallet_count(people, space_id) == 0
    assert _space_state(people, space_id) == ("SEK", False, 2)

    # After reviewing the amount in the new currency, the same request ID may be used again.
    reviewed = bob.post(
        path, {**stale, "opening_balance": "5500", "expected_primary_currency": "SEK"}
    )
    assert (reviewed.status_code, reviewed.json()["currency"], reviewed.json()["balance"]) == (
        201,
        "SEK",
        "5500",
    )
    assert _space_state(people, space_id) == ("SEK", True, 2)


# ------------------------------------------------------------------------ idempotency


def test_repeating_a_wallet_request_writes_nothing(people: People) -> None:
    alice = people.add("alice")
    space_id, other_id = alice.family("Home"), alice.family("Holiday")
    path = f"/spaces/{space_id}/wallets"
    body = alice.wallet_body("Bank", "10")
    first, again = alice.post(path, body), alice.post(path, body)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.headers["Idempotent-Replayed"] == "true"
    assert again.json() == first.json()
    assert _wallet_count(people, space_id) == 1
    assert people.actions(space_id) == [("space", "create", "user"), ("wallet", "create", "user")]

    assert_problem(
        alice.post(path, {**body, "opening_balance": "11"}), 409, "idempotency-key-reuse"
    )
    # The same key in another space is refused too, and that refusal rolls its lock back:
    # the other space still has no financial record and keeps a changeable currency.
    assert_problem(alice.post(f"/spaces/{other_id}/wallets", body), 409, "idempotency-key-reuse")
    assert _wallet_count(people, other_id) == 0
    assert _space_state(people, other_id) == ("EUR", False, 1)
    changed = alice.call("PATCH", f"/spaces/{other_id}", {"version": 1, "primary_currency": "ISK"})
    assert changed.status_code == 200


def test_simultaneous_first_wallets_are_both_created_and_lock_once(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    path = f"/spaces/{space_id}/wallets"
    bodies = [alice.wallet_body("Bank", "1"), alice.wallet_body("Cash", "2")]
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda body: alice.post(path, body), bodies))
    assert [response.status_code for response in responses] == [201, 201]
    assert _wallet_count(people, space_id) == 2
    assert _space_state(people, space_id) == ("EUR", True, 1)
    assert alice.get(path).json()["total_balance"] == "3"


# ------------------------------------------------------------------------ permissions


def _wallet_updates(people: People, space_id: str) -> list[tuple[Any, ...]]:
    rows = people.rows(
        "SELECT actor_profile_id, changed_fields, before, after FROM app.audit_log"
        " WHERE space_id = :id AND entity_type = 'wallet' AND action = 'update'"
        " ORDER BY occurred_at",
        id=space_id,
    )
    return [tuple(row) for row in rows]


def test_members_create_and_rename_their_own_wallets_but_only_the_owner_sets_balances(
    people: People,
) -> None:
    alice, bob = people.add("alice"), people.add("bob")
    space_id = alice.family()
    _join(alice, bob, space_id)
    shared = alice.wallet(space_id, "Shared", "100")
    bobs = bob.wallet(space_id, "Bob's", "20")
    assert bobs["created_by"] == str(bob.id)
    path = f"/spaces/{space_id}/wallets"

    renamed = bob.call("PATCH", f"{path}/{bobs['id']}", {"version": 1, "name": "  Petty cash "})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json() == {**bobs, "name": "Petty cash", "version": 2}

    for change in (
        {"opening_balance": "25"},
        {"opening_date": "2026-11-01"},
        {"name": "Mine", "opening_balance": "25"},
    ):
        refused = bob.call("PATCH", f"{path}/{bobs['id']}", {"version": 2, **change})
        assert_problem(refused, 403, "owner-required")
    refused = bob.call("PATCH", f"{path}/{shared['id']}", {"version": 1, "name": "Mine"})
    assert_problem(refused, 403, "owner-or-creator-required")
    assert alice.get(f"{path}/{bobs['id']}").json() == renamed.json()
    assert alice.get(f"{path}/{shared['id']}").json() == shared

    # The Owner corrects any wallet; the balance follows the opening balance.
    corrected = alice.call(
        "PATCH",
        f"{path}/{bobs['id']}",
        {"version": 2, "opening_balance": "-5.5", "opening_date": "2026-11-15"},
    )
    assert corrected.status_code == 200, corrected.text
    assert corrected.json() == {
        **renamed.json(),
        "opening_balance": "-5.5",
        "opening_date": "2026-11-15",
        "balance": "-5.5",
        "warnings": ["negative_balance"],
        "version": 3,
    }
    assert bob.get(path).json()["total_balance"] == "94.5"

    # The stored values are not a change; an old version is refused.
    same = {"version": 3, "name": "Petty cash", "opening_balance": "-5.50"}
    assert alice.call("PATCH", f"{path}/{bobs['id']}", same).json() == corrected.json()
    stale = alice.call("PATCH", f"{path}/{bobs['id']}", {"version": 2, "name": "Old tab"})
    assert_problem(stale, 409, "stale-version")

    # The audit names the changed fields and the amounts; the free-text name is not stored.
    assert _wallet_updates(people, space_id) == [
        (bob.id, ["name"], None, None),
        (
            alice.id,
            ["opening_balance", "opening_date"],
            {"opening_balance": "20", "opening_date": "2026-12-01"},
            {"opening_balance": "-5.5", "opening_date": "2026-11-15"},
        ),
    ]


@pytest.mark.parametrize(
    "body",
    [
        {"version": 1},
        {"name": "Cash"},
        {"version": 1, "name": None},
        {"version": 1, "opening_balance": 5.5},
        {"version": 1, "name": "Cash", "balance": "5"},
        {"version": 1, "name": "Cash", "expected_primary_currency": "EUR"},
    ],
)
def test_invalid_wallet_changes_are_refused(people: People, body: dict[str, Any]) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    wallet = alice.wallet(space_id)
    path = f"/spaces/{space_id}/wallets/{wallet['id']}"
    assert_problem(alice.call("PATCH", path, body), 422, "validation-error")
    assert alice.get(path).json() == wallet


# -------------------------------------------------------------------------- isolation


def test_wallet_routes_need_a_session(people: People) -> None:
    path = f"/v1/spaces/{uuid.uuid4()}/wallets"
    for method, url in (
        ("GET", path),
        ("POST", path),
        ("GET", f"{path}/{uuid.uuid4()}"),
        ("PATCH", f"{path}/{uuid.uuid4()}"),
    ):
        response = people.stack.client.request(method, url, json={})
        assert response.status_code == 401, (method, url, response.text)


def test_an_outsider_and_a_former_member_reach_no_wallet(people: People) -> None:
    alice, bob, dave = (people.add(name) for name in ("alice", "bob", "dave"))
    dave.wallet(dave.family("Elsewhere"))  # owning another space gives no access here
    space_id = alice.family()
    _join(alice, bob, space_id)
    wallet = bob.wallet(space_id, "Bob's", "20")
    people.end_membership(space_id, bob)
    before = people.actions(space_id)

    path = f"/spaces/{space_id}/wallets"
    for person in (bob, dave):
        for method, url, body in (
            ("GET", path, None),
            ("POST", path, person.wallet_body()),
            ("GET", f"{path}/{wallet['id']}", None),
            ("PATCH", f"{path}/{wallet['id']}", {"version": 1, "name": "Mine"}),
        ):
            assert_problem(person.call(method, url, body), 404, "not-found")
    assert _wallet_count(people, space_id) == 1
    assert people.actions(space_id) == before
    # The former member's wallet stays in the space, for the people still in it.
    assert alice.get(f"{path}/{wallet['id']}").json() == wallet


def test_personal_and_family_wallets_never_cross(people: People) -> None:
    alice, bob = people.add("alice"), people.add("bob")
    personal_id = alice.post("/me/personal-space", {"primary_currency": "EUR"}).json()["id"]
    family_id = alice.family()
    _join(alice, bob, family_id)
    private = alice.wallet(personal_id, "Savings", "9000")
    shared = alice.wallet(family_id, "Shared", "50")

    family = bob.get(f"/spaces/{family_id}/wallets")
    assert [w["id"] for w in family.json()["wallets"]] == [shared["id"]]
    assert family.json()["total_balance"] == "50"
    assert "Savings" not in family.text
    for person in (alice, bob):  # not even its owner reaches it through another space
        crossed = f"/spaces/{family_id}/wallets/{private['id']}"
        assert_problem(person.get(crossed), 404, "not-found")
        assert_problem(
            person.call("PATCH", crossed, {"version": 1, "name": "Mine"}), 404, "not-found"
        )
    for method, url, body in (
        ("GET", f"/spaces/{personal_id}/wallets", None),
        ("POST", f"/spaces/{personal_id}/wallets", bob.wallet_body()),
        ("GET", f"/spaces/{personal_id}/wallets/{private['id']}", None),
    ):
        assert_problem(bob.call(method, url, body), 404, "not-found")
    assert alice.get(f"/spaces/{personal_id}/wallets").json()["total_balance"] == "9000"


# ------------------------------------------------------------------------------ races


def _as_member(connection: Any, person: Person) -> None:
    connection.execute(
        text("SELECT set_config('pebble.user_id', :id, true)"), {"id": str(person.id)}
    )


def test_a_creation_waiting_for_a_currency_change_is_refused(people: People) -> None:
    """The Owner's change holds the space's row; the creation waits, then sees the new
    currency and creates nothing."""
    alice = people.add("alice")
    space_id = alice.family("Home", "EUR")
    path = f"/spaces/{space_id}/wallets"
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            connection.execute(
                text(
                    "UPDATE app.spaces SET primary_currency = 'SEK', version = version + 1"
                    " WHERE id = :id"
                ),
                {"id": space_id},
            )
            pending = pool.submit(alice.post, path, alice.wallet_body("Bank", "100"))
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        refused = pending.result()
    assert_problem(refused, 409, "currency-changed")
    assert refused.json()["primary_currency"] == "SEK"
    assert _wallet_count(people, space_id) == 0
    assert _space_state(people, space_id) == ("SEK", False, 2)


def test_a_currency_change_waiting_for_the_first_wallet_is_refused(people: People) -> None:
    """The creation holds the space's row (the real gate, in an open transaction); the
    Owner's currency change waits, then finds the currency locked."""
    alice = people.add("alice")
    space_id = alice.family("Home", "EUR")
    body = {"version": 1, "primary_currency": "SEK"}
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            _as_member(connection, alice)
            held = connection.execute(
                text("SELECT app.lock_space_currency(:id, 'EUR')"), {"id": space_id}
            ).scalar_one()
            assert held == "EUR"
            pending = pool.submit(alice.call, "PATCH", f"/spaces/{space_id}", body)
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        refused = pending.result()
    assert_problem(refused, 409, "currency-locked")
    assert _space_state(people, space_id) == ("EUR", True, 1)


def test_a_rename_and_a_creation_wait_for_each_other_and_both_succeed(people: People) -> None:
    alice = people.add("alice")
    # The rename first: the creation waits and is not invalidated by the new version.
    space_id = alice.family("Home", "EUR")
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            connection.execute(
                text(
                    "UPDATE app.spaces SET name = 'Renamed', version = version + 1 WHERE id = :id"
                ),
                {"id": space_id},
            )
            pending = pool.submit(
                alice.post, f"/spaces/{space_id}/wallets", alice.wallet_body("Bank", "100")
            )
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        created = pending.result()
    assert (created.status_code, created.json()["balance"]) == (201, "100")
    assert _space_state(people, space_id) == ("EUR", True, 2)

    # The creation first: the rename waits, and the version it read is still current.
    other_id = alice.family("Holiday", "EUR")
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            _as_member(connection, alice)
            connection.execute(text("SELECT app.lock_space_currency(:id, 'EUR')"), {"id": other_id})
            pending = pool.submit(
                alice.call, "PATCH", f"/spaces/{other_id}", {"version": 1, "name": "Summer"}
            )
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        renamed = pending.result()
    assert (renamed.status_code, renamed.json()["name"], renamed.json()["version"]) == (
        200,
        "Summer",
        2,
    )
    assert renamed.json()["currency_locked"] is True


# ------------------------------------------------- one key, two spaces of one creator
#
# The key constraint is per creator, not per space, and the two spaces' locks do not wait
# for each other. The request fingerprint includes the space, so the same body sent to
# another space is a different request: the later one is refused as a reused key. It never
# replays the other space's wallet and never fails as a server error.


def _stored_hash(body: dict[str, Any], space_id: str) -> bytes:
    """The fingerprint ``create_wallet`` stores for ``body`` sent to ``space_id``."""
    return request_hash(
        {
            "name": body["name"],
            "opening_balance": Decimal(body["opening_balance"]),
            "opening_date": date.fromisoformat(body["opening_date"]),
            "expected_primary_currency": body["expected_primary_currency"],
        },
        path_params={"space_id": uuid.UUID(space_id)},
    )


def _insert_wallet_as(connection: Any, person: Person, space_id: str, body: dict[str, Any]) -> str:
    """What the first request does, in an open transaction: the gate, then the wallet with
    its key and fingerprint."""
    _as_member(connection, person)
    held = connection.execute(
        text("SELECT app.lock_space_currency(:id, :expected)"),
        {"id": space_id, "expected": body["expected_primary_currency"]},
    ).scalar_one()
    assert held == body["expected_primary_currency"]
    wallet_id = str(uuid.uuid4())
    connection.execute(
        text(
            "INSERT INTO app.wallets (id, space_id, name, opening_balance, opening_date,"
            " created_by, client_request_id, client_request_hash)"
            " VALUES (:id, :space_id, :name, :opening_balance, :opening_date, :by, :key, :hash)"
        ),
        {
            "id": wallet_id,
            "space_id": space_id,
            "name": body["name"],
            "opening_balance": Decimal(body["opening_balance"]),
            "opening_date": date.fromisoformat(body["opening_date"]),
            "by": person.id,
            "key": body["client_request_id"],
            "hash": _stored_hash(body, space_id),
        },
    )
    return wallet_id


def test_the_fingerprint_of_a_wallet_request_includes_its_space(people: People) -> None:
    alice = people.add("alice")
    home_id, holiday_id = alice.family("Home"), alice.family("Holiday")
    body = alice.wallet_body("Bank", "10")
    assert _stored_hash(body, home_id) != _stored_hash(body, holiday_id)
    assert _stored_hash(body, home_id) == _stored_hash(dict(body), home_id)


def test_the_same_key_and_body_in_another_space_is_refused_one_after_the_other(
    people: People,
) -> None:
    alice = people.add("alice")
    home_id, holiday_id = alice.family("Home"), alice.family("Holiday")
    body = alice.wallet_body("Bank", "10")
    created = alice.post(f"/spaces/{home_id}/wallets", body)
    assert created.status_code == 201, created.text
    before = people.actions(holiday_id)

    refused = alice.post(f"/spaces/{holiday_id}/wallets", body)
    assert_problem(refused, 409, "idempotency-key-reuse")
    assert created.json()["id"] not in refused.text  # nothing of the other space's wallet
    assert (_wallet_count(people, home_id), _wallet_count(people, holiday_id)) == (1, 0)
    assert _space_state(people, home_id) == ("EUR", True, 1)
    assert _space_state(people, holiday_id) == ("EUR", False, 1)
    assert people.actions(holiday_id) == before

    # The first space still answers its own repeat, and the refusal is repeatable.
    again = alice.post(f"/spaces/{home_id}/wallets", body)
    assert (again.status_code, again.json()) == (200, created.json())
    assert_problem(alice.post(f"/spaces/{holiday_id}/wallets", body), 409, "idempotency-key-reuse")
    assert _space_state(people, holiday_id) == ("EUR", False, 1)


def test_the_same_key_and_body_sent_to_two_spaces_at_once_creates_one_wallet(
    people: People,
) -> None:
    alice = people.add("alice")
    space_ids = [alice.family("Home"), alice.family("Holiday")]
    body = alice.wallet_body("Bank", "10")
    with ThreadPoolExecutor(2) as pool:
        responses = list(
            pool.map(lambda space_id: alice.post(f"/spaces/{space_id}/wallets", body), space_ids)
        )
    assert sorted(response.status_code for response in responses) == [201, 409]
    (won,) = [i for i, response in enumerate(responses) if response.status_code == 201]
    lost = 1 - won
    assert_problem(responses[lost], 409, "idempotency-key-reuse")
    assert responses[won].json()["space_id"] == space_ids[won]
    assert responses[won].json()["id"] not in responses[lost].text
    assert (_wallet_count(people, space_ids[won]), _wallet_count(people, space_ids[lost])) == (1, 0)
    assert _space_state(people, space_ids[won]) == ("EUR", True, 1)
    assert _space_state(people, space_ids[lost]) == ("EUR", False, 1)
    assert people.actions(space_ids[lost]) == [("space", "create", "user")]


def test_a_request_waiting_for_the_same_key_in_another_space_is_refused_when_that_commits(
    people: People,
) -> None:
    """The first request holds its uncommitted wallet; the second, in another space, passes
    its own gate, waits on the key, and is refused once the first commits."""
    alice = people.add("alice")
    home_id, holiday_id = alice.family("Home"), alice.family("Holiday")
    body = alice.wallet_body("Bank", "10")
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            wallet_id = _insert_wallet_as(connection, alice, home_id, body)
            pending = pool.submit(alice.post, f"/spaces/{holiday_id}/wallets", body)
            wait_for_lock_wait_on(people.owner, current_xid(connection))
        refused = pending.result()
    assert_problem(refused, 409, "idempotency-key-reuse")
    assert wallet_id not in refused.text
    assert (_wallet_count(people, home_id), _wallet_count(people, holiday_id)) == (1, 0)
    assert _space_state(people, home_id) == ("EUR", True, 1)
    assert _space_state(people, holiday_id) == ("EUR", False, 1)
    assert people.actions(holiday_id) == [("space", "create", "user")]

    # The stored fingerprint is the application's own: the first space replays its wallet.
    again = alice.post(f"/spaces/{home_id}/wallets", body)
    assert (again.status_code, again.json()["id"]) == (200, wallet_id)
    assert again.headers["Idempotent-Replayed"] == "true"


def test_a_request_waiting_for_the_same_key_in_another_space_creates_when_that_rolls_back(
    people: People,
) -> None:
    alice = people.add("alice")
    home_id, holiday_id = alice.family("Home"), alice.family("Holiday")
    body = alice.wallet_body("Bank", "10")
    with ThreadPoolExecutor(1) as pool:
        with people.owner.connect() as connection:
            _insert_wallet_as(connection, alice, home_id, body)
            pending = pool.submit(alice.post, f"/spaces/{holiday_id}/wallets", body)
            wait_for_lock_wait_on(people.owner, current_xid(connection))
            connection.rollback()
        created = pending.result()
    assert (created.status_code, created.json()["space_id"]) == (201, holiday_id)
    assert (_wallet_count(people, home_id), _wallet_count(people, holiday_id)) == (0, 1)
    assert _space_state(people, home_id) == ("EUR", False, 1)
    assert _space_state(people, holiday_id) == ("EUR", True, 1)
