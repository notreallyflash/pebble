"""The M4 journey through the API only: two people register, open personal spaces, share a
family space through an invitation, and a third person sees none of it.

Registration, email verification, password creation and sign-in are the real T3 flows (the
link token is re-derived as the email dispatcher would). Web sessions are used throughout, so
cookies and CSRF are part of the journey.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from app.auth.transport import SESSION_COOKIE
from tests.auth_support import PASSWORD
from tests.b3_support import WEB, B3Stack
from tests.spaces_support import People, assert_problem


class Browser:
    """One person's browser: their own cookie, CSRF token and Origin header."""

    def __init__(self, people: People, name: str) -> None:
        self.stack: B3Stack = people.stack
        self.email = self.stack.email(name)
        assert self.stack.register(self.email).status_code == 202
        account_id = self.stack.account_id(self.email)
        people.ids.append(account_id)
        self.id = str(account_id)
        link = self.stack.live_token(account_id, "email_verification")
        assert self.stack.create_password(link).status_code in (200, 201, 204)
        self.stack.client.cookies.clear()
        signed_in = self.stack.post("/web/sign-in", {"email": self.email, "password": PASSWORD})
        assert signed_in.status_code == 200, signed_in.text
        self.csrf = signed_in.json()["csrf_token"]
        self.cookie = signed_in.cookies[SESSION_COOKIE]
        self.stack.client.cookies.clear()

    def call(
        self, method: str, path: str, body: dict[str, Any] | None = None, *, csrf: bool = True
    ) -> httpx.Response:
        headers = {**WEB, "Cookie": f"{SESSION_COOKIE}={self.cookie}"}
        if csrf:
            headers["X-CSRF-Token"] = self.csrf
        response: httpx.Response = self.stack.client.request(
            method, f"/v1{path}", json=body, headers=headers
        )
        return response


def test_from_registration_to_a_shared_family_space(people: People) -> None:
    alice, bob, dave = (Browser(people, name) for name in ("alice", "bob", "dave"))

    # Registration created the profile and no space: the currency is the user's choice.
    profile = alice.call("GET", "/me/profile").json()
    assert profile == {
        "id": alice.id, "display_name": None, "preferred_display_currency": None, "version": 1,
    }  # fmt: skip
    assert alice.call("GET", "/me/spaces").json() == {"spaces": []}
    named = alice.call("PATCH", "/me/profile", {"version": 1, "display_name": "Alice"})
    assert (named.status_code, named.json()["display_name"]) == (200, "Alice")

    personal = {}
    for person, currency in ((alice, "EUR"), (bob, "GBP"), (dave, "SEK")):
        created = person.call("POST", "/me/personal-space", {"primary_currency": currency})
        assert created.status_code == 201, created.text
        assert created.json() | {"id": "", "created_at": ""} == {
            "id": "", "created_at": "", "type": "personal", "name": "Personal",
            "primary_currency": currency, "currency_locked": False, "role": "owner",
            "archived": False, "version": 1,
        }  # fmt: skip
        personal[person.id] = created.json()["id"]

    # A cookie session without its CSRF token changes nothing.
    request = {"client_request_id": str(uuid.uuid4()), "name": "Home", "primary_currency": "EUR"}
    assert alice.call("POST", "/spaces", request, csrf=False).status_code == 403
    family = alice.call("POST", "/spaces", request)
    assert (family.status_code, family.json()["role"]) == (201, "owner")
    home = f"/spaces/{family.json()['id']}"

    invited = alice.call(
        "POST",
        f"{home}/invitations",
        {"client_request_id": str(uuid.uuid4()), "email": bob.email.upper()},
    )
    assert invited.status_code == 201, invited.text
    link = f"/invitations/{invited.json()['token']}"

    # An invitation is not access; and the link is useless to anyone else.
    assert_problem(bob.call("GET", home), 404, "not-found")
    assert_problem(dave.call("GET", link), 403, "invitation-email-mismatch")
    assert_problem(dave.call("POST", f"{link}/accept"), 403, "invitation-email-mismatch")

    preview = bob.call("GET", link).json()
    assert preview | {"expires_at": ""} == {
        "space_name": "Home", "invited_by_name": "Alice", "status": "pending", "expires_at": "",
    }  # fmt: skip
    accepted = bob.call("POST", f"{link}/accept")
    assert (accepted.status_code, accepted.json()["role"]) == (200, "member")

    spaces = bob.call("GET", "/me/spaces").json()["spaces"]
    assert [(s["type"], s["name"], s["role"]) for s in spaces] == [
        ("personal", "Personal", "owner"),
        ("family", "Home", "member"),
    ]
    members = bob.call("GET", f"{home}/members").json()["members"]
    assert [(m["profile_id"], m["display_name"], m["role"]) for m in members] == [
        (alice.id, "Alice", "owner"),
        (bob.id, None, "member"),
    ]

    # Sharing a family space opens neither personal space, and Dave sees nothing at all.
    for viewer, other in ((bob, alice), (alice, bob), (dave, alice), (dave, bob)):
        path = f"/spaces/{personal[other.id]}"
        assert_problem(viewer.call("GET", path), 404, "not-found")
        assert_problem(viewer.call("GET", f"{path}/members"), 404, "not-found")
    for path in (home, f"{home}/members", f"{home}/invitations"):
        assert_problem(dave.call("GET", path), 404, "not-found")
    assert_problem(bob.call("GET", f"{home}/invitations"), 403, "owner-required")
