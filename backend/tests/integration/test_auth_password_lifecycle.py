"""Password reset request and completion, and change password while signed in (T3 B3).

Real local stack (see ``tests.b3_support``). Concurrency is in ``test_auth_lifecycle_races``.
"""

from __future__ import annotations

import hashlib
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import event, text

from app.auth.breach import BreachResult
from app.auth.crypto import csrf_token, new_session_token
from app.auth.transport import SESSION_COOKIE
from tests.auth_support import PASSWORD, insert_account, issue_session
from tests.b3_support import NEW_PASSWORD, WEB, WEB_ORIGIN, B3Stack, Captured, insert_token

ACCEPTED_RESET = {
    "status": "accepted",
    "detail": "If the address has an account, a reset link is on its way.",
}
INVALID_TOKEN = {
    "type": "urn:pebble:problem:invalid-token",
    "title": "Invalid or expired link",
    "status": 400,
}


def _account(b3: B3Stack, *, verified: bool = True, status: str = "active") -> tuple[Any, str]:
    email = b3.email()
    with b3.db.begin() as connection:
        account_id = insert_account(connection, email=email, verified=verified, status=status)
    return account_id, email


def _request_reset(b3: B3Stack, email: str) -> Any:
    return b3.post("/password-resets", {"email": email})


def _complete(b3: B3Stack, token: str, password: str = NEW_PASSWORD) -> Any:
    return b3.post("/password-resets/complete", {"token": token, "password": password})


def _web_sign_in(b3: B3Stack, email: str, password: str = PASSWORD) -> Any:
    return b3.client.post(
        "/v1/auth/web/sign-in", json={"email": email, "password": password}, headers=WEB
    )


# ------------------------------------------------------------------ reset request


def test_known_unknown_and_invalid_addresses_get_the_same_202(b3: B3Stack) -> None:
    account_id, email = _account(b3)
    responses = [
        _request_reset(b3, address)
        for address in (email, b3.email(), "not an address", email.upper())
    ]
    assert {(r.status_code, r.text) for r in responses} == {(202, responses[0].text)}
    assert responses[0].json() == ACCEPTED_RESET
    assert all(r.headers["cache-control"] == "no-store" for r in responses)
    tokens = b3.tokens(account_id, "password_reset")
    assert len(tokens) == 2 and tokens[0].superseded_at is not None
    live = tokens[1]
    assert live.expires_at - live.created_at == timedelta(minutes=30)
    assert [(r.template, r.token_id) for r in b3.outbox(account_id)] == [
        ("reset_password", tokens[0].id),
        ("reset_password", live.id),
    ]
    # No password work at all on this route.
    assert b3.hasher.calls == [] and b3.breach.calls == 0


def test_disabled_accounts_get_no_link_and_unverified_ones_do(b3: B3Stack) -> None:
    disabled_id, disabled = _account(b3, status="disabled")
    unverified_id, unverified = _account(b3, verified=False)
    assert _request_reset(b3, disabled).status_code == 202
    assert _request_reset(b3, unverified).status_code == 202
    assert b3.tokens(disabled_id) == [] and b3.outbox(disabled_id) == []
    assert [r.template for r in b3.outbox(unverified_id)] == ["reset_password"]


def test_reset_requests_are_limited_per_email(b3: B3Stack) -> None:
    _account_id, email = _account(b3)
    for _ in range(3):
        assert _request_reset(b3, email).status_code == 202
    assert _request_reset(b3, email).status_code == 429
    unknown = b3.email()
    for _ in range(3):
        assert _request_reset(b3, unknown).status_code == 202
    assert _request_reset(b3, unknown).status_code == 429  # same behaviour when unknown


# ------------------------------------------------------------------ reset completion


def test_a_reset_replaces_the_password_verifies_and_signs_out_everywhere(
    b3: B3Stack, captured: Captured
) -> None:
    account_id, email = _account(b3, verified=False)
    with b3.db.begin() as connection:
        connection.execute(
            text("UPDATE app_auth.accounts SET email_verified_at = now() WHERE id = :id"),
            {"id": account_id},
        )
        web = issue_session(connection, account_id, "web")
        android = issue_session(connection, account_id, "android")
        connection.execute(
            text("UPDATE app_auth.accounts SET email_verified_at = NULL WHERE id = :id"),
            {"id": account_id},
        )
    before = b3.account(email)
    assert _request_reset(b3, email).status_code == 202
    token = b3.live_token(account_id, "password_reset")

    response = _complete(b3, token)
    assert response.status_code == 204, response.text
    assert "set-cookie" not in response.headers
    after = b3.account(email)
    assert after.version == before.version + 1
    assert after.password_hash != before.password_hash
    assert after.password_hash.startswith("$argon2id$")
    assert after.email_verified_at is not None  # the link proved control of the address
    sessions = b3.sessions(account_id)
    assert len(sessions) == 2
    assert {s.revoked_reason for s in sessions} == {"password_reset"}
    assert all(row.consumed_at or row.superseded_at for row in b3.tokens(account_id))
    assert b3.outbox(account_id)[-1].template == "password_changed"
    # The old sessions and password no longer work; the new password does.
    assert (
        b3.client.get(
            "/v1/auth/session", headers={"Authorization": f"Bearer {android}"}
        ).status_code
        == 401
    )
    assert web not in b3.client.cookies.values()
    assert _web_sign_in(b3, email).status_code == 401
    assert _web_sign_in(b3, email, NEW_PASSWORD).status_code == 200
    # Single use.
    again = _complete(b3, token, "yet another long passphrase")
    assert (again.status_code, again.json()) == (400, INVALID_TOKEN)
    names = [e["event"] for e in captured.events]
    assert "auth.reset.completed" in names and "auth.session.revoked" in names


def test_a_reset_that_creates_the_first_password_sends_no_changed_notice(b3: B3Stack) -> None:
    """A pending registration has no password: the reset link proves the address, creates
    the first one and cancels the verification link."""
    email = b3.email()
    assert b3.register(email).status_code == 202
    account_id = b3.account_id(email)
    verification = b3.live_token(account_id, "email_verification")
    assert _request_reset(b3, email).status_code == 202
    assert _complete(b3, b3.live_token(account_id, "password_reset")).status_code == 204
    account = b3.account(email)
    assert account.version == 1 and account.email_verified_at is not None
    assert [r.template for r in b3.outbox(account_id)] == ["verify_email", "reset_password"]
    assert b3.create_password(verification).status_code == 400
    assert _web_sign_in(b3, email).status_code == 401
    assert _web_sign_in(b3, email, NEW_PASSWORD).status_code == 200


def test_every_unusable_reset_token_gets_the_same_answer_without_hashing(b3: B3Stack) -> None:
    account_id, email = _account(b3)
    assert _request_reset(b3, email).status_code == 202
    superseded = b3.live_token(account_id, "password_reset")
    assert _request_reset(b3, email).status_code == 202
    live = b3.live_token(account_id, "password_reset")
    key = b3.runtime.email_token_key
    with b3.db.begin() as connection:
        _id, verification = insert_token(connection, key, account_id, "email_verification")
    other_id, other_email = _account(b3)
    with b3.db.begin() as connection:
        _id, expired = insert_token(
            connection,
            key,
            other_id,
            "password_reset",
            created_seconds_ago=3600,
            expires_in_seconds=-1,
        )
    cases = {
        "unknown": new_session_token(),
        "malformed": "x" * 43 + "!",
        "superseded": superseded,
        "expired": expired,
        "wrong purpose": verification,
    }
    b3.hasher.calls.clear()
    for name, token in cases.items():
        response = _complete(b3, token)
        assert (response.status_code, response.json()) == (400, INVALID_TOKEN), name
    assert b3.hasher.calls == [] and b3.breach.calls == 0
    # Still usable afterwards: nothing was consumed.
    assert _complete(b3, live).status_code == 204
    consumed = _complete(b3, live)
    assert (consumed.status_code, consumed.json()) == (400, INVALID_TOKEN)
    assert b3.account(other_email).version == 1


def test_a_rejected_new_password_leaves_the_token_usable(b3: B3Stack) -> None:
    account_id, email = _account(b3)
    assert _request_reset(b3, email).status_code == 202
    token = b3.live_token(account_id, "password_reset")
    short = _complete(b3, token, "too short")
    assert (short.status_code, short.json()["reason"]) == (422, "too_short")
    same_as_email = _complete(b3, token, email.upper())
    assert same_as_email.json()["reason"] == "matches_email"
    b3.breach.result = BreachResult.COMPROMISED
    assert _complete(b3, token).json()["reason"] == "compromised"
    assert b3.hasher.calls == []
    b3.breach.result = BreachResult.UNAVAILABLE  # fails open
    assert _complete(b3, token).status_code == 204


def test_a_disabled_account_cannot_complete_a_reset(b3: B3Stack) -> None:
    account_id, email = _account(b3)
    assert _request_reset(b3, email).status_code == 202
    token = b3.live_token(account_id, "password_reset")
    with b3.db.begin() as connection:
        connection.execute(
            text("UPDATE app_auth.accounts SET status = 'disabled' WHERE id = :id"),
            {"id": account_id},
        )
    assert (_complete(b3, token).status_code, b3.account(email).version) == (400, 1)


def test_completion_uses_one_connection_at_a_time_and_none_while_hashing(b3: B3Stack) -> None:
    account_id, email = _account(b3)
    assert _request_reset(b3, email).status_code == 202
    token = b3.live_token(account_id, "password_reset")
    in_use = [0]
    peak = [0]

    def checkout(*_args: Any) -> None:
        in_use[0] += 1
        peak[0] = max(peak[0], in_use[0])

    def checkin(*_args: Any) -> None:
        in_use[0] -= 1

    event.listen(b3.engine, "checkout", checkout)
    event.listen(b3.engine, "checkin", checkin)
    try:
        assert _complete(b3, token).status_code == 204
    finally:
        event.remove(b3.engine, "checkout", checkout)
        event.remove(b3.engine, "checkin", checkin)
    assert peak == [1]
    assert b3.hasher.checked_out == [0] and b3.breach.checked_out == [0]


def test_completion_is_limited_per_ip_before_any_work(b3: B3Stack) -> None:
    for _ in range(30):
        assert _complete(b3, new_session_token()).status_code == 400
    blocked = _complete(b3, new_session_token())
    assert blocked.status_code == 429
    assert b3.hasher.calls == []


# ------------------------------------------------------------------ change password


def _signed_in_web(b3: B3Stack, email: str) -> dict[str, str]:
    response = _web_sign_in(b3, email)
    assert response.status_code == 200, response.text
    return {"Origin": WEB_ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}


def _android_token(b3: B3Stack, email: str) -> str:
    response = b3.client.post(
        "/v1/auth/android/sign-in", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    token: str = response.json()["token"]
    return token


def _change(
    b3: B3Stack, headers: dict[str, str], current: str = PASSWORD, new: str = NEW_PASSWORD
) -> Any:
    return b3.client.put(
        "/v1/auth/password",
        json={"current_password": current, "new_password": new},
        headers=headers,
    )


def test_changing_the_password_keeps_this_session_and_revokes_the_others(
    b3: B3Stack, captured: Captured
) -> None:
    account_id, email = _account(b3)
    bearer = {"Authorization": f"Bearer {_android_token(b3, email)}"}
    headers = _signed_in_web(b3, email)
    before = b3.account(email)
    b3.hasher.calls.clear()
    response = _change(b3, headers)
    assert response.status_code == 204, response.text
    assert response.headers["cache-control"] == "no-store"
    assert b3.hasher.calls == ["verify", "hash"]
    assert b3.hasher.checked_out == [0] * len(b3.hasher.checked_out)
    assert b3.breach.checked_out[-1] == 0
    assert b3.account(email).version == before.version + 1
    sessions = {s.client_type: s for s in b3.sessions(account_id)}
    assert sessions["android"].revoked_reason == "password_change"
    assert sessions["web"].revoked_at is None
    assert b3.client.get("/v1/auth/session").status_code == 200  # cookie still valid
    assert b3.client.get("/v1/auth/session", headers=bearer).status_code == 400  # cookie+bearer
    b3.client.cookies.clear()
    assert b3.client.get("/v1/auth/session", headers=bearer).status_code == 401
    assert b3.outbox(account_id)[-1].template == "password_changed"
    assert _web_sign_in(b3, email).status_code == 401
    assert _web_sign_in(b3, email, NEW_PASSWORD).status_code == 200
    names = [e["event"] for e in captured.events]
    assert "auth.password.changed" in names
    for secret in (PASSWORD, NEW_PASSWORD, email, headers["X-CSRF-Token"]):
        assert secret not in captured.text()


def test_an_android_session_can_change_its_password(b3: B3Stack) -> None:
    _account_id, email = _account(b3)
    bearer = {"Authorization": f"Bearer {_android_token(b3, email)}"}
    assert _change(b3, bearer).status_code == 204
    assert b3.client.get("/v1/auth/session", headers=bearer).status_code == 200


def test_a_wrong_current_password_changes_nothing(b3: B3Stack) -> None:
    _account_id, email = _account(b3)
    headers = _signed_in_web(b3, email)
    response = _change(b3, headers, current="not the current password")
    assert response.status_code == 403
    assert response.json()["type"] == "urn:pebble:problem:current-password-invalid"
    assert b3.account(email).version == 1
    over_long = _change(b3, headers, current="x" * 129)
    assert over_long.status_code == 403
    assert b3.client.get("/v1/auth/session").status_code == 200  # never a 401


@pytest.mark.parametrize(
    ("new", "breach", "reason"),
    [
        ("short", BreachResult.NOT_FOUND, "too_short"),
        ("x" * 129, BreachResult.NOT_FOUND, "too_long"),
        (None, BreachResult.NOT_FOUND, "matches_email"),
        (NEW_PASSWORD, BreachResult.COMPROMISED, "compromised"),
    ],
)
def test_the_new_password_policy_and_breach_check_apply(
    b3: B3Stack, new: str | None, breach: BreachResult, reason: str
) -> None:
    _account_id, email = _account(b3)
    headers = _signed_in_web(b3, email)
    b3.breach.result = breach
    response = _change(b3, headers, new=new if new is not None else email.upper())
    assert (response.status_code, response.json()["reason"]) == (422, reason)
    assert b3.account(email).version == 1


def test_an_unavailable_breach_service_fails_open_for_a_change(b3: B3Stack) -> None:
    _account_id, email = _account(b3)
    headers = _signed_in_web(b3, email)
    b3.breach.result = BreachResult.UNAVAILABLE
    assert _change(b3, headers).status_code == 204


def test_change_password_enforces_the_session_transport_rules(b3: B3Stack) -> None:
    _account_id, email = _account(b3)
    headers = _signed_in_web(b3, email)
    cases = [
        ({"Origin": WEB_ORIGIN}, 403, "csrf-token-invalid"),
        ({"X-CSRF-Token": headers["X-CSRF-Token"]}, 403, "origin-not-allowed"),
        ({**headers, "Origin": "https://evil.example"}, 403, "origin-not-allowed"),
        ({**headers, "Authorization": "Bearer x"}, 400, "ambiguous-credentials"),
    ]
    for case_headers, status, slug in cases:
        response = _change(b3, case_headers)
        assert (response.status_code, response.json()["type"]) == (
            status,
            f"urn:pebble:problem:{slug}",
        ), case_headers
    b3.client.cookies.clear()
    assert _change(b3, {}).status_code == 401
    browser_bearer = {"Origin": WEB_ORIGIN, "Authorization": f"Bearer {new_session_token()}"}
    assert _change(b3, browser_bearer).json()["type"] == "urn:pebble:problem:wrong-transport"
    assert b3.account(email).version == 1
    assert b3.hasher.calls == ["verify"]  # only the sign-in


def test_a_revoked_session_cannot_change_the_password(b3: B3Stack) -> None:
    account_id, email = _account(b3)
    bearer = {"Authorization": f"Bearer {_android_token(b3, email)}"}
    with b3.db.begin() as connection:
        connection.execute(
            text(
                "UPDATE app_auth.sessions SET revoked_at = now(), revoked_reason = 'sign_out'"
                " WHERE account_id = :id"
            ),
            {"id": account_id},
        )
    assert _change(b3, bearer).status_code == 401
    assert b3.account(email).version == 1


def test_change_password_is_limited_per_account(b3: B3Stack) -> None:
    _account_id, email = _account(b3)
    bearer = {"Authorization": f"Bearer {_android_token(b3, email)}"}
    for _ in range(5):
        assert _change(b3, bearer, current="not the current password").status_code == 403
    blocked = _change(b3, bearer)
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    assert b3.account(email).version == 1


def test_the_web_csrf_token_is_unchanged_by_a_password_change(b3: B3Stack) -> None:
    _account_id, email = _account(b3)
    headers = _signed_in_web(b3, email)
    assert _change(b3, headers).status_code == 204
    session = b3.client.get("/v1/auth/session").json()
    assert session["csrf_token"] == headers["X-CSRF-Token"]
    cookie = b3.client.cookies[SESSION_COOKIE]
    digest = hashlib.sha256(cookie.encode()).digest()
    assert csrf_token(b3.runtime.csrf_key, digest) == headers["X-CSRF-Token"]


def test_the_password_route_never_uses_the_request_transaction() -> None:
    """The route authenticates with the header-only credential check, not ``DbSession``
    (whose connection would stay checked out until the response)."""
    from fastapi.routing import iter_route_contexts

    from app.db.session import request_session
    from app.main import create_app

    app = create_app()
    (route,) = [
        context
        for context in iter_route_contexts(app.routes)
        if context.path == "/v1/auth/password"
    ]

    def calls(dependant: Any) -> set[Any]:
        found = {dependant.call}
        for sub in dependant.dependencies:
            found |= calls(sub)
        return found

    assert set(route.methods or ()) == {"PUT"}
    # It does use the header-only credential check, which needs no database.
    from app.auth.runtime import presented_credential

    assert presented_credential in calls(route.dependant)
    assert request_session not in calls(route.dependant)


@pytest.mark.parametrize("transport", ["cookie", "bearer"])
def test_the_password_route_holds_no_connection_during_argon2_or_hibp(
    b3: B3Stack, transport: str
) -> None:
    _account_id, email = _account(b3)
    headers = (
        _signed_in_web(b3, email)
        if transport == "cookie"
        else {"Authorization": f"Bearer {_android_token(b3, email)}"}
    )
    in_use = [0]
    peak = [0]
    during: list[tuple[str, int]] = []

    def checkout(*_args: Any) -> None:
        in_use[0] += 1
        peak[0] = max(peak[0], in_use[0])

    def checkin(*_args: Any) -> None:
        in_use[0] -= 1

    hasher, breach = b3.hasher, b3.breach
    original_verify, original_hash, original_check = hasher.verify, hasher.hash, breach.check

    def verify(stored: str, password: str) -> bool:
        during.append(("verify", in_use[0]))
        return original_verify(stored, password)

    def hash_(password: str) -> str:
        during.append(("hash", in_use[0]))
        return original_hash(password)

    def check(password: str) -> Any:
        during.append(("hibp", in_use[0]))
        return original_check(password)

    hasher.verify, hasher.hash, breach.check = verify, hash_, check  # type: ignore[method-assign]
    event.listen(b3.engine, "checkout", checkout)
    event.listen(b3.engine, "checkin", checkin)
    try:
        assert _change(b3, headers).status_code == 204
    finally:
        event.remove(b3.engine, "checkout", checkout)
        event.remove(b3.engine, "checkin", checkin)
    # The real request engine: nothing checked out during any expensive step, one at a time.
    assert during == [("verify", 0), ("hibp", 0), ("hash", 0)]
    assert peak == [1] and in_use == [0]
