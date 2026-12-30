"""Sign-in, sessions, transport, CSRF and identity against the real local stack (T3 B2).

Everything runs as ``pebble_backend`` through PgBouncer, with the application's own engine
(pool of 2). Accounts are created per test and deleted afterwards (cascading to sessions);
rate-limit rows for the subjects a test used are deleted too, so repeated runs start clean.
Each test has its own client IP (from 198.18.0.0/15, reserved for testing), so per-IP limits
of one test never affect another.

Argon2 runs with small parameters here (the production parameters are unit-tested); a spy
records every hashing call and how many pooled connections were checked out at that moment.
"""

from __future__ import annotations

import dataclasses
import hashlib
import secrets
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from http.cookies import SimpleCookie
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.pool import NullPool

from app.auth.crypto import SubjectKind, csrf_token, subject_digest
from app.auth.dependencies import CurrentSession
from app.auth.passwords import Argon2Parameters, PasswordHasher
from app.auth.rate_limit import ACTION_LIMITS
from app.auth.runtime import AuthRuntime
from app.auth.sessions import lock_account
from app.auth.transport import SESSION_COOKIE
from app.db.session import DbSession
from app.main import create_app
from tests.auth_support import (
    FAST_HASHER,
    PASSWORD,
    current_xid,
    delete_accounts,
    insert_account,
    issue_session,
    unique_email,
    wait_for_lock_wait_on,
)
from tests.settings_support import make_settings

WEB_ORIGIN = "https://app.example.com"
WEB = {"Origin": WEB_ORIGIN}
GENERIC_401 = {
    "type": "urn:pebble:problem:invalid-credentials",
    "title": "Invalid email or password",
    "status": 401,
}


class SpyHasher:
    """Delegates to a real hasher; records each call and the pool's checked-out count."""

    def __init__(self, inner: PasswordHasher) -> None:
        self.inner = inner
        self.calls: list[str] = []
        self.checked_out: list[int] = []
        self.engine: Engine | None = None

    def _record(self, name: str) -> None:
        self.calls.append(name)
        if self.engine is not None:
            self.checked_out.append(self.engine.pool.checkedout())  # type: ignore[attr-defined]

    def verify(self, stored: str, password: str) -> bool:
        self._record("verify")
        return self.inner.verify(stored, password)

    def verify_unknown_account(self, password: str) -> bool:
        self._record("verify_unknown_account")
        return self.inner.verify_unknown_account(password)

    def hash(self, password: str) -> str:
        self._record("hash")
        return self.inner.hash(password)

    def needs_rehash(self, stored: str) -> bool:
        return self.inner.needs_rehash(stored)


@dataclass
class Stack:
    app: FastAPI
    client: TestClient
    db: Engine
    ip: str
    spy: SpyHasher
    accounts: list[uuid.UUID] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)

    @property
    def runtime(self) -> AuthRuntime:
        runtime: AuthRuntime = self.app.state.auth
        return runtime

    def account(self, **kwargs: Any) -> tuple[uuid.UUID, str]:
        email = kwargs.pop("email", None) or unique_email()
        with self.db.begin() as connection:
            account_id = insert_account(connection, email=email, **kwargs)
        self.accounts.append(account_id)
        self.emails.append(email)
        return account_id, email

    def web_sign_in(
        self, email: str, password: str = PASSWORD, headers: dict[str, str] | None = None
    ) -> httpx.Response:
        self.emails.append(email)
        response: httpx.Response = self.client.post(
            "/v1/auth/web/sign-in",
            json={"email": email, "password": password},
            headers=WEB if headers is None else headers,
        )
        return response

    def android_sign_in(
        self, email: str, password: str = PASSWORD, headers: dict[str, str] | None = None
    ) -> httpx.Response:
        self.emails.append(email)
        response: httpx.Response = self.client.post(
            "/v1/auth/android/sign-in",
            json={"email": email, "password": password},
            headers=headers or {},
        )
        return response

    def session_rows(self, account_id: uuid.UUID) -> list[Any]:
        with self.db.begin() as connection:
            return list(
                connection.execute(
                    text(
                        "SELECT id, token_hash, client_type, created_at, last_seen_at,"
                        " idle_expires_at, absolute_expires_at, revoked_at, revoked_reason"
                        " FROM app_auth.sessions WHERE account_id = :id ORDER BY created_at"
                    ),
                    {"id": account_id},
                )
            )


def _probe_app(settings: Any) -> FastAPI:
    app = create_app(settings)

    @app.get("/_probe/whoami")
    def whoami(session: DbSession, current: CurrentSession) -> dict[str, Any]:
        user_id = session.execute(text("SELECT CAST(app.current_user_id() AS text)")).scalar()
        return {"user_id": user_id, "session_account": str(current.account_id)}

    @app.get("/_probe/anyone")
    def anyone(session: DbSession) -> dict[str, Any]:
        user_id = session.execute(text("SELECT CAST(app.current_user_id() AS text)")).scalar()
        return {"user_id": user_id}

    return app


@pytest.fixture
def db(app_database_url: str) -> Iterator[Engine]:
    engine = create_engine(
        app_database_url, poolclass=NullPool, connect_args={"prepare_threshold": None}
    )
    yield engine
    engine.dispose()


@pytest.fixture
def stack(app_database_url: str, db: Engine) -> Iterator[Stack]:
    ip = f"198.18.{secrets.randbelow(256)}.{secrets.randbelow(254) + 1}"
    app = _probe_app(make_settings(app_database_url, web_origins=(WEB_ORIGIN,)))
    spy = SpyHasher(FAST_HASHER)
    with TestClient(
        app, base_url="https://testserver", client=(ip, 50000), raise_server_exceptions=False
    ) as client:
        app.state.auth = dataclasses.replace(app.state.auth, hasher=spy)
        spy.engine = app.state.engine
        built = Stack(app, client, db, ip, spy)
        try:
            yield built
        finally:
            key = built.runtime.rate_limit_key
            subjects = [subject_digest(key, "ip", ip)]
            for email in built.emails:
                folded = email.lower()
                subjects += [
                    subject_digest(key, "email", folded),
                    subject_digest(key, "email_ip", f"{folded}\n{ip}"),
                ]
            with db.begin() as connection:
                connection.execute(
                    text("DELETE FROM app_auth.rate_limits WHERE subject_hmac = ANY(:s)"),
                    {"s": subjects},
                )
            delete_accounts(db, built.accounts)


def _cookie(response: httpx.Response) -> Any:
    jar: SimpleCookie = SimpleCookie()
    jar.load(response.headers["set-cookie"])
    return jar[SESSION_COOKIE]


# ------------------------------------------------------------------ Web sign-in


def test_web_sign_in_sets_only_the_host_only_cookie(stack: Stack) -> None:
    account_id, email = stack.account()
    response = stack.web_sign_in(email)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    cookie = _cookie(response)
    token = cookie.value
    assert cookie["secure"] and cookie["httponly"] and cookie["path"] == "/"
    assert cookie["samesite"].lower() == "strict"
    assert cookie["domain"] == ""
    assert cookie["max-age"] == str(7 * 24 * 3600)
    body = response.json()
    assert token not in response.text  # the token is never in the body
    assert body["account_id"] == str(account_id)
    (row,) = stack.session_rows(account_id)
    assert bytes(row.token_hash) == hashlib.sha256(token.encode()).digest()
    assert body["csrf_token"] == csrf_token(stack.runtime.csrf_key, bytes(row.token_hash))
    assert row.client_type == "web" and body["session"]["client_type"] == "web"
    assert row.idle_expires_at - row.created_at == timedelta(hours=12)
    assert row.absolute_expires_at - row.created_at == timedelta(days=7)


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Origin": WEB_ORIGIN, "Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
    ],
)
def test_login_csrf_refuses_sign_in_without_an_allowed_origin(
    stack: Stack, headers: dict[str, str]
) -> None:
    account_id, email = stack.account()
    response = stack.web_sign_in(email, headers=headers)
    assert response.status_code == 403
    assert response.json()["type"] == "urn:pebble:problem:origin-not-allowed"
    assert "set-cookie" not in response.headers
    assert stack.session_rows(account_id) == []
    assert stack.spy.calls == []  # refused before any hashing


def test_web_sign_in_with_an_authorization_header_is_ambiguous(stack: Stack) -> None:
    account_id, email = stack.account()
    response = stack.web_sign_in(email, headers={**WEB, "Authorization": "Bearer " + "A" * 43})
    assert response.status_code == 400
    assert stack.session_rows(account_id) == []


def test_a_new_token_on_every_sign_in_and_presented_tokens_are_never_adopted(
    stack: Stack,
) -> None:
    account_id, email = stack.account()
    first = _cookie(stack.web_sign_in(email)).value
    second = _cookie(stack.web_sign_in(email)).value  # the client still holds the first cookie
    assert first != second
    rows = stack.session_rows(account_id)
    assert len(rows) == 2 and len({bytes(r.token_hash) for r in rows}) == 2
    # The session the browser held is revoked, not orphaned; only the new one is live.
    assert [r.revoked_reason for r in rows] == ["sign_out", None]
    assert bytes(rows[1].token_hash) == hashlib.sha256(second.encode()).digest()


def test_a_held_cookie_of_another_account_is_left_alone(stack: Stack) -> None:
    first_account, _token, _csrf = _web_session(stack)
    _, other_email = stack.account()
    assert stack.web_sign_in(other_email).status_code == 200  # browser still sends the cookie
    assert [r.revoked_reason for r in stack.session_rows(first_account)] == [None]


# -------------------------------------------------------------- Android sign-in


def test_android_sign_in_returns_the_token_once_and_no_cookie(stack: Stack) -> None:
    account_id, email = stack.account()
    stack.client.cookies.clear()
    response = stack.android_sign_in(email)
    assert response.status_code == 200, response.text
    assert "set-cookie" not in response.headers
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["token_type"] == "Bearer"  # noqa: S105 - a scheme name
    (row,) = stack.session_rows(account_id)
    assert bytes(row.token_hash) == hashlib.sha256(body["token"].encode()).digest()
    assert row.client_type == "android"
    assert row.idle_expires_at - row.created_at == timedelta(days=30)
    assert row.absolute_expires_at - row.created_at == timedelta(days=90)


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": WEB_ORIGIN},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Mode": "cors"},
        {"Sec-Fetch-Dest": "empty"},
        {"Authorization": "Bearer " + "A" * 43},
        {"Cookie": f"{SESSION_COOKIE}={'A' * 43}"},
    ],
)
def test_a_browser_can_never_obtain_a_bearer_token(stack: Stack, headers: dict[str, str]) -> None:
    account_id, email = stack.account()
    stack.client.cookies.clear()
    response = stack.android_sign_in(email, headers=headers)
    assert response.status_code == 400
    assert response.json()["type"] == "urn:pebble:problem:wrong-transport"
    assert "token" not in response.json()
    assert stack.session_rows(account_id) == []


# --------------------------------------------------------- generic failures


# Exactly what the CORS middleware adds to a response when the request has an allowed Origin.
WEB_CORS_HEADERS = {
    "access-control-allow-origin": WEB_ORIGIN,
    "access-control-allow-credentials": "true",
    "access-control-expose-headers": "Retry-After, Idempotent-Replayed",
}


def _comparable_headers(response: httpx.Response) -> dict[str, str]:
    return {k: v for k, v in response.headers.items() if k != "date"}


def test_every_refused_sign_in_looks_identical(stack: Stack) -> None:
    """Per transport, every header (except the date) is the same whatever the account's state.
    Between transports only the CORS headers differ: Web sends an Origin, Android does not."""
    _, email = stack.account()
    _, disabled = stack.account(status="disabled")
    unverified_id, unverified = stack.account(verified=False)
    cases = {
        "wrong password": (email, "a wrong password, long enough"),
        "unknown": (unique_email("nobody"), PASSWORD),
        "invalid address": ("not an email address", PASSWORD),
        "disabled": (disabled, PASSWORD),
        "unverified": (unverified, PASSWORD),
    }
    web = {name: stack.web_sign_in(*case) for name, case in cases.items()}
    android = {name: stack.android_sign_in(*case) for name, case in cases.items()}

    web_headers = _comparable_headers(web["wrong password"])
    android_headers = _comparable_headers(android["wrong password"])
    for responses, expected_headers in ((web, web_headers), (android, android_headers)):
        for name, response in responses.items():
            assert response.status_code == 401, name
            assert response.json() == GENERIC_401, name
            assert response.content == web["wrong password"].content, name
            assert _comparable_headers(response) == expected_headers, name
            assert "set-cookie" not in response.headers, name

    assert not any(header.startswith("access-control-") for header in android_headers)
    assert web_headers == android_headers | WEB_CORS_HEADERS
    assert web_headers["vary"] == android_headers["vary"] == "Origin"

    assert stack.session_rows(unverified_id) == []
    # Wrong password, unknown, disabled and unverified each cost one verification (dummy for
    # unknown) and no rehash, on both transports;
    # the invalid address cannot be an account and costs none.
    assert stack.spy.calls == ["verify", "verify_unknown_account", "verify", "verify"] * 2


def test_an_unverified_account_is_refused_alike_with_the_right_or_a_wrong_password(
    stack: Stack,
) -> None:
    # A weaker stored hash would be upgraded on success: it must not be (extra Argon2 work
    # would make the right password of an unverified account slower to refuse).
    weak = PasswordHasher(Argon2Parameters(time_cost=1, memory_cost_kib=512, parallelism=1))
    account_id, email = stack.account(verified=False, hasher=weak)
    wrong = stack.web_sign_in(email, "a wrong password, long enough")
    right = stack.web_sign_in(email)
    for response in (wrong, right):
        assert response.status_code == 401 and response.json() == GENERIC_401
    assert _comparable_headers(right) == _comparable_headers(wrong)
    assert stack.spy.calls == ["verify", "verify"]
    assert stack.session_rows(account_id) == []


def test_email_lookup_is_case_insensitive_through_citext(stack: Stack) -> None:
    account_id, email = stack.account(email=f"Mixed.Case.{uuid.uuid4().hex[:8]}@Example.COM")
    for variant in (email.lower(), email.upper()):
        assert stack.android_sign_in(variant).status_code == 200
    assert len(stack.session_rows(account_id)) == 2


def test_over_long_passwords_are_refused_before_argon2(stack: Stack) -> None:
    _, email = stack.account()
    response = stack.web_sign_in(email, "x" * 129)
    assert response.status_code == 401 and response.json() == GENERIC_401
    assert stack.spy.calls == []
    too_big = stack.web_sign_in(email, "x" * 1025)  # beyond the input bound: validation
    assert too_big.status_code == 422
    assert "x" * 50 not in too_big.text


def test_a_weaker_stored_hash_is_upgraded_on_sign_in_without_changing_the_version(
    stack: Stack,
) -> None:
    weak = PasswordHasher(Argon2Parameters(time_cost=1, memory_cost_kib=512, parallelism=1))
    account_id, email = stack.account(hasher=weak)
    assert stack.web_sign_in(email).status_code == 200
    with stack.db.begin() as connection:
        stored, version = connection.execute(
            text(
                "SELECT password_hash, version FROM app_auth.password_credentials"
                " WHERE account_id = :id"
            ),
            {"id": account_id},
        ).one()
    assert stored.startswith("$argon2id$v=19$m=1024,t=1,p=1$")
    assert version == 1
    assert stack.web_sign_in(email).status_code == 200  # still the same password


# ---------------------------------------------------------------- rate limits


def _limit_rows(stack: Stack, kind: SubjectKind, value: str) -> list[Any]:
    with stack.db.begin() as connection:
        return list(
            connection.execute(
                text(
                    "SELECT window_seconds, count FROM app_auth.rate_limits"
                    " WHERE action = 'sign_in' AND subject_kind = :kind"
                    " AND subject_hmac = :hmac ORDER BY window_seconds"
                ),
                {"kind": kind, "hmac": subject_digest(stack.runtime.rate_limit_key, kind, value)},
            )
        )


@pytest.mark.parametrize("known", [True, False])
def test_sign_in_is_limited_before_argon2_identically_for_known_and_unknown_emails(
    stack: Stack, known: bool
) -> None:
    email = stack.account()[1] if known else unique_email("unknown")
    limit = ACTION_LIMITS["sign_in"][0]
    assert (limit.subject_kind, limit.max_attempts) == ("email_ip", 5)
    for _ in range(limit.max_attempts):
        assert stack.web_sign_in(email, "a wrong password, long enough").status_code == 401
    hashing_before = len(stack.spy.calls)
    blocked = stack.web_sign_in(email, "a wrong password, long enough")
    assert blocked.status_code == 429
    assert blocked.json()["type"] == "urn:pebble:problem:too-many-requests"
    assert 1 <= int(blocked.headers["retry-after"]) <= limit.window_seconds
    assert len(stack.spy.calls) == hashing_before  # no Argon2 for a blocked attempt
    # Even the right password is refused while blocked: no oracle, no hashing.
    assert stack.web_sign_in(email).status_code == 429
    assert len(stack.spy.calls) == hashing_before
    # The failed attempts were committed (they survived the 401 responses).
    rows = _limit_rows(stack, "email_ip", f"{email.lower()}\n{stack.ip}")
    assert [r.count for r in rows] == [7, 7]


def test_a_successful_sign_in_resets_only_the_email_and_ip_counters(stack: Stack) -> None:
    _, email = stack.account()
    for _ in range(3):
        stack.web_sign_in(email, "a wrong password, long enough")
    assert stack.web_sign_in(email).status_code == 200
    assert _limit_rows(stack, "email_ip", f"{email.lower()}\n{stack.ip}") == []
    assert [r.count for r in _limit_rows(stack, "email", email.lower())] == [4]
    assert [r.count for r in _limit_rows(stack, "ip", stack.ip)] == [4]


# ------------------------------------------------------------ current session


def _web_session(stack: Stack, **kwargs: Any) -> tuple[uuid.UUID, str, str]:
    account_id, email = stack.account(**kwargs)
    response = stack.web_sign_in(email)
    assert response.status_code == 200
    return account_id, _cookie(response).value, response.json()["csrf_token"]


def _android_session(stack: Stack, **kwargs: Any) -> tuple[uuid.UUID, str]:
    account_id, email = stack.account(**kwargs)
    stack.client.cookies.clear()
    response = stack.android_sign_in(email)
    assert response.status_code == 200
    return account_id, response.json()["token"]


def test_current_session_for_a_cookie_session_includes_the_csrf_token(stack: Stack) -> None:
    account_id, token, csrf = _web_session(stack)
    response = stack.client.get("/v1/auth/session")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["account"]["id"] == str(account_id)
    assert body["account"]["email_verified"] is True
    assert body["session"]["client_type"] == "web"
    assert body["csrf_token"] == csrf
    digest = hashlib.sha256(token.encode()).hexdigest()
    assert token not in response.text and digest not in response.text


def test_current_session_for_a_bearer_session_has_no_csrf_token(stack: Stack) -> None:
    account_id, token = _android_session(stack)
    response = stack.client.get("/v1/auth/session", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    body = response.json()
    assert body["account"]["id"] == str(account_id)
    assert body["session"]["client_type"] == "android"
    assert body["csrf_token"] is None
    assert token not in response.text


def test_no_cross_transport_authentication(stack: Stack) -> None:
    _, web_token, _ = _web_session(stack)
    _, android_token = _android_session(stack)
    stack.client.cookies.clear()
    as_bearer = stack.client.get(
        "/v1/auth/session", headers={"Authorization": f"Bearer {web_token}"}
    )
    assert as_bearer.status_code == 401
    stack.client.cookies.set(SESSION_COOKIE, android_token)
    as_cookie = stack.client.get("/v1/auth/session")
    assert as_cookie.status_code == 401
    both = stack.client.get(
        "/v1/auth/session", headers={"Authorization": f"Bearer {android_token}"}
    )
    assert both.status_code == 400
    assert both.json()["type"] == "urn:pebble:problem:ambiguous-credentials"


def _set(stack: Stack, account_id: uuid.UUID, statement: str) -> None:
    with stack.db.begin() as connection:
        connection.execute(text(statement), {"id": account_id})


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE app_auth.sessions SET revoked_at = now(), revoked_reason = 'sign_out'"
        " WHERE account_id = :id",
        "UPDATE app_auth.sessions SET idle_expires_at = now() WHERE account_id = :id",
        "UPDATE app_auth.accounts SET status = 'disabled' WHERE id = :id",
        "UPDATE app_auth.accounts SET email_verified_at = NULL WHERE id = :id",
    ],
    ids=["revoked", "idle-expired", "disabled", "unverified"],
)
def test_invalid_sessions_get_the_generic_401(stack: Stack, statement: str) -> None:
    account_id, token = _android_session(stack)
    bearer = {"Authorization": f"Bearer {token}"}
    assert stack.client.get("/v1/auth/session", headers=bearer).status_code == 200
    _set(stack, account_id, statement)
    response = stack.client.get("/v1/auth/session", headers=bearer)
    assert response.status_code == 401
    assert response.json() == {
        "type": "urn:pebble:problem:unauthenticated",
        "title": "Authentication required",
        "status": 401,
    }


def test_a_session_past_its_absolute_expiry_is_refused(stack: Stack) -> None:
    """``sessions_expiry_check`` keeps idle expiry within absolute expiry, so a session past
    its absolute expiry is always past its idle expiry too; the lookup checks both anyway."""
    account_id, _ = stack.account()
    token = "B" * 43
    with stack.db.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO app_auth.sessions (id, token_hash, account_id, client_type,"
                " created_at, last_seen_at, idle_expires_at, absolute_expires_at)"
                " VALUES (gen_random_uuid(), :hash, :id, 'android', now() - interval '91 days',"
                " now() - interval '1 minute', now() - interval '1 second',"
                " now() - interval '1 second')"
            ),
            {"hash": hashlib.sha256(token.encode()).digest(), "id": account_id},
        )
    response = stack.client.get("/v1/auth/session", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_last_seen_is_written_at_most_every_15_minutes_and_never_past_absolute(
    stack: Stack,
) -> None:
    account_id, token = _android_session(stack)
    bearer = {"Authorization": f"Bearer {token}"}
    (before,) = stack.session_rows(account_id)
    stack.client.get("/v1/auth/session", headers=bearer)
    (unchanged,) = stack.session_rows(account_id)
    assert unchanged.last_seen_at == before.last_seen_at  # fresh: no write

    _set(
        stack,
        account_id,
        "UPDATE app_auth.sessions SET last_seen_at = now() - interval '16 minutes',"
        " idle_expires_at = now() + interval '1 hour' WHERE account_id = :id",
    )
    stack.client.get("/v1/auth/session", headers=bearer)
    (refreshed,) = stack.session_rows(account_id)
    assert refreshed.last_seen_at > before.last_seen_at
    assert refreshed.idle_expires_at - refreshed.last_seen_at == timedelta(days=30)

    # Near the absolute limit, idle expiry is capped by it (LEAST), never extended past it.
    absolute_soon = "B" * 42 + "C"
    with stack.db.begin() as connection:
        session_id = connection.execute(
            text(
                "INSERT INTO app_auth.sessions (id, token_hash, account_id, client_type,"
                " created_at, last_seen_at, idle_expires_at, absolute_expires_at)"
                " VALUES (gen_random_uuid(), :hash, :id, 'android', now() - interval '89 days',"
                " now() - interval '20 minutes', now() + interval '10 minutes',"
                " now() + interval '1 hour') RETURNING id"
            ),
            {"hash": hashlib.sha256(absolute_soon.encode()).digest(), "id": account_id},
        ).scalar_one()
    response = stack.client.get(
        "/v1/auth/session", headers={"Authorization": f"Bearer {absolute_soon}"}
    )
    assert response.status_code == 200
    (capped,) = [r for r in stack.session_rows(account_id) if r.id == session_id]
    assert capped.idle_expires_at == capped.absolute_expires_at


def _make_refresh_due(stack: Stack, account_id: uuid.UUID) -> None:
    _set(
        stack,
        account_id,
        "UPDATE app_auth.sessions SET last_seen_at = now() - interval '16 minutes'"
        " WHERE account_id = :id",
    )


def test_a_request_never_waits_for_its_own_session_row(stack: Stack, owner_engine: Engine) -> None:
    """The refresh claims the row with SKIP LOCKED: if another transaction holds it, the
    request completes at once (a plain FOR UPDATE would wait until lock_timeout: 503)."""
    account_id, token = _android_session(stack)
    _make_refresh_due(stack, account_id)
    (before,) = stack.session_rows(account_id)
    with owner_engine.connect() as holder, holder.begin():
        holder.execute(
            text("SELECT id FROM app_auth.sessions WHERE id = :id FOR UPDATE"), {"id": before.id}
        )
        started = time.monotonic()
        response = stack.client.get(
            "/v1/auth/session", headers={"Authorization": f"Bearer {token}"}
        )
        elapsed = time.monotonic() - started
    assert response.status_code == 200
    assert elapsed < 2.0  # far below the runtime role's 3-second lock_timeout
    (after,) = stack.session_rows(account_id)
    assert after.last_seen_at == before.last_seen_at  # skipped, not waited for


def test_a_request_holds_no_session_lock_while_it_waits_for_the_account(
    stack: Stack, owner_engine: Engine
) -> None:
    """Lock order: account row first. A request that will lock the account
    (revoking other sessions) must not hold its own session row while it waits; the
    refresh comes last, just before commit. Otherwise two such requests, or one and a
    sign-in enforcing the cap, can deadlock."""
    account_id, token = _android_session(stack)
    _make_refresh_due(stack, account_id)
    (session_row,) = stack.session_rows(account_id)
    bearer = {"Authorization": f"Bearer {token}"}
    with ThreadPoolExecutor(1) as pool:
        with stack.db.connect() as holder, holder.begin():
            assert lock_account(holder, account_id) is not None
            xid = current_xid(holder)
            pending = pool.submit(
                stack.client.post, "/v1/auth/sessions/revoke-others", headers=bearer
            )
            wait_for_lock_wait_on(owner_engine, xid)  # the request waits for the account
            with owner_engine.connect() as probe, probe.begin():
                locked = probe.execute(
                    text("SELECT id FROM app_auth.sessions WHERE id = :id FOR UPDATE NOWAIT"),
                    {"id": session_row.id},
                ).scalar_one()  # raises 55P03 if the waiting request held the row
            assert locked == session_row.id
        response = pending.result(20)
    assert response.status_code == 204
    (after,) = stack.session_rows(account_id)
    assert after.last_seen_at > session_row.last_seen_at  # refreshed, at the end


# ----------------------------------------------------------- sign-out and CSRF


def test_unsafe_cookie_requests_need_origin_and_csrf(stack: Stack) -> None:
    account_id, _token, csrf = _web_session(stack)
    for headers, slug in [
        ({}, "origin-not-allowed"),
        ({"X-CSRF-Token": csrf}, "origin-not-allowed"),
        ({"Origin": "https://evil.example", "X-CSRF-Token": csrf}, "origin-not-allowed"),
        ({"Sec-Fetch-Site": "same-site", "X-CSRF-Token": csrf}, "origin-not-allowed"),
        (WEB, "csrf-token-invalid"),
        ({**WEB, "X-CSRF-Token": "A" * 43}, "csrf-token-invalid"),
    ]:
        response = stack.client.delete("/v1/auth/session", headers=headers)
        assert response.status_code == 403, headers
        assert response.json()["type"] == f"urn:pebble:problem:{slug}"
        assert "set-cookie" not in response.headers
    (row,) = stack.session_rows(account_id)
    assert row.revoked_at is None  # nothing was revoked by a refused request


def test_web_sign_out_revokes_clears_the_cookie_and_is_idempotent(stack: Stack) -> None:
    account_id, token, csrf = _web_session(stack)
    headers = {**WEB, "X-CSRF-Token": csrf}
    response = stack.client.delete("/v1/auth/session", headers=headers)
    assert response.status_code == 204
    assert _cookie(response)["max-age"] == "0"
    (row,) = stack.session_rows(account_id)
    assert row.revoked_reason == "sign_out"
    stack.client.cookies.set(SESSION_COOKIE, token)  # a client that kept the cookie
    again = stack.client.delete("/v1/auth/session", headers=headers)
    assert again.status_code == 204
    assert stack.client.get("/v1/auth/session").status_code == 401


def test_bearer_sign_out_revokes_and_is_idempotent(stack: Stack) -> None:
    account_id, token = _android_session(stack)
    bearer = {"Authorization": f"Bearer {token}"}
    assert stack.client.delete("/v1/auth/session", headers=bearer).status_code == 204
    assert stack.client.delete("/v1/auth/session", headers=bearer).status_code == 204
    (row,) = stack.session_rows(account_id)
    assert row.revoked_reason == "sign_out"
    assert stack.client.get("/v1/auth/session", headers=bearer).status_code == 401


def test_revoke_others_keeps_only_the_current_session(stack: Stack) -> None:
    account_id, token = _android_session(stack)
    with stack.db.begin() as connection:
        others = [issue_session(connection, account_id, kind) for kind in ("web", "android")]
    bearer = {"Authorization": f"Bearer {token}"}
    response = stack.client.post("/v1/auth/sessions/revoke-others", headers=bearer)
    assert response.status_code == 204
    reasons = {r.revoked_reason for r in stack.session_rows(account_id)}
    assert reasons == {None, "other_sessions_revoked"}
    assert stack.client.get("/v1/auth/session", headers=bearer).status_code == 200
    for other in others:
        refused = stack.client.get("/v1/auth/session", headers={"Authorization": f"Bearer {other}"})
        assert refused.status_code == 401


def test_revoke_others_requires_a_session(stack: Stack) -> None:
    response = stack.client.post("/v1/auth/sessions/revoke-others")
    assert response.status_code == 401


# --------------------------------------------------------- identity binding


def test_identity_comes_only_from_the_looked_up_session(stack: Stack) -> None:
    account_id, token = _android_session(stack)
    bearer = {"Authorization": f"Bearer {token}"}
    body = stack.client.get("/_probe/whoami", headers=bearer).json()
    assert body == {"user_id": str(account_id), "session_account": str(account_id)}
    stack.client.cookies.set("user_id", str(uuid.uuid4()))
    spoofed = stack.client.get(
        "/_probe/anyone",
        headers={"X-User-Id": str(account_id)},
        params={"user_id": str(account_id)},
    )
    assert spoofed.json() == {"user_id": None}
    invalid = stack.client.get("/_probe/anyone", headers={"Authorization": "Bearer " + "Z" * 43})
    assert invalid.json() == {"user_id": None}  # a failed lookup binds nothing
    assert stack.client.get("/_probe/whoami").status_code == 401


# ------------------------------------------------------- connection discipline


def test_sign_in_never_holds_two_connections_or_one_during_argon2(stack: Stack) -> None:
    _, email = stack.account()
    pool = stack.app.state.engine.pool
    peak: list[int] = []

    def on_checkout(*_args: Any) -> None:
        peak.append(pool.checkedout())

    event.listen(pool, "checkout", on_checkout)
    try:
        assert stack.web_sign_in(email, "a wrong password, long enough").status_code == 401
        assert stack.web_sign_in(unique_email("nobody")).status_code == 401
        assert stack.web_sign_in(email).status_code == 200
    finally:
        event.remove(pool, "checkout", on_checkout)
    assert peak and max(peak) == 1  # one connection at a time, never two
    assert stack.spy.checked_out and set(stack.spy.checked_out) == {0}  # none while hashing
    # Three transactions for a full sign-in, two for a failed one (no final transaction).
    assert len(peak) == 2 + 2 + 3
