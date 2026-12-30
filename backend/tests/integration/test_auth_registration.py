"""Registration, link check, password creation, resend and the public-route transport rules (T3 B3).

Real local stack: the application's own engine (runtime role through PgBouncer), real
Argon2id (fast parameters; a spy records calls and checked-out connections) and a stub for
the breached-password service. Every account is deleted afterwards (see ``tests.b3_support``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import event as sa_event
from sqlalchemy import text

from app.auth import email_tokens
from app.auth.breach import BreachResult
from app.auth.crypto import new_session_token
from app.auth.email_tokens import TOKEN_LIFETIMES
from app.auth.events import EVENT_FIELDS
from app.auth.passwords import HashingCapacityError
from app.auth.transport import SESSION_COOKIE
from tests.auth_support import PASSWORD, insert_account
from tests.b3_support import (
    NEW_PASSWORD,
    WEB,
    WEB_ORIGIN,
    B3Stack,
    Captured,
    insert_token,
)

ACCEPTED_REGISTRATION = {"status": "accepted", "detail": "Check your inbox to continue."}
ACCEPTED_RESEND = {
    "status": "accepted",
    "detail": "If the address needs verifying, a new link is on its way.",
}
INVALID_TOKEN = {
    "type": "urn:pebble:problem:invalid-token",
    "title": "Invalid or expired link",
    "status": 400,
}


def _live(rows: list[Any]) -> list[Any]:
    return [r for r in rows if r.consumed_at is None and r.superseded_at is None]


def _sign_in(b3: B3Stack, email: str, password: str) -> Any:
    return b3.post("/web/sign-in", {"email": email, "password": password})


# ------------------------------------------------------------------ registration


def test_registration_creates_a_pending_account_atomically_and_never_signs_in(
    b3: B3Stack,
) -> None:
    email = b3.email()
    response = b3.register(email)
    assert response.status_code == 202, response.text
    assert response.json() == ACCEPTED_REGISTRATION
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers

    account = b3.account(email)
    assert account.status == "active" and account.email_verified_at is None
    assert account.password_hash is None and account.version is None  # no credential at all
    (token,) = b3.tokens(account.id)
    assert token.purpose == "email_verification" and len(bytes(token.seed)) == 32
    assert token.expires_at - token.created_at == TOKEN_LIFETIMES["email_verification"]
    assert token.expires_at - token.created_at == timedelta(hours=24)
    emailed = b3.emailed_token(token)
    assert bytes(token.token_hash) == hashlib.sha256(emailed.encode()).digest()
    (intent,) = b3.outbox(account.id)
    assert (intent.template, intent.token_id, intent.status) == (
        "verify_email",
        token.id,
        "pending",
    )
    assert b3.sessions(account.id) == []
    assert b3.hasher.calls == [] and b3.breach.calls == 0


def test_a_registration_with_a_password_is_refused_and_stores_nothing(b3: B3Stack) -> None:
    email = b3.email()
    response = b3.post("/registrations", {"email": email, "password": PASSWORD})
    assert response.status_code == 422
    assert PASSWORD not in response.text and email not in response.text
    assert b3.stored_requests(email) == [] and b3.account(email) is None
    assert b3.hasher.calls == []


def test_the_password_and_usable_tokens_are_never_stored(b3: B3Stack) -> None:
    email = b3.email()
    assert b3.register(email).status_code == 202
    account_id = b3.account_id(email)
    emailed = b3.live_token(account_id, "email_verification")
    assert b3.create_password(emailed).status_code == 204
    with b3.db.begin() as connection:
        dump = " ".join(
            str(row)
            for table in ("accounts", "password_credentials", "account_tokens", "email_outbox")
            for row in connection.execute(
                text(
                    f"SELECT t::text FROM app_auth.{table} AS t"  # noqa: S608 - fixed names
                    " WHERE CAST(row_to_json(t) AS text) LIKE '%' || :id || '%'"
                ),
                {"id": str(account_id)},
            )
        )
    assert str(account_id) in dump
    assert PASSWORD not in dump and emailed not in dump


def test_every_address_gets_the_identical_response_and_the_right_email(b3: B3Stack) -> None:
    new, pending, verified, disabled = (b3.email() for _ in range(4))
    assert b3.register(pending).status_code == 202
    with b3.db.begin() as connection:
        insert_account(connection, email=verified)
        insert_account(connection, email=disabled, status="disabled")
    before = b3.account(verified)
    responses = [
        b3.register(address) for address in (new, pending.upper(), verified.upper(), disabled)
    ]
    for response in responses:
        assert (response.status_code, response.json()) == (202, ACCEPTED_REGISTRATION)
        assert {k: v for k, v in response.headers.items() if k != "date"} == {
            k: v for k, v in responses[0].headers.items() if k != "date"
        }
    assert b3.account(verified) == before  # nothing about the existing account changed

    def templates(email: str) -> list[str]:
        return [row.template for row in b3.outbox(b3.account_id(email))]

    assert templates(new) == ["verify_email"]
    assert templates(pending) == ["verify_email", "verify_email"]  # a fresh link, no dead end
    assert templates(verified) == ["account_exists"]
    assert templates(disabled) == []
    assert b3.outbox(before.id)[0].token_id is None
    assert b3.tokens(before.id) == [] and b3.tokens(b3.account_id(disabled)) == []


def test_registering_again_while_pending_supersedes_the_live_link(b3: B3Stack) -> None:
    email = b3.email()
    assert b3.register(email).status_code == 202
    account_id = b3.account_id(email)
    first = b3.live_token(account_id, "email_verification")
    assert b3.register(email).status_code == 202
    second = b3.live_token(account_id, "email_verification")
    assert first != second and b3.account_id(email) == account_id
    assert b3.check_link(first).status_code == 400
    assert b3.create_password(first).status_code == 400
    assert b3.create_password(second).status_code == 204


def test_signing_in_after_registering_does_not_reveal_whether_an_account_existed(
    b3: B3Stack, captured: Captured
) -> None:
    """Someone registers an address, then tries to sign in: the answer and the hashing work
    are the same whether the address was new, pending or already had an account."""
    new, existing, unverified = b3.email(), b3.email(), b3.email()
    with b3.db.begin() as connection:
        insert_account(connection, email=existing, password=PASSWORD, verified=True)
        # Unverified with a credential: created before registration became email-only.
        insert_account(connection, email=unverified, password=PASSWORD, verified=False)
    probe = "a passphrase the prober picked"
    for email in (new, existing, unverified):
        assert b3.register(email).status_code == 202
    for path in ("/web/sign-in", "/android/sign-in"):
        headers = WEB if path == "/web/sign-in" else {}
        answers = []
        for email in (new, existing, unverified):
            b3.hasher.calls.clear()
            answers.append(b3.post(path, {"email": email, "password": probe}, headers))
            assert len(b3.hasher.calls) == 1  # one Argon2id verification, account or not
        for answer in answers:
            assert answer.status_code == 401
            assert answer.json()["type"] == "urn:pebble:problem:invalid-credentials"
            assert answer.content == answers[0].content
            assert {k: v for k, v in answer.headers.items() if k != "date"} == {
                k: v for k, v in answers[0].headers.items() if k != "date"
            }
    assert b3.sessions(b3.account_id(new)) == []
    reasons = [e.get("reason") for e in captured.events if e["event"] == "auth.sign_in.failed"]
    assert reasons == ["invalid_credentials"] * 6


def test_account_exists_notices_are_limited_per_account_and_per_email(b3: B3Stack) -> None:
    email = b3.email()
    with b3.db.begin() as connection:
        account_id = insert_account(connection, email=email)
    for _ in range(3):  # queued once; within 24 h not queued again
        assert b3.register(email).status_code == 202
    assert [r.template for r in b3.outbox(account_id)] == ["account_exists"]
    blocked = b3.register(email)  # fourth attempt this hour for this address
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1


@pytest.mark.parametrize(
    "submitted",
    ["not-an-email", " padded@example.com", "ctrl\x07@example.com", "a@b@example.com"],
)
def test_an_invalid_email_is_refused_without_echo(b3: B3Stack, submitted: str) -> None:
    b3.emails.append(submitted.strip())
    response = b3.register(submitted)
    assert response.status_code == 422
    assert response.json() == {
        "type": "urn:pebble:problem:invalid-email",
        "title": "Invalid email address",
        "status": 422,
    }
    assert submitted.strip() not in response.text
    assert b3.hasher.calls == [] and b3.breach.calls == 0


def test_registration_is_limited_per_email_and_a_blocked_attempt_stores_nothing(
    b3: B3Stack,
) -> None:
    email = b3.email()
    for _ in range(3):
        assert b3.register(email, process=False).status_code == 202
    blocked = b3.register(email.upper(), process=False)
    assert blocked.status_code == 429
    assert blocked.json()["type"] == "urn:pebble:problem:too-many-requests"
    assert len(b3.stored_requests(email)) == 3


def test_the_ip_limit_counts_unknown_known_and_invalid_addresses_alike(b3: B3Stack) -> None:
    known = b3.email()
    with b3.db.begin() as connection:
        insert_account(connection, email=known)
    assert b3.register(known, process=False).status_code == 202
    for index in range(4):
        assert b3.register(b3.email(f"ip{index}"), process=False).status_code == 202
    for index in range(5):
        assert b3.register(f"invalid {index}", process=False).status_code == 422
    assert b3.register(b3.email(), process=False).status_code == 429


def test_a_202_means_the_request_is_stored_before_any_account_is_touched(
    b3: B3Stack,
) -> None:
    """The response is sent after the request row commits and before any account work."""
    email = b3.email()
    assert b3.register(email, process=False).status_code == 202
    (stored,) = b3.stored_requests(email)
    assert (stored.kind, stored.attempts) == ("registration", 0)
    assert b3.account(email) is None  # nothing account-dependent has happened yet
    report = b3.process_requests()
    assert (report.completed, report.given_up) == (1, 0)
    assert b3.account(email) is not None
    assert b3.stored_requests(email) == []  # completed in the same transaction


def test_a_failed_processing_attempt_rolls_back_and_is_retried(
    b3: B3Stack, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Account, token, intent and the request's completion commit together:
    a failure after the account insert leaves no account and keeps the request, which a
    later attempt completes."""
    import app.auth.registration as registration

    real_enqueue = email_tokens.enqueue  # what registration imported

    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("simulated failure after the account insert")

    monkeypatch.setattr(registration, "enqueue", broken)
    email = b3.email()
    with caplog.at_level(logging.WARNING, logger="pebble.auth.intake"):
        assert b3.register(email).status_code == 202
    assert [r.getMessage() for r in caplog.records if r.name == "pebble.auth.intake"] == [
        "processing a stored registration request failed (attempt 1): RuntimeError"
    ]
    assert b3.account(email) is None
    (stored,) = b3.stored_requests(email)
    assert (stored.attempts, stored.last_error_class) == (1, "RuntimeError")
    with b3.db.begin() as connection:
        orphans = connection.execute(
            text(
                "SELECT count(*) FROM app_auth.email_outbox AS o"
                " LEFT JOIN app_auth.accounts AS a ON a.id = o.account_id WHERE a.id IS NULL"
            )
        ).scalar_one()
        # Due again only after the backoff: make it due now for the retry.
        connection.execute(
            text("UPDATE app_auth.auth_requests SET next_attempt_at = now() WHERE id = :id"),
            {"id": stored.id},
        )
    assert orphans == 0
    monkeypatch.setattr(registration, "enqueue", real_enqueue)
    assert b3.process_requests().completed == 1
    account = b3.account(email)
    assert account is not None
    assert [row.template for row in b3.outbox(account.id)] == ["verify_email"]
    assert b3.stored_requests(email) == []


def test_a_failed_intake_insert_is_a_server_error_and_stores_nothing(
    b3: B3Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.auth.intake as intake

    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("simulated failure of the intake insert")

    monkeypatch.setattr(intake, "insert_request", broken)
    email = b3.email()
    response = b3.register(email)
    assert response.status_code == 500  # never a 202 for a request that was not stored
    assert b3.stored_requests(email) == [] and b3.account(email) is None


# ------------------------------------------------------- account pre-hijacking

ATTACKER_PASSWORD = "the passphrase an attacker picked"  # noqa: S105 - a test password


@pytest.mark.parametrize("victim", ["opens_the_link", "registers_too", "resends", "resets"])
def test_registering_someone_elses_address_never_gives_access_to_it(
    b3: B3Stack, victim: str
) -> None:
    """The original attack: register the victim's address with a password of one's own and
    wait for the owner to click the genuine link. Now no password is accepted before the
    link, and only the password chosen through the emailed link ever works."""
    email = b3.email()
    planted = b3.post("/registrations", {"email": email, "password": ATTACKER_PASSWORD})
    assert planted.status_code == 422 and b3.account(email) is None
    assert b3.register(email).status_code == 202  # what an attacker can still do
    account_id = b3.account_id(email)
    assert _sign_in(b3, email, ATTACKER_PASSWORD).status_code == 401

    if victim == "resets":
        assert b3.post("/password-resets", {"email": email}).status_code == 202
        token = b3.live_token(account_id, "password_reset")
        done = b3.post("/password-resets/complete", {"token": token, "password": NEW_PASSWORD})
    else:
        if victim == "registers_too":
            assert b3.register(email).status_code == 202
        elif victim == "resends":
            assert b3.post("/email-verifications/resend", {"email": email}).status_code == 202
        token = b3.live_token(account_id, "email_verification")
        done = b3.create_password(token, NEW_PASSWORD)
    assert done.status_code == 204, done.text

    assert b3.account(email).version == 1
    assert _sign_in(b3, email, ATTACKER_PASSWORD).status_code == 401
    assert b3.sessions(account_id) == []
    assert _sign_in(b3, email, NEW_PASSWORD).status_code == 200


def test_a_password_planted_before_email_only_registration_is_replaced(b3: B3Stack) -> None:
    """An unverified account that already has someone's password (made by the old flow)."""
    email = b3.email()
    with b3.db.begin() as connection:
        account_id = insert_account(
            connection, email=email, password=ATTACKER_PASSWORD, verified=False
        )
        _id, token = insert_token(
            connection, b3.runtime.email_token_key, account_id, "email_verification"
        )
    planted = b3.account(email)
    assert b3.create_password(token, NEW_PASSWORD).status_code == 204
    account = b3.account(email)
    assert account.version == planted.version + 1
    assert account.password_hash != planted.password_hash
    assert _sign_in(b3, email, ATTACKER_PASSWORD).status_code == 401
    assert _sign_in(b3, email, NEW_PASSWORD).status_code == 200


# --------------------------------------------------- link check and password creation


def _pending(b3: B3Stack) -> tuple[Any, str, str]:
    """A pending registration: its account ID, address and emailed token."""
    email = b3.email()
    assert b3.register(email).status_code == 202
    account_id = b3.account_id(email)
    return account_id, email, b3.live_token(account_id, "email_verification")


def _still_pending(b3: B3Stack, account_id: Any, email: str) -> None:
    account = b3.account(email)
    assert (account.email_verified_at, account.password_hash) == (None, None)
    (token,) = _live(b3.tokens(account_id, "email_verification"))
    assert token.expires_at > token.created_at


def test_checking_a_link_discloses_and_changes_nothing(b3: B3Stack) -> None:
    account_id, email, token = _pending(b3)
    before = (b3.account(email), b3.tokens(account_id), b3.outbox(account_id))
    for _ in range(3):
        response = b3.check_link(token)
        assert (response.status_code, response.content) == (204, b"")
        assert response.headers["cache-control"] == "no-store"
        assert "set-cookie" not in response.headers
        assert not any(email.split("@")[0] in value for value in response.headers.values())
    assert (b3.account(email), b3.tokens(account_id), b3.outbox(account_id)) == before
    assert b3.hasher.calls == [] and b3.breach.calls == 0
    assert b3.create_password(token).status_code == 204  # still usable


def test_a_link_creates_the_password_once_and_never_signs_in(b3: B3Stack) -> None:
    account_id, email, token = _pending(b3)
    response = b3.create_password(token)
    assert (response.status_code, response.content) == (204, b""), response.text
    assert "set-cookie" not in response.headers
    assert response.headers["cache-control"] == "no-store"
    account = b3.account(email)
    assert account.email_verified_at is not None and account.version == 1
    assert account.password_hash.startswith("$argon2id$v=19$")
    (row,) = b3.tokens(account_id)
    assert row.consumed_at is not None
    assert b3.sessions(account_id) == []
    assert [r.template for r in b3.outbox(account_id)] == ["verify_email"]
    # Consumed: a second use is refused like any unusable token, and changes nothing.
    for again in (b3.create_password(token, NEW_PASSWORD), b3.check_link(token)):
        assert (again.status_code, again.json()) == (400, INVALID_TOKEN)
    assert b3.account(email) == account
    assert _sign_in(b3, email, PASSWORD).status_code == 200


def test_every_unusable_token_gets_the_same_answer_without_hashing(b3: B3Stack) -> None:
    account_id, email, superseded = _pending(b3)
    assert b3.post("/email-verifications/resend", {"email": email}).status_code == 202
    expired = _expired_verification(b3, account_id)
    key = b3.runtime.email_token_key
    verified, disabled = b3.email(), b3.email()
    with b3.db.begin() as connection:
        _id, wrong_purpose = insert_token(connection, key, account_id, "password_reset")
        verified_id = insert_account(connection, email=verified)
        _id, of_verified = insert_token(connection, key, verified_id, "email_verification")
        disabled_id = insert_account(
            connection, email=disabled, password=None, verified=False, status="disabled"
        )
        _id, of_disabled = insert_token(connection, key, disabled_id, "email_verification")
    before = b3.account(verified)
    cases = {
        "unknown": new_session_token(),
        "malformed": "not-a-token",
        "superseded": superseded,
        "expired": expired,
        "wrong purpose": wrong_purpose,
        "verified account": of_verified,
        "disabled account": of_disabled,
    }
    for name, token in cases.items():
        for response in (b3.check_link(token), b3.create_password(token, NEW_PASSWORD)):
            assert (response.status_code, response.json()) == (400, INVALID_TOKEN), name
    assert b3.hasher.calls == [] and b3.breach.calls == 0
    assert b3.account(email).email_verified_at is None
    assert b3.account(verified) == before  # a verification link never changes its password
    # The wrong-purpose token was not consumed by the attempt.
    assert all(row.consumed_at is None for row in b3.tokens(account_id, "password_reset"))


@pytest.mark.parametrize(
    ("password", "reason"),
    [
        ("x" * 14, "too_short"),
        ("x" * 129, "too_long"),
        ("\ud800" + "x" * 20, "invalid_characters"),
        (None, "matches_email"),
    ],
)
def test_a_password_against_the_policy_is_refused_and_the_link_still_works(
    b3: B3Stack, password: str | None, reason: str
) -> None:
    account_id, email, token = _pending(b3)
    # ASCII-escaped JSON, so a lone surrogate arrives as "\ud800", as a client would send it.
    response = b3.client.post(
        "/v1/auth/email-verifications",
        content=json.dumps({"token": token, "password": password or email.upper()}),
        headers={**WEB, "Content-Type": "application/json"},
    )
    assert response.status_code == 422
    body = response.json()
    assert (body["type"], body["reason"]) == ("urn:pebble:problem:password-rejected", reason)
    assert email.lower() not in response.text.lower() and token not in response.text
    assert b3.hasher.calls == []
    _still_pending(b3, account_id, email)
    assert b3.create_password(token).status_code == 204


def test_a_compromised_password_is_refused_and_an_unavailable_service_fails_open(
    b3: B3Stack,
) -> None:
    account_id, email, token = _pending(b3)
    b3.breach.result = BreachResult.COMPROMISED
    response = b3.create_password(token)
    assert (response.status_code, response.json()["reason"]) == (422, "compromised")
    assert b3.hasher.calls == []
    _still_pending(b3, account_id, email)
    b3.breach.result = BreachResult.UNAVAILABLE
    assert b3.create_password(token).status_code == 204


def test_exhausted_hashing_capacity_leaves_the_link_usable(
    b3: B3Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id, email, token = _pending(b3)

    def busy(_password: str) -> str:
        raise HashingCapacityError

    with monkeypatch.context() as patch:
        patch.setattr(b3.hasher, "hash", busy)
        assert b3.create_password(token).status_code == 503
    _still_pending(b3, account_id, email)
    assert b3.create_password(token).status_code == 204


@pytest.mark.parametrize("step", ["consume_token", "replace_password", "supersede_tokens"])
def test_a_failure_after_any_write_rolls_everything_back(
    b3: B3Stack, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    """Consumption, credential and verification commit together or not at all. Each step does
    its real work first; ``supersede_tokens`` is the last, after the account is marked."""
    import app.auth.registration as registration

    account_id, email, token = _pending(b3)
    real = getattr(registration, step)

    def fails_after(*args: Any, **kwargs: Any) -> None:
        real(*args, **kwargs)
        raise RuntimeError("simulated failure after the write")

    with monkeypatch.context() as patch:
        patch.setattr(registration, step, fails_after)
        assert b3.create_password(token).status_code == 500
    _still_pending(b3, account_id, email)
    assert _sign_in(b3, email, PASSWORD).status_code == 401
    assert b3.create_password(token).status_code == 204


def test_creating_a_password_holds_no_connection_during_hibp_or_argon2(b3: B3Stack) -> None:
    _account_id, _email, token = _pending(b3)
    in_use = [0]
    peak = [0]

    def checkout(*_args: Any) -> None:
        in_use[0] += 1
        peak[0] = max(peak[0], in_use[0])

    def checkin(*_args: Any) -> None:
        in_use[0] -= 1

    sa_event.listen(b3.engine, "checkout", checkout)
    sa_event.listen(b3.engine, "checkin", checkin)
    try:
        assert b3.create_password(token).status_code == 204
    finally:
        sa_event.remove(b3.engine, "checkout", checkout)
        sa_event.remove(b3.engine, "checkin", checkin)
    assert peak == [1]
    assert b3.breach.checked_out == [0] and b3.hasher.checked_out == [0]


def test_checking_and_creating_share_one_limit_before_any_work(b3: B3Stack) -> None:
    for _ in range(15):
        assert b3.check_link(new_session_token()).status_code == 400
        assert b3.create_password(new_session_token()).status_code == 400
    _account_id, _email, token = _pending(b3)
    for blocked in (b3.check_link(token), b3.create_password(token)):
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1
    assert b3.hasher.calls == []


def _expired_verification(b3: B3Stack, account_id: Any) -> str:
    """Supersede the live verification token and add an already expired one."""
    current = b3.live_token(account_id, "email_verification")
    with b3.db.begin() as connection:
        connection.execute(
            text(
                "UPDATE app_auth.account_tokens SET superseded_at = now()"
                " WHERE account_id = :id AND purpose = 'email_verification'"
                " AND consumed_at IS NULL AND superseded_at IS NULL"
            ),
            {"id": account_id},
        )
        _id, expired = insert_token(
            connection,
            b3.runtime.email_token_key,
            account_id,
            "email_verification",
            created_seconds_ago=90000,
            expires_in_seconds=-1,
        )
    assert expired != current
    return expired


def test_expiry_uses_database_time_at_the_boundary(b3: B3Stack) -> None:
    email = b3.email()
    assert b3.register(email).status_code == 202
    account_id = b3.account_id(email)
    with b3.db.begin() as connection:
        connection.execute(
            text(
                "UPDATE app_auth.account_tokens SET superseded_at = now()"
                " WHERE account_id = :id AND consumed_at IS NULL AND superseded_at IS NULL"
            ),
            {"id": account_id},
        )
        _id, almost = insert_token(
            connection,
            b3.runtime.email_token_key,
            account_id,
            "email_verification",
            expires_in_seconds=30,
        )
    assert b3.create_password(almost).status_code == 204


# ------------------------------------------------------------------ resend


def test_resend_supersedes_the_live_token_and_queues_a_new_email(b3: B3Stack) -> None:
    email = b3.email()
    assert b3.register(email).status_code == 202
    account_id = b3.account_id(email)
    response = b3.post("/email-verifications/resend", {"email": email.upper()})
    assert (response.status_code, response.json()) == (202, ACCEPTED_RESEND)
    tokens = b3.tokens(account_id, "email_verification")
    assert len(tokens) == 2 and tokens[0].superseded_at is not None
    (live,) = _live(tokens)
    assert [(r.template, r.token_id) for r in b3.outbox(account_id)][-1] == (
        "verify_email",
        live.id,
    )


def test_resend_sends_nothing_for_unknown_verified_or_disabled_accounts(b3: B3Stack) -> None:
    unknown = b3.email()
    verified = b3.email()
    disabled = b3.email()
    with b3.db.begin() as connection:
        verified_id = insert_account(connection, email=verified, verified=True)
        disabled_id = insert_account(connection, email=disabled, verified=False, status="disabled")
    responses = [
        b3.post("/email-verifications/resend", {"email": address})
        for address in (unknown, verified, disabled, "not an address")
    ]
    assert {(r.status_code, r.text) for r in responses} == {(202, responses[0].text)}
    assert b3.outbox(verified_id) == [] and b3.outbox(disabled_id) == []
    assert b3.tokens(verified_id) == [] and b3.tokens(disabled_id) == []


def test_resend_is_limited_per_email(b3: B3Stack) -> None:
    email = b3.email()
    for _ in range(3):
        assert b3.post("/email-verifications/resend", {"email": email}).status_code == 202
    assert b3.post("/email-verifications/resend", {"email": email}).status_code == 429


# ------------------------------------------------------- public-route transport rules

PUBLIC_ROUTES = [
    "/registrations",
    "/email-verifications",
    "/email-verifications/check",
    "/email-verifications/resend",
    "/password-resets",
    "/password-resets/complete",
]


def _body(b3: B3Stack, path: str) -> dict[str, str]:
    token = new_session_token()
    return {
        "/registrations": {"email": b3.email()},
        "/email-verifications": {"token": token, "password": PASSWORD},
        "/email-verifications/check": {"token": token},
        "/email-verifications/resend": {"email": b3.email()},
        "/password-resets": {"email": b3.email()},
        "/password-resets/complete": {"token": token, "password": PASSWORD},
    }[path]


def _send(b3: B3Stack, path: str, headers: list[tuple[str, str]], body: Any = None) -> Any:
    return b3.client.post(
        f"/v1/auth{path}", json=_body(b3, path) if body is None else body, headers=headers
    )


def _passed_transport(response: Any) -> bool:
    return response.status_code in (202, 204) or (
        response.status_code == 400
        and response.json()["type"] == "urn:pebble:problem:invalid-token"
    )


REFUSED = [
    ("disallowed origin", [("Origin", "https://evil.example")], 403, "origin-not-allowed"),
    ("null origin", [("Origin", "null")], 403, "origin-not-allowed"),
    ("origin with a path", [("Origin", f"{WEB_ORIGIN}/")], 403, "origin-not-allowed"),
    (
        "two origins",
        [("Origin", WEB_ORIGIN), ("Origin", WEB_ORIGIN)],
        403,
        "origin-not-allowed",
    ),
    (
        "cross-site fetch",
        [("Origin", WEB_ORIGIN), ("Sec-Fetch-Site", "cross-site")],
        403,
        "origin-not-allowed",
    ),
    (
        "user-initiated fetch",
        [("Origin", WEB_ORIGIN), ("Sec-Fetch-Site", "none")],
        403,
        "origin-not-allowed",
    ),
    ("browser without origin", [("Sec-Fetch-Mode", "cors")], 403, "origin-not-allowed"),
    ("same-site alone", [("Sec-Fetch-Site", "same-site")], 403, "origin-not-allowed"),
    (
        "session cookie without origin",
        [("Cookie", f"{SESSION_COOKIE}={new_session_token()}")],
        403,
        "origin-not-allowed",
    ),
    (
        "cookie and authorization",
        [
            ("Cookie", f"{SESSION_COOKIE}=x"),
            ("Authorization", f"Bearer {new_session_token()}"),
        ],
        400,
        "ambiguous-credentials",
    ),
    (
        "bearer from a browser",
        [("Origin", WEB_ORIGIN), ("Authorization", f"Bearer {new_session_token()}")],
        400,
        "wrong-transport",
    ),
    (
        "authorization only (no browser markers)",
        [("Authorization", f"Bearer {new_session_token()}")],
        400,
        "wrong-transport",
    ),
    ("malformed authorization only", [("Authorization", "Basic x")], 400, "wrong-transport"),
    (
        "valid-looking cookie with allowed origin and authorization",
        [
            ("Origin", WEB_ORIGIN),
            ("Cookie", f"{SESSION_COOKIE}={new_session_token()}"),
            ("Authorization", f"Bearer {new_session_token()}"),
        ],
        400,
        "ambiguous-credentials",
    ),
    (
        "cookie with a disallowed origin",
        [("Origin", "https://evil.example"), ("Cookie", f"{SESSION_COOKIE}=x")],
        403,
        "origin-not-allowed",
    ),
]


@pytest.mark.parametrize("path", PUBLIC_ROUTES)
@pytest.mark.parametrize(
    ("case", "headers", "status", "slug"), REFUSED, ids=[case[0] for case in REFUSED]
)
def test_public_routes_refuse_bad_browser_requests_before_reading_the_body(
    b3: B3Stack, path: str, case: str, headers: list[tuple[str, str]], status: int, slug: str
) -> None:
    # An invalid body: the transport refusal must come first (not 422).
    response = _send(b3, path, headers, body={"unexpected": True})
    assert response.status_code == status, (case, response.text)
    assert response.json()["type"] == f"urn:pebble:problem:{slug}"
    with b3.db.begin() as connection:
        used = connection.execute(
            text("SELECT count(*) FROM app_auth.rate_limits WHERE subject_hmac = :s"),
            {"s": _ip_subject(b3)},
        ).scalar_one()
    assert used == 0  # refused before any database work


def _ip_subject(b3: B3Stack) -> bytes:
    from app.auth.crypto import subject_digest

    return subject_digest(b3.runtime.rate_limit_key, "ip", b3.ip)


ACCEPTED_TRANSPORTS = [
    ("android (no browser markers, no credential)", []),
    ("browser with the allowed origin", [("Origin", WEB_ORIGIN)]),
    (
        "browser, same-site fetch",
        [("Origin", WEB_ORIGIN), ("Sec-Fetch-Site", "same-site"), ("Sec-Fetch-Mode", "cors")],
    ),
    (
        "browser with an invalid cookie",
        [("Origin", WEB_ORIGIN), ("Cookie", f"{SESSION_COOKIE}=garbage")],
    ),
]


@pytest.mark.parametrize("path", PUBLIC_ROUTES)
@pytest.mark.parametrize(
    ("case", "headers"), ACCEPTED_TRANSPORTS, ids=[case[0] for case in ACCEPTED_TRANSPORTS]
)
def test_public_routes_accept_android_and_allowed_browser_requests(
    b3: B3Stack, path: str, case: str, headers: list[tuple[str, str]]
) -> None:
    response = _send(b3, path, headers)
    assert _passed_transport(response), (case, response.status_code, response.text)


def test_a_signed_in_cookie_does_not_change_public_route_behaviour(b3: B3Stack) -> None:
    email = b3.email()
    with b3.db.begin() as connection:
        insert_account(connection, email=email)
    signed_in = b3.client.post(
        "/v1/auth/web/sign-in", json={"email": email, "password": PASSWORD}, headers=WEB
    )
    assert signed_in.status_code == 200
    # The client now holds the cookie; without an allowed Origin it is refused.
    refused = b3.client.post("/v1/auth/password-resets", json={"email": email})
    assert refused.status_code == 403
    allowed = b3.post("/password-resets", {"email": email})
    assert allowed.status_code == 202


# ------------------------------------------------------------------ events and logs


def test_events_and_logs_never_contain_secrets_or_addresses(
    b3: B3Stack, captured: Captured
) -> None:
    email = b3.email()
    assert b3.register(email).status_code == 202
    account_id = b3.account_id(email)
    assert b3.register(email).status_code == 202
    token = b3.live_token(account_id, "email_verification")
    assert b3.check_link(token).status_code == 204
    assert b3.create_password(token, "too short").status_code == 422
    assert b3.create_password(token).status_code == 204
    assert b3.create_password(secrets.token_urlsafe(32)).status_code == 400
    assert b3.register(email).status_code == 202
    assert b3.post("/email-verifications/resend", {"email": email}).status_code == 202
    assert b3.register("bad address").status_code == 422

    events = captured.events
    assert {e["event"] for e in events} >= {
        "auth.registration.accepted",
        "auth.verification.completed",
    }
    for event in events:
        assert set(event) <= EVENT_FIELDS
        assert event.get("ip_id", "") != b3.ip
    reasons = [e.get("reason") for e in events if e["event"] == "auth.registration.accepted"]
    assert reasons == ["new_account", "token_issued", "existing_account"]
    log_text = captured.text()
    password_hash = b3.account(email).password_hash
    for secret in (email, email.lower(), PASSWORD, password_hash, token, b3.ip, "bad address"):
        assert secret not in log_text, secret
