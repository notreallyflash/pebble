"""Profiles, spaces and API-level isolation (M4), beyond the end-to-end journey."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from sqlalchemy import text

from app.auth.maintenance import purge_batch
from tests.auth_support import insert_account
from tests.b3_support import B3Stack
from tests.spaces_support import People, assert_problem


def _family(name: str = "Home", currency: str = "EUR", key: str | None = None) -> dict[str, Any]:
    return {
        "client_request_id": key or str(uuid.uuid4()),
        "name": name,
        "primary_currency": currency,
    }


# ------------------------------------------------------------------------ profile


def test_registration_creates_exactly_one_profile_with_the_account(people: People) -> None:
    stack = people.stack
    email = stack.email("profile")
    stack.register(email)
    account_id = stack.account_id(email)
    stack.register(email)  # a second request finds the account and adds nothing
    rows = people.rows(
        "SELECT status, display_name, preferred_display_currency, version FROM app.profiles"
        " WHERE id = :id",
        id=account_id,
    )
    assert [tuple(row) for row in rows] == [("active", None, None, 1)]
    assert people.rows("SELECT 1 FROM app.spaces WHERE created_by = :id", id=account_id) == []


def test_purging_an_unverified_account_removes_its_profile(
    people: People, b3: B3Stack, foreign_rows_fenced: None
) -> None:
    ids = {}
    with b3.db.begin() as connection:
        for name, verified, age in (("old", False, 8), ("young", False, 1), ("kept", True, 90)):
            account_id = uuid.uuid4()
            connection.execute(
                text(
                    "INSERT INTO app_auth.accounts (id, email, status, created_at,"
                    " email_verified_at) VALUES (:id, :email, 'active',"
                    " now() - make_interval(days => :age), CASE WHEN :verified THEN now() END)"
                ),
                {"id": account_id, "email": b3.email(name), "age": age, "verified": verified},
            )
            connection.execute(text("SELECT app.register_profile(:id)"), {"id": account_id})
            ids[name] = account_id
            people.ids.append(account_id)
    assert purge_batch(b3.engine, "unverified_accounts") == 1
    left = people.rows("SELECT id FROM app.profiles WHERE id = ANY(:ids)", ids=list(ids.values()))
    assert {row.id for row in left} == {ids["young"], ids["kept"]}


def test_the_purge_function_refuses_a_profile_whose_account_exists(people: People) -> None:
    alice = people.add("alice")
    with people.stack.db.begin() as connection:
        connection.execute(
            text("SELECT app.purge_unused_profiles(CAST(:ids AS uuid[]))"), {"ids": [alice.id]}
        )
    assert alice.get("/me/profile").status_code == 200


def test_profile_changes_only_what_was_sent_and_rejects_a_stale_version(people: People) -> None:
    alice = people.add("alice")
    first = alice.call(
        "PATCH",
        "/me/profile",
        {"version": 1, "display_name": "  Alice  ", "preferred_display_currency": "EUR"},
    )
    assert first.json() | {"id": ""} == {
        "id": "", "display_name": "Alice", "preferred_display_currency": "EUR", "version": 2,
    }  # fmt: skip
    stale = alice.call("PATCH", "/me/profile", {"version": 1, "display_name": "Old tab"})
    assert_problem(stale, 409, "stale-version")
    cleared = alice.call("PATCH", "/me/profile", {"version": 2, "preferred_display_currency": None})
    assert (cleared.json()["display_name"], cleared.json()["preferred_display_currency"]) == (
        "Alice",
        None,
    )


@pytest.mark.parametrize(
    "body",
    [
        {"version": 1},
        {"version": 1, "display_name": "   "},
        {"version": 1, "display_name": "x" * 101},
        {"version": 1, "display_name": "a\u202eb"},
        {"version": 1, "display_name": "a\nb"},
        {"version": 1, "preferred_display_currency": "eur"},
        {"version": 1, "preferred_display_currency": "XXX"},
        {"version": 1, "display_name": "A", "status": "deleted"},
        {"display_name": "A"},
    ],
)
def test_invalid_profile_changes_are_refused(people: People, body: dict[str, Any]) -> None:
    alice = people.add("alice")
    assert alice.call("PATCH", "/me/profile", body).status_code == 422
    assert alice.get("/me/profile").json()["version"] == 1


# ------------------------------------------------------------------ personal space


def test_personal_space_needs_a_chosen_currency_and_is_created_once(people: People) -> None:
    alice = people.add("alice")
    for body in ({}, {"primary_currency": None}, {"primary_currency": "ABC"}):
        assert alice.post("/me/personal-space", body).status_code == 422
    first = alice.post("/me/personal-space", {"primary_currency": "EUR"})
    again = alice.post("/me/personal-space", {"primary_currency": "USD"})
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json() == first.json()  # the first choice stands
    assert people.actions(first.json()["id"]) == [("space", "create", "user")]


def test_simultaneous_first_calls_create_one_personal_space(people: People) -> None:
    alice = people.add("alice")
    with ThreadPoolExecutor(2) as pool:
        responses = list(
            pool.map(
                lambda currency: alice.post("/me/personal-space", {"primary_currency": currency}),
                ("EUR", "USD"),
            )
        )
    assert sorted(r.status_code for r in responses) == [200, 201]
    assert responses[0].json() == responses[1].json()
    assert len(alice.get("/me/spaces").json()["spaces"]) == 1


# ------------------------------------------------------------------- family spaces


def test_repeating_a_family_space_request_writes_nothing(people: People) -> None:
    alice, bob = people.add("alice"), people.add("bob")
    body = _family()
    first, again = alice.post("/spaces", body), alice.post("/spaces", body)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.headers["Idempotent-Replayed"] == "true"
    assert again.json() == first.json()
    assert_problem(alice.post("/spaces", {**body, "name": "Other"}), 409, "idempotency-key-reuse")
    assert people.actions(first.json()["id"]) == [("space", "create", "user")]
    # Keys belong to their user: the same key from someone else is a new space.
    other = bob.post("/spaces", body)
    assert other.status_code == 201
    assert other.json()["id"] != first.json()["id"]


def test_a_user_can_own_several_family_spaces_with_different_currencies(people: People) -> None:
    alice = people.add("alice")
    alice.family("Home", "EUR")
    alice.family("Holiday", "ISK")
    listed = alice.get("/me/spaces").json()["spaces"]
    assert [(s["name"], s["primary_currency"]) for s in listed] == [
        ("Home", "EUR"),
        ("Holiday", "ISK"),
    ]


def test_every_route_needs_a_session(people: People) -> None:
    space_id, token = uuid.uuid4(), "A" * 43
    for method, path in (
        ("GET", "/me/profile"),
        ("PATCH", "/me/profile"),
        ("GET", "/me/spaces"),
        ("POST", "/me/personal-space"),
        ("POST", "/spaces"),
        ("GET", f"/spaces/{space_id}"),
        ("GET", f"/spaces/{space_id}/members"),
        ("GET", f"/spaces/{space_id}/invitations"),
        ("POST", f"/spaces/{space_id}/invitations"),
        ("DELETE", f"/spaces/{space_id}/invitations/{space_id}"),
        ("POST", f"/spaces/{space_id}/invitations/{space_id}/reissue"),
        ("GET", f"/invitations/{token}"),
        ("POST", f"/invitations/{token}/accept"),
        ("POST", f"/invitations/{token}/decline"),
    ):
        response = people.stack.client.request(method, f"/v1{path}", json={})
        assert response.status_code == 401, (method, path, response.text)


# ---------------------------------------------------------------------- isolation


def test_an_outsider_and_a_former_member_get_404_everywhere(people: People) -> None:
    alice, bob, dave = (people.add(name) for name in ("alice", "bob", "dave"))
    dave.family("Elsewhere")  # owning another space gives no access here
    space_id = alice.family()
    invitation_id, token = alice.invite(space_id, bob.email)
    assert bob.post(f"/invitations/{token}/accept").status_code == 200
    assert bob.get(f"/spaces/{space_id}").status_code == 200
    people.end_membership(space_id, bob)
    before = people.actions(space_id)

    home = f"/spaces/{space_id}"
    invitation = {"client_request_id": str(uuid.uuid4()), "email": "x@example.com"}
    for person in (bob, dave):
        for method, path, body in (
            ("GET", home, None),
            ("GET", f"{home}/members", None),
            ("GET", f"{home}/invitations", None),
            ("POST", f"{home}/invitations", invitation),
            ("DELETE", f"{home}/invitations/{invitation_id}", None),
            ("POST", f"{home}/invitations/{invitation_id}/reissue", None),
        ):
            assert_problem(person.call(method, path, body), 404, "not-found")
        assert space_id not in {s["id"] for s in person.get("/me/spaces").json()["spaces"]}
    assert people.actions(space_id) == before


def test_an_owner_cannot_reach_an_invitation_through_another_space(people: People) -> None:
    alice, dave = people.add("alice"), people.add("dave")
    invitation_id, _token = alice.invite(alice.family(), "guest@example.com")
    elsewhere = f"/spaces/{dave.family()}/invitations/{invitation_id}"
    assert_problem(dave.call("DELETE", elsewhere), 404, "not-found")
    assert_problem(dave.post(f"{elsewhere}/reissue"), 404, "not-found")
    ((status,),) = people.rows("SELECT status FROM app.invitations WHERE id = :i", i=invitation_id)
    assert status == "pending"


def test_member_names_come_without_contact_details(people: People) -> None:
    alice, bob = people.add("alice"), people.add("bob")
    space_id = alice.family()
    bob.post(f"/invitations/{alice.invite(space_id, bob.email)[1]}/accept")
    response = bob.get(f"/spaces/{space_id}/members")
    assert set(response.json()["members"][0]) == {"profile_id", "display_name", "role", "joined_at"}
    assert alice.email not in response.text


def test_register_profile_needs_an_account_and_is_repeatable(people: People) -> None:
    with people.stack.db.begin() as connection:
        unknown = uuid.uuid4()
        connection.execute(text("SELECT app.register_profile(:id)"), {"id": unknown})
        account_id = insert_account(connection, email=people.stack.email("twice"))
        people.ids.append(account_id)
        for _ in range(2):
            connection.execute(text("SELECT app.register_profile(:id)"), {"id": account_id})
    found = people.rows("SELECT id FROM app.profiles WHERE id = ANY(:i)", i=[unknown, account_id])
    assert [row.id for row in found] == [account_id]
