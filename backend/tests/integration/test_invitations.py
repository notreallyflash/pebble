"""Family invitations: create, repeat, accept, decline, revoke, reissue, expiry and races."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app.auth.crypto import token_digest
from tests.spaces_support import People, Person, assert_problem


def _pair(people: People) -> tuple[Person, Person, str]:
    alice, bob = people.add("alice"), people.add("bob")
    return alice, bob, alice.family()


def _statuses(people: People, space_id: str) -> list[str]:
    rows = people.rows(
        "SELECT status FROM app.invitations WHERE space_id = :s ORDER BY created_at, id",
        s=space_id,
    )
    return [row.status for row in rows]


def test_the_token_is_returned_once_and_stored_only_as_a_hash(people: People) -> None:
    alice, bob, space_id = _pair(people)
    body = {"client_request_id": str(uuid.uuid4()), "email": bob.email}
    path = f"/spaces/{space_id}/invitations"
    first, again = alice.post(path, body), alice.post(path, body)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.headers["Idempotent-Replayed"] == "true"
    assert again.json() == {"invitation": first.json()["invitation"], "token": None}
    token = first.json()["token"]
    ((stored, days),) = people.rows(
        "SELECT token_hash, extract(day FROM expires_at - created_at)::int"
        " FROM app.invitations WHERE space_id = :s",
        s=space_id,
    )
    assert (bytes(stored), days) == (token_digest(token), 7)
    listed = alice.get(path)
    assert listed.json() == {"invitations": [first.json()["invitation"]]}
    assert token not in listed.text
    assert_problem(
        alice.post(path, {**body, "email": "other@example.com"}), 409, "idempotency-key-reuse"
    )
    # Audited once, with neither the address nor the token.
    assert people.actions(space_id)[1:] == [("invitation", "create", "user")]
    dump = str(people.rows("SELECT to_jsonb(a) FROM app.audit_log AS a WHERE space_id = :s",
                           s=space_id))  # fmt: skip
    assert bob.email not in dump
    assert token not in dump


def test_who_can_be_invited(people: People) -> None:
    alice, bob, space_id = _pair(people)
    path = f"/spaces/{space_id}/invitations"

    def invite(email: str, where: str = path) -> httpx.Response:
        return alice.post(where, {"client_request_id": str(uuid.uuid4()), "email": email})

    assert_problem(invite(alice.email), 409, "already-member")
    assert invite("not an address").status_code == 422
    _id, token = alice.invite(space_id, bob.email)
    assert_problem(invite(bob.email.upper()), 409, "invitation-pending")
    assert bob.post(f"/invitations/{token}/accept").status_code == 200
    assert_problem(invite(bob.email), 409, "already-member")

    personal = alice.post("/me/personal-space", {"primary_currency": "EUR"}).json()["id"]
    refused = invite("guest@example.com", f"/spaces/{personal}/invitations")
    assert_problem(refused, 409, "personal-space")


def test_a_member_cannot_manage_invitations(people: People) -> None:
    alice, bob, space_id = _pair(people)
    bob.post(f"/invitations/{alice.invite(space_id, bob.email)[1]}/accept")
    invitation_id, _token = alice.invite(space_id, "guest@example.com")
    path = f"/spaces/{space_id}/invitations"
    body = {"client_request_id": str(uuid.uuid4()), "email": "x@example.com"}
    for response in (
        bob.get(path),
        bob.post(path, body),
        bob.call("DELETE", f"{path}/{invitation_id}"),
        bob.post(f"{path}/{invitation_id}/reissue"),
    ):
        assert_problem(response, 403, "owner-required")
    assert _statuses(people, space_id) == ["accepted", "pending"]


@pytest.mark.parametrize("answer", ["", "/accept", "/decline"])
def test_the_link_works_only_for_the_verified_invited_address(people: People, answer: str) -> None:
    alice, _bob, space_id = _pair(people)
    dave, unverified = people.add("dave"), people.add("newcomer", verified=False)
    _id, token = alice.invite(space_id, unverified.email)
    method = "POST" if answer else "GET"
    # An unverified address cannot hold a session at all, even when it is the invited one.
    refused = unverified.call(method, f"/invitations/{token}{answer}")
    assert_problem(refused, 401, "unauthenticated")
    for person in (dave, alice):  # the Owner sent it, but it is not for them
        response = person.call(method, f"/invitations/{token}{answer}")
        assert_problem(response, 403, "invitation-email-mismatch")
        assert "Home" not in response.text
        assert unverified.email not in response.text
    for unknown in ("A" * 43, "short", "%20"):
        assert_problem(dave.call(method, f"/invitations/{unknown}{answer}"), 404, "not-found")
    assert _statuses(people, space_id) == ["pending"]


def test_accepting_twice_returns_the_membership_and_writes_once(people: People) -> None:
    alice, bob, space_id = _pair(people)
    _id, token = alice.invite(space_id, bob.email)
    first, again = (bob.post(f"/invitations/{token}/accept") for _ in range(2))
    assert (first.status_code, again.status_code) == (200, 200)
    assert first.json() == again.json()
    assert people.actions(space_id)[-1] == ("invitation", "accept", "user")
    assert len(people.actions(space_id)) == 3
    assert_problem(bob.post(f"/invitations/{token}/decline"), 409, "invitation-accepted")
    # Once the membership has ended, the used link does not bring it back.
    people.end_membership(space_id, bob)
    assert_problem(bob.post(f"/invitations/{token}/accept"), 409, "invitation-accepted")
    assert_problem(bob.get(f"/spaces/{space_id}"), 404, "not-found")


@pytest.mark.parametrize("status", ["left", "removed"])
def test_a_former_member_rejoins_with_a_new_invitation(people: People, status: str) -> None:
    alice, bob, space_id = _pair(people)
    bob.post(f"/invitations/{alice.invite(space_id, bob.email)[1]}/accept")
    people.end_membership(space_id, bob, status)
    _id, token = alice.invite(space_id, bob.email)
    assert bob.post(f"/invitations/{token}/accept").status_code == 200
    rows = people.rows(
        "SELECT role, status, ended_at FROM app.space_members WHERE space_id = :s"
        " AND profile_id = :p",
        s=space_id,
        p=bob.id,
    )
    assert [tuple(row) for row in rows] == [("member", "active", None)]


def test_declining_gives_no_access_and_allows_a_new_invitation(people: People) -> None:
    alice, bob, space_id = _pair(people)
    _id, token = alice.invite(space_id, bob.email)
    for _ in range(2):
        response = bob.post(f"/invitations/{token}/decline")
        assert (response.status_code, response.json()["status"]) == (200, "declined")
    assert [a for _e, a, _t in people.actions(space_id)] == ["create", "create", "decline"]
    assert_problem(bob.post(f"/invitations/{token}/accept"), 409, "invitation-declined")
    assert_problem(bob.get(f"/spaces/{space_id}"), 404, "not-found")
    alice.invite(space_id, bob.email)
    assert _statuses(people, space_id) == ["declined", "pending"]


def test_revoking_ends_the_link(people: People) -> None:
    alice, bob, space_id = _pair(people)
    invitation_id, token = alice.invite(space_id, bob.email)
    path = f"/spaces/{space_id}/invitations/{invitation_id}"
    assert [alice.call("DELETE", path).status_code for _ in range(2)] == [204, 204]
    assert [a for _e, a, _t in people.actions(space_id)] == ["create", "create", "revoke"]
    assert_problem(bob.post(f"/invitations/{token}/accept"), 409, "invitation-revoked")
    assert_problem(alice.post(f"{path}/reissue"), 409, "invitation-revoked")
    assert bob.get(f"/invitations/{token}").json()["status"] == "revoked"
    _id, fresh = alice.invite(space_id, bob.email)
    assert bob.post(f"/invitations/{fresh}/accept").status_code == 200
    used = f"/spaces/{space_id}/invitations/{_id}"
    assert_problem(alice.call("DELETE", used), 409, "invitation-accepted")


def test_reissuing_replaces_the_link_at_once(people: People) -> None:
    alice, bob, space_id = _pair(people)
    invitation_id, old = alice.invite(space_id, bob.email)
    response = alice.post(f"/spaces/{space_id}/invitations/{invitation_id}/reissue")
    assert response.status_code == 200
    new = response.json()["token"]
    assert new != old
    assert response.json()["invitation"]["id"] == invitation_id
    assert_problem(bob.post(f"/invitations/{old}/accept"), 404, "not-found")
    assert bob.post(f"/invitations/{new}/accept").status_code == 200


def test_an_expired_invitation_is_refused_and_can_be_replaced(people: People) -> None:
    alice, bob, space_id = _pair(people)
    invitation_id, token = alice.invite(space_id, bob.email)
    people.expire(invitation_id)
    path = f"/spaces/{space_id}/invitations"
    assert bob.get(f"/invitations/{token}").json()["status"] == "expired"
    assert alice.get(path).json()["invitations"][0]["status"] == "expired"
    assert _statuses(people, space_id) == ["pending"]  # reading wrote nothing
    for response in (
        bob.post(f"/invitations/{token}/accept"),
        bob.post(f"/invitations/{token}/decline"),
        alice.post(f"{path}/{invitation_id}/reissue"),
        alice.call("DELETE", f"{path}/{invitation_id}"),
    ):
        assert_problem(response, 409, "invitation-expired")
    _id, fresh = alice.invite(space_id, bob.email)
    assert _statuses(people, space_id) == ["expired", "pending"]
    assert ("invitation", "expire", "system") in people.actions(space_id)
    assert bob.post(f"/invitations/{fresh}/accept").status_code == 200


def test_racing_answers_leave_one_consistent_outcome(people: People) -> None:
    alice, bob, space_id = _pair(people)
    for round_number in range(4):
        invitation_id, token = alice.invite(space_id, bob.email)
        revoke = f"/spaces/{space_id}/invitations/{invitation_id}"
        with ThreadPoolExecutor(2) as pool:
            accepted = pool.submit(bob.post, f"/invitations/{token}/accept")
            other = (
                pool.submit(bob.post, f"/invitations/{token}/accept")
                if round_number % 2
                else pool.submit(alice.call, "DELETE", revoke)
            )
        codes = (accepted.result().status_code, other.result().status_code)
        member = bob.get(f"/spaces/{space_id}").status_code == 200
        if round_number % 2:
            assert codes == (200, 200)
            assert member
        else:
            assert codes in ((200, 409), (409, 204))
            assert member is (codes[0] == 200)
        if member:
            people.end_membership(space_id, bob)


def test_a_double_tap_creates_one_space_and_one_invitation(people: People) -> None:
    alice = people.add("alice")

    def twice(path: str, body: dict[str, str]) -> list[httpx.Response]:
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda _: alice.post(path, body), range(2)))
        return sorted(responses, key=lambda response: -response.status_code)

    for _ in range(3):
        key = str(uuid.uuid4())
        created, repeated = twice(
            "/spaces", {"client_request_id": key, "name": "Home", "primary_currency": "EUR"}
        )
        assert (created.status_code, repeated.status_code) == (201, 200)
        assert created.json() == repeated.json()
        space_id = created.json()["id"]
        created, repeated = twice(
            f"/spaces/{space_id}/invitations",
            {"client_request_id": key, "email": "guest@example.com"},
        )
        assert (created.status_code, repeated.status_code) == (201, 200)
        assert repeated.json()["token"] is None
        assert _statuses(people, space_id) == ["pending"]
        assert len(people.actions(space_id)) == 2
