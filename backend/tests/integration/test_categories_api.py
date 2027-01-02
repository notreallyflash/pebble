"""Categories through the API: seeding, management and the order of the list (M5 slice 2)."""

from __future__ import annotations

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.finance import categories
from tests.spaces_support import People, Person, assert_problem

SEEDED = [
    {"kind": kind, "name": name, "domain_key": domain_key, "icon_key": icon_key}
    for kind, _position, name, domain_key, icon_key in categories.SEEDED
]


def _join(owner: Person, member: Person, space_id: str) -> None:
    accepted = member.post(f"/invitations/{owner.invite(space_id, member.email)[1]}/accept")
    assert accepted.status_code == 200, accepted.text


def _shape(listed: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    return [
        {key: category[key] for key in ("kind", "name", "domain_key", "icon_key")}
        for category in listed["expense"] + listed["income"]
    ]


def _names(listed: dict[str, list[dict[str, Any]]], kind: str) -> list[str]:
    return [category["name"] for category in listed[kind]]


def _add(person: Person, space_id: str, name: str, kind: str = "expense") -> Any:
    return person.post(
        f"/spaces/{space_id}/categories",
        {"client_request_id": str(uuid.uuid4()), "kind": kind, "name": name},
    )


def _archive(person: Person, space_id: str, category_id: str) -> Any:
    return person.post(f"/spaces/{space_id}/categories/{category_id}/archive")


def _space_state(people: People, space_id: str) -> tuple[Any, ...]:
    ((currency, locked, version),) = people.rows(
        "SELECT primary_currency::text, currency_locked_at IS NOT NULL, version"
        " FROM app.spaces WHERE id = :id",
        id=space_id,
    )
    return currency, locked, version


def _stored(people: People, space_id: str) -> list[Any]:
    return people.rows(
        "SELECT kind, name, domain_key, icon_key, position, created_by, client_request_id,"
        " client_request_hash, archived_at FROM app.categories WHERE space_id = :id"
        " ORDER BY kind, position",
        id=space_id,
    )


def _archive_space(people: People, space_id: str, by: Person) -> None:
    with people.owner.begin() as connection:
        connection.execute(
            text("UPDATE app.spaces SET archived_at = now(), archived_by = :by WHERE id = :id"),
            {"by": by.id, "id": space_id},
        )


# --------------------------------------------------------------------------- seeding


def test_a_new_family_space_has_the_sixteen_categories_and_stays_unlocked(
    people: People,
) -> None:
    alice = people.add("alice")
    body = {"client_request_id": str(uuid.uuid4()), "name": "Home", "primary_currency": "EUR"}
    created = alice.post("/spaces", body)
    assert created.status_code == 201, created.text
    space_id = created.json()["id"]

    listed = alice.categories(space_id)
    assert _shape(listed) == SEEDED
    assert (len(listed["expense"]), len(listed["income"])) == (12, 4)
    assert all(not c["recently_used"] and not c["archived"] for c in listed["expense"])
    stored = _stored(people, space_id)
    assert len(stored) == 16
    for row in stored:
        assert (row.created_by, row.client_request_id, row.client_request_hash) == (
            alice.id,
            None,
            None,
        )
        assert row.archived_at is None
    assert [row.position for row in stored] == [*range(1, 13), *range(1, 5)]

    # Seeding is not a financial record: no lock, and the Owner still changes the currency.
    assert _space_state(people, space_id) == ("EUR", False, 1)
    assert people.actions(space_id) == [("space", "create", "user")]
    changed = alice.call("PATCH", f"/spaces/{space_id}", {"version": 1, "primary_currency": "SEK"})
    assert (changed.status_code, changed.json()["primary_currency"]) == (200, "SEK")

    # Repeating the request adds none.
    again = alice.post("/spaces", body)
    assert (again.status_code, again.json()["id"]) == (200, space_id)
    assert len(_stored(people, space_id)) == 16


def test_a_new_personal_space_has_the_same_categories(people: People) -> None:
    alice = people.add("alice")
    created = alice.post("/me/personal-space", {"primary_currency": "JPY"})
    assert created.status_code == 201, created.text
    space_id = created.json()["id"]
    assert _shape(alice.categories(space_id)) == SEEDED
    assert _space_state(people, space_id) == ("JPY", False, 1)
    again = alice.post("/me/personal-space", {"primary_currency": "JPY"})
    assert again.json()["id"] == space_id
    assert len(_stored(people, space_id)) == 16
    assert {row.created_by for row in _stored(people, space_id)} == {alice.id}


def test_a_failed_space_creation_leaves_no_space_and_no_category(
    people: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    alice = people.add("alice")

    def broken(*_args: object) -> None:
        raise RuntimeError("seeding failed")

    with monkeypatch.context() as patch:
        patch.setattr(categories, "seed", broken)
        family = alice.post(
            "/spaces",
            {"client_request_id": str(uuid.uuid4()), "name": "Home", "primary_currency": "EUR"},
        )
        personal = alice.post("/me/personal-space", {"primary_currency": "EUR"})
    assert (family.status_code, personal.status_code) == (500, 500)
    assert people.rows("SELECT id FROM app.spaces WHERE created_by = :id", id=alice.id) == []
    assert people.rows("SELECT id FROM app.categories WHERE created_by = :id", id=alice.id) == []
    # Nothing is left half done: the same person creates both afterwards.
    assert alice.post("/me/personal-space", {"primary_currency": "EUR"}).status_code == 201
    assert _shape(alice.categories(alice.family())) == SEEDED


# ------------------------------------------------------------------------ management


def test_the_owner_adds_renames_and_archives_and_each_is_audited_once(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    path = f"/spaces/{space_id}/categories"
    body = {"client_request_id": str(uuid.uuid4()), "kind": "expense", "name": "  Pets "}

    created = alice.post(path, body)
    assert created.status_code == 201, created.text
    assert created.headers["Cache-Control"] == "no-store"
    pets = created.json()
    assert pets | {"id": "", "created_at": ""} == {
        "id": "", "created_at": "", "space_id": space_id, "kind": "expense", "name": "Pets",
        "domain_key": None, "icon_key": "generic", "recently_used": False, "archived": False,
        "version": 1,
    }  # fmt: skip
    # Added categories follow the seeded ones.
    assert _names(alice.categories(space_id), "expense")[-2:] == ["Other expenses", "Pets"]

    again = alice.post(path, body)
    assert (again.status_code, again.json()) == (200, pets)
    assert again.headers["Idempotent-Replayed"] == "true"
    assert_problem(alice.post(path, {**body, "name": "Toys"}), 409, "idempotency-key-reuse")
    assert_problem(alice.post(path, {**body, "kind": "income"}), 409, "idempotency-key-reuse")

    renamed = alice.call("PATCH", f"{path}/{pets['id']}", {"version": 1, "name": "Animals"})
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["name"], renamed.json()["version"]) == ("Animals", 2)
    stale = alice.call("PATCH", f"{path}/{pets['id']}", {"version": 1, "name": "Zoo"})
    assert_problem(stale, 409, "stale-version")
    unchanged = alice.call("PATCH", f"{path}/{pets['id']}", {"version": 2, "name": "Animals"})
    assert (unchanged.status_code, unchanged.json()["version"]) == (200, 2)  # not a change

    archived = _archive(alice, space_id, pets["id"])
    assert archived.status_code == 200, archived.text
    assert (archived.json()["archived"], archived.json()["version"]) == (True, 3)
    assert "Animals" not in _names(alice.categories(space_id), "expense")
    repeated = _archive(alice, space_id, pets["id"])
    assert (repeated.status_code, repeated.json()) == (200, archived.json())
    late = alice.call("PATCH", f"{path}/{pets['id']}", {"version": 3, "name": "Zoo"})
    assert_problem(late, 409, "category-archived")

    assert people.actions(space_id) == [
        ("space", "create", "user"),
        ("category", "create", "user"),
        ("category", "update", "user"),
        ("category", "archive", "user"),
    ]
    entries = people.rows(
        "SELECT changed_fields, before, after, entity_id::text FROM app.audit_log"
        " WHERE space_id = :id AND entity_type = 'category' ORDER BY occurred_at, id",
        id=space_id,
    )
    assert [tuple(row) for row in entries] == [
        (None, None, {"kind": "expense"}, pets["id"]),
        (["name"], None, None, pets["id"]),  # never a name
        (["archived_at"], None, None, pets["id"]),
    ]
    assert _space_state(people, space_id) == ("EUR", False, 1)  # still no financial record


def test_a_renamed_seeded_category_keeps_its_keys(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    groceries = alice.categories(space_id)["expense"][0]
    renamed = alice.call(
        "PATCH",
        f"/spaces/{space_id}/categories/{groceries['id']}",
        {"version": groceries["version"], "name": "Food"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json() == {**groceries, "name": "Food", "version": 2}
    first = alice.categories(space_id)["expense"][0]
    assert (first["name"], first["domain_key"], first["icon_key"]) == (
        "Food",
        "groceries",
        "basket",
    )


@pytest.mark.parametrize(
    "change",
    [
        {"icon_key": "bag"},
        {"domain_key": "pets"},
        {"position": 1},
        {"archived": True},
        {"kind": "transfer"},
        {"name": " "},
        {"name": "x" * 101},
        {"client_request_id": "1"},
    ],
)
def test_invalid_category_requests_change_nothing(people: People, change: dict[str, Any]) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    body = {"client_request_id": str(uuid.uuid4()), "kind": "expense", "name": "Pets", **change}
    refused = alice.post(f"/spaces/{space_id}/categories", body)
    assert_problem(refused, 422, "validation-error")
    assert len(_stored(people, space_id)) == 16


@pytest.mark.parametrize(
    "body",
    [
        {"name": "Food"},
        {"version": 1},
        {"version": 1, "name": " "},
        {"version": 1, "name": "Food", "icon_key": "bag"},
        {"version": 1, "name": "Food", "domain_key": "food"},
        {"version": 1, "name": "Food", "kind": "income"},
        {"version": 1, "name": "Food", "archived": True},
    ],
)
def test_invalid_renames_change_nothing(people: People, body: dict[str, Any]) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    groceries = alice.categories(space_id)["expense"][0]
    refused = alice.call("PATCH", f"/spaces/{space_id}/categories/{groceries['id']}", body)
    assert_problem(refused, 422, "validation-error")
    assert alice.categories(space_id)["expense"][0] == groceries


def test_only_the_owner_manages_and_every_member_lists(people: People) -> None:
    alice, bob, carol, dave = (people.add(name) for name in ("alice", "bob", "carol", "dave"))
    space_id = alice.family()
    _join(alice, bob, space_id)
    _join(alice, carol, space_id)
    people.end_membership(space_id, carol)
    path = f"/spaces/{space_id}/categories"
    groceries = alice.categories(space_id)["expense"][0]
    before = people.actions(space_id)

    assert _shape(bob.categories(space_id)) == SEEDED  # a Member selects
    assert_problem(_add(bob, space_id, "Pets"), 403, "owner-required")
    assert_problem(
        bob.call("PATCH", f"{path}/{groceries['id']}", {"version": 1, "name": "Food"}),
        403,
        "owner-required",
    )
    assert_problem(_archive(bob, space_id, groceries["id"]), 403, "owner-required")
    for outsider in (carol, dave):  # a former member and a stranger
        assert_problem(outsider.get(path), 404, "not-found")
        assert_problem(_add(outsider, space_id, "Pets"), 404, "not-found")
        assert_problem(
            outsider.call("PATCH", f"{path}/{groceries['id']}", {"version": 1, "name": "Food"}),
            404,
            "not-found",
        )
        assert_problem(_archive(outsider, space_id, groceries["id"]), 404, "not-found")
    assert people.stack.client.get(f"/v1{path}").status_code == 401
    assert people.stack.client.post(f"/v1{path}", json={}).status_code == 401
    assert len(_stored(people, space_id)) == 16
    assert people.actions(space_id) == before
    assert alice.categories(space_id)["expense"][0] == groceries


def test_categories_never_cross_between_spaces(people: People) -> None:
    alice = people.add("alice")
    home_id, holiday_id = alice.family("Home"), alice.family("Holiday")
    pets = _add(alice, home_id, "Pets").json()
    assert "Pets" not in _names(alice.categories(holiday_id), "expense")
    # A category of another space is not found under this one.
    assert_problem(
        alice.call(
            "PATCH", f"/spaces/{holiday_id}/categories/{pets['id']}", {"version": 1, "name": "X"}
        ),
        404,
        "not-found",
    )
    assert_problem(_archive(alice, holiday_id, pets["id"]), 404, "not-found")
    assert_problem(_archive(alice, home_id, str(uuid.uuid4())), 404, "not-found")
    home = {c["id"] for kind in ("expense", "income") for c in alice.categories(home_id)[kind]}
    holiday = {
        c["id"] for kind in ("expense", "income") for c in alice.categories(holiday_id)[kind]
    }
    assert not home & holiday


def test_an_archived_space_accepts_no_category_change(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    groceries = alice.categories(space_id)["expense"][0]
    _archive_space(people, space_id, alice)
    before = people.actions(space_id)
    assert_problem(_add(alice, space_id, "Pets"), 409, "space-archived")
    assert_problem(
        alice.call(
            "PATCH",
            f"/spaces/{space_id}/categories/{groceries['id']}",
            {"version": 1, "name": "Food"},
        ),
        409,
        "space-archived",
    )
    assert_problem(_archive(alice, space_id, groceries["id"]), 409, "space-archived")
    assert [row.name for row in _stored(people, space_id) if row.archived_at is None][0:1] == [
        "Groceries"
    ]
    assert len(_stored(people, space_id)) == 16
    assert people.actions(space_id) == before
    assert _shape(alice.categories(space_id)) == SEEDED  # still readable


def test_nothing_deletes_or_restores_a_category(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    groceries = alice.categories(space_id)["expense"][0]
    path = f"/spaces/{space_id}/categories/{groceries['id']}"
    assert alice.call("DELETE", path).status_code == 405
    assert alice.call("PUT", path, {"name": "Food"}).status_code == 405
    assert alice.post(f"{path}/restore").status_code == 404
    assert alice.post(f"{path}/unarchive").status_code == 404
    assert alice.call("DELETE", f"/spaces/{space_id}/categories").status_code == 405
    assert alice.categories(space_id)["expense"][0] == groceries


# ---------------------------------------------------------------- names (C43) and C44


def test_active_names_are_unique_per_space_and_type_whatever_the_case(people: People) -> None:
    alice = people.add("alice")
    home_id, holiday_id = alice.family("Home"), alice.family("Holiday")
    path = f"/spaces/{home_id}/categories"
    pets = _add(alice, home_id, "Pets").json()
    for name in ("Pets", "PETS", "pets", " pEtS ", "Groceries", "groceries"):
        assert_problem(_add(alice, home_id, name), 409, "category-name-taken")
    # On rename as well.
    for name in ("GROCERIES", "transport"):
        refused = alice.call("PATCH", f"{path}/{pets['id']}", {"version": 1, "name": name})
        assert_problem(refused, 409, "category-name-taken")
    assert (
        alice.call("PATCH", f"{path}/{pets['id']}", {"version": 1, "name": "PETS"}).json()["name"]
        == "PETS"
    )  # its own name in another case

    # The other type and another space accept the same name.
    assert _add(alice, home_id, "Pets", "income").status_code == 201
    assert _add(alice, holiday_id, "Pets").status_code == 201
    assert _add(alice, home_id, "Gifts received").status_code == 201  # an income name

    # An archived name no longer blocks an active one.
    assert _archive(alice, home_id, pets["id"]).status_code == 200
    again = _add(alice, home_id, "pets")
    assert again.status_code == 201, again.text
    assert_problem(_add(alice, home_id, "Pets"), 409, "category-name-taken")
    stored = people.rows(
        "SELECT name, archived_at IS NOT NULL FROM app.categories"
        " WHERE space_id = :id AND kind = 'expense' AND lower(name) = 'pets' ORDER BY created_at",
        id=home_id,
    )
    assert [tuple(row) for row in stored] == [("PETS", True), ("pets", False)]


def test_two_simultaneous_requests_for_one_name_give_one_category(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda name: _add(alice, space_id, name), ["Pets", "PETS"]))
    assert sorted(response.status_code for response in responses) == [201, 409]
    (lost,) = [response for response in responses if response.status_code == 409]
    assert_problem(lost, 409, "category-name-taken")
    ((count,),) = people.rows(
        "SELECT count(*) FROM app.categories WHERE space_id = :id AND lower(name) = 'pets'",
        id=space_id,
    )
    assert count == 1
    assert people.actions(space_id).count(("category", "create", "user")) == 1


def test_the_last_active_category_of_a_type_cannot_be_archived(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    income = alice.categories(space_id)["income"]
    assert income[-1]["domain_key"] == "other_income"
    # "Other income" has no special protection while another one is active.
    assert _archive(alice, space_id, income[-1]["id"]).status_code == 200
    for category in income[1:-1]:
        assert _archive(alice, space_id, category["id"]).status_code == 200
    last = income[0]
    before = people.actions(space_id)
    refused = _archive(alice, space_id, last["id"])
    assert_problem(refused, 409, "last-active-category")
    assert people.actions(space_id) == before
    assert alice.categories(space_id)["income"] == [last]
    assert len(alice.categories(space_id)["expense"]) == 12  # counted per type

    # A new one frees the last one.
    assert _add(alice, space_id, "Side jobs", "income").status_code == 201
    assert _archive(alice, space_id, last["id"]).status_code == 200
    assert _names(alice.categories(space_id), "income") == ["Side jobs"]
    other = alice.categories(space_id)["expense"][-1]
    assert other["domain_key"] == "other_expenses"
    assert _archive(alice, space_id, other["id"]).status_code == 200


def _wait_for_advisory_wait(owner: Engine, timeout: float = 10.0) -> None:
    """Until some backend waits for an advisory lock (the archive guard of the trigger)."""
    deadline = time.monotonic() + timeout
    with owner.connect() as connection:
        while time.monotonic() < deadline:
            waiting = connection.execute(
                text(
                    "SELECT count(*) FROM pg_catalog.pg_locks"
                    " WHERE locktype = 'advisory' AND NOT granted"
                )
            ).scalar_one()
            if waiting:
                return
            connection.rollback()
            time.sleep(0.01)
    raise AssertionError("nothing started waiting for an advisory lock")


def _leave_two_income_categories(alice: Person, space_id: str) -> list[dict[str, Any]]:
    income = alice.categories(space_id)["income"]
    for category in income[2:]:
        assert _archive(alice, space_id, category["id"]).status_code == 200
    return income[:2]


def _archive_in(connection: Any, person: Person, category_id: str) -> None:
    """What an archive request does, in an open transaction."""
    connection.execute(
        text("SELECT set_config('pebble.user_id', :id, true)"), {"id": str(person.id)}
    )
    updated = connection.execute(
        text(
            "UPDATE app.categories SET archived_at = now(), archived_by = :by, updated_by = :by,"
            " version = version + 1 WHERE id = :id AND archived_at IS NULL"
        ),
        {"by": person.id, "id": category_id},
    ).rowcount
    assert updated == 1


def test_an_archive_waiting_for_the_other_last_category_is_refused_when_that_commits(
    people: People,
) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    first, second = _leave_two_income_categories(alice, space_id)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.begin() as connection:
            _archive_in(connection, alice, first["id"])
            pending = pool.submit(_archive, alice, space_id, second["id"])
            _wait_for_advisory_wait(people.owner)
        refused = pending.result()
    assert_problem(refused, 409, "last-active-category")
    assert alice.categories(space_id)["income"] == [second]


def test_an_archive_waiting_for_the_other_last_category_succeeds_when_that_rolls_back(
    people: People,
) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    first, second = _leave_two_income_categories(alice, space_id)
    with ThreadPoolExecutor(1) as pool:
        with people.owner.connect() as connection:
            _archive_in(connection, alice, first["id"])
            pending = pool.submit(_archive, alice, space_id, second["id"])
            _wait_for_advisory_wait(people.owner)
            connection.rollback()
        archived = pending.result()
    assert (archived.status_code, archived.json()["archived"]) == (200, True)
    assert alice.categories(space_id)["income"] == [first]


def test_two_simultaneous_archives_never_leave_a_type_empty(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    pair = _leave_two_income_categories(alice, space_id)
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda c: _archive(alice, space_id, c["id"]), pair))
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert len(alice.categories(space_id)["income"]) == 1


# ------------------------------------------------------- order of the list (C47, C52)


def test_the_four_most_recently_used_categories_of_each_type_come_first(people: People) -> None:
    alice, bob = people.add("alice"), people.add("bob")
    space_id = alice.family()
    _join(alice, bob, space_id)
    other_id = alice.family("Holiday")
    wallet = alice.wallet(space_id)["id"]
    other_wallet = alice.wallet(other_id)["id"]
    catalogue = [category["domain_key"] for category in alice.categories(space_id)["expense"]]

    # Five distinct expense categories, the first of them used again in between.
    for domain_key in ("travel", "groceries", "shopping", "travel", "housing", "education"):
        alice.spend(space_id, wallet, domain_key=domain_key)
    # Another member's use and use in another space do not count.
    bob.spend(space_id, wallet, domain_key="entertainment")
    alice.spend(other_id, other_wallet, domain_key="health")

    def order(person: Person, kind: str = "expense") -> list[tuple[str, bool]]:
        return [(c["domain_key"], c["recently_used"]) for c in person.categories(space_id)[kind]]

    recent = ["education", "housing", "travel", "shopping"]  # latest first; groceries is fifth
    rest = [key for key in catalogue if key not in recent]
    assert order(alice) == [(key, True) for key in recent] + [(key, False) for key in rest]
    assert order(alice) == order(alice)  # the same on every read
    assert order(bob)[0] == ("entertainment", True)
    assert [key for key, used in order(bob) if used] == ["entertainment"]
    # Income is ranked separately: nothing used yet, so catalogue order.
    assert order(alice, "income") == [
        (key, False) for key in ("salary", "allowance", "gifts_received", "other_income")
    ]

    # Four recent income categories do not reduce the four recent expense categories.
    for domain_key in ("other_income", "salary", "allowance", "gifts_received"):
        alice.earn(space_id, wallet, domain_key=domain_key)
    assert order(alice, "income") == [
        (key, True) for key in ("gifts_received", "allowance", "salary", "other_income")
    ]
    assert [key for key, used in order(alice) if used] == recent

    # An archived category is skipped and does not take one of the four places.
    housing = alice.category(space_id, "housing")
    assert _archive(alice, space_id, housing).status_code == 200
    recent_now = ["education", "travel", "shopping", "groceries"]
    rest_now = [key for key in catalogue if key not in recent_now and key != "housing"]
    assert order(alice) == [(key, True) for key in recent_now] + [(key, False) for key in rest_now]


def test_added_categories_follow_the_seeded_ones_oldest_first(people: People) -> None:
    alice = people.add("alice")
    space_id = alice.family()
    for name in ("Zebra", "Apple", "Mango"):
        assert _add(alice, space_id, name).status_code == 201
    expense = alice.categories(space_id)["expense"]
    assert [c["name"] for c in expense[:12]] == [s["name"] for s in SEEDED[:12]]
    assert [c["name"] for c in expense[12:]] == ["Zebra", "Apple", "Mango"]  # not by name
    # A used added category moves to the front like any other.
    wallet = alice.wallet(space_id)["id"]
    body = alice.transaction_body(wallet, expense[13]["id"], "5")
    assert alice.post(f"/spaces/{space_id}/transactions", body).status_code == 201
    listed = alice.categories(space_id)["expense"]
    assert (listed[0]["name"], listed[0]["recently_used"]) == ("Apple", True)
    assert [c["name"] for c in listed[-2:]] == ["Zebra", "Mango"]
