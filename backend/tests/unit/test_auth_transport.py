"""Credential transport, Origin, CSRF and CORS rules (O8, O9, correction A). No database."""

from __future__ import annotations

from datetime import timedelta
from http.cookies import SimpleCookie
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import Response

from app.auth.crypto import csrf_token, new_session_token, token_digest
from app.auth.passwords import Argon2Parameters, PasswordHasher
from app.auth.runtime import AuthRuntime
from app.auth.transport import (
    SESSION_COOKIE,
    CredentialCheck,
    check_browser_origin,
    check_credentials,
    clear_session_cookie,
    client_ip,
    set_session_cookie,
)
from app.main import create_app

CSRF_KEY = b"c" * 32
ORIGIN = "https://app.example.com"
ORIGINS = (ORIGIN,)
TOKEN = new_session_token()
DIGEST = token_digest(TOKEN)
CSRF = csrf_token(CSRF_KEY, DIGEST)


def request(
    method: str = "GET",
    headers: dict[str, str] | list[tuple[str, str]] | None = None,
    client: tuple[str, int] | None = ("203.0.113.7", 50000),
) -> Request:
    pairs = list(headers.items()) if isinstance(headers, dict) else list(headers or [])
    scope: dict[str, Any] = {
        "type": "http",
        "method": method,
        "path": "/",
        "headers": [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in pairs],
        "client": client,
    }
    return Request(scope)


def check(method: str = "GET", headers: Any = None) -> CredentialCheck:
    return check_credentials(request(method, headers), csrf_key=CSRF_KEY, allowed_origins=ORIGINS)


def slug(result: CredentialCheck) -> str | None:
    return result.problem.slug if result.problem else None


COOKIE = {"Cookie": f"{SESSION_COOKIE}={TOKEN}"}
UNSAFE_OK = {**COOKIE, "Origin": ORIGIN, "X-CSRF-Token": CSRF}


# ---------------------------------------------------------------- credentials


def test_no_credential_is_neither_accepted_nor_refused() -> None:
    assert check() == CredentialCheck()
    assert check("POST", {"Origin": "https://evil.example"}) == CredentialCheck()


def test_cookie_on_a_safe_request_needs_no_csrf() -> None:
    result = check("GET", COOKIE)
    assert result.problem is None and result.credential is not None
    assert (result.credential.transport, result.credential.client_type) == ("cookie", "web")
    assert result.credential.token_digest == DIGEST


def test_bearer_maps_to_the_android_client_type() -> None:
    result = check("POST", {"Authorization": f"Bearer {TOKEN}"})
    assert result.credential is not None
    assert (result.credential.transport, result.credential.client_type) == ("bearer", "android")
    assert check("GET", {"Authorization": f"bearer {TOKEN}"}).credential is not None


def test_the_digest_is_never_in_the_repr() -> None:
    result = check("GET", COOKIE)
    assert TOKEN not in repr(result) and DIGEST.hex() not in repr(result)


@pytest.mark.parametrize(
    "headers",
    [
        {**COOKIE, "Authorization": f"Bearer {TOKEN}"},
        {**COOKIE, "Authorization": "Basic dXNlcjpwYXNz"},
        {**UNSAFE_OK, "Authorization": f"Bearer {TOKEN}"},
    ],
)
def test_cookie_together_with_an_authorization_header_is_refused(headers: dict[str, str]) -> None:
    for method in ("GET", "POST"):
        result = check(method, headers)
        assert result.credential is None
        assert slug(result) == "ambiguous-credentials"
        assert result.problem is not None and result.problem.status == 400


@pytest.mark.parametrize(
    "value",
    [
        "Bearer",
        "Bearer ",
        f"Bearer  {TOKEN}",
        f"Bearer {TOKEN} extra",
        f"Bearer {TOKEN[:-1]}",
        f"Token {TOKEN}",
        f"Basic {TOKEN}",
        "Bearer " + "A" * 43 + "\n",
    ],
)
def test_malformed_authorization_is_the_generic_401(value: str) -> None:
    result = check("GET", [("authorization", value)])
    assert slug(result) == "unauthenticated" and result.problem is not None
    assert result.problem.status == 401
    assert TOKEN not in str(result.problem.body())


def test_two_authorization_headers_are_refused() -> None:
    result = check("GET", [("authorization", f"Bearer {TOKEN}")] * 2)
    assert slug(result) == "unauthenticated"


@pytest.mark.parametrize(
    "marker",
    [
        ("Origin", ORIGIN),
        ("Sec-Fetch-Site", "same-site"),
        ("Sec-Fetch-Mode", "cors"),
        ("Sec-Fetch-Dest", "empty"),
    ],
)
def test_a_bearer_token_from_a_browser_is_refused(marker: tuple[str, str]) -> None:
    result = check("GET", {"Authorization": f"Bearer {TOKEN}", marker[0]: marker[1]})
    assert slug(result) == "wrong-transport"
    assert result.credential is None


@pytest.mark.parametrize("value", ["", "short", "A" * 44, TOKEN + "="])
def test_a_malformed_cookie_is_the_generic_401(value: str) -> None:
    result = check("GET", {"Cookie": f"{SESSION_COOKIE}={value}"})
    assert slug(result) == "unauthenticated"


def test_without_the_csrf_key_a_cookie_is_never_accepted() -> None:
    result = check_credentials(request("GET", COOKIE), csrf_key=None, allowed_origins=ORIGINS)
    assert slug(result) == "unauthenticated"


# ------------------------------------------------------------- Origin and CSRF


def test_unsafe_cookie_request_with_origin_and_csrf_is_accepted() -> None:
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        result = check(method, UNSAFE_OK)
        assert result.problem is None and result.credential is not None
    for site in ("same-origin", "same-site"):
        assert check("POST", {**UNSAFE_OK, "Sec-Fetch-Site": site}).problem is None


@pytest.mark.parametrize(
    "origin",
    [
        None,
        "null",
        "https://evil.example",
        "https://app.example.com.evil.example",
        "https://app.example.com/",
        "https://APP.example.com",
        "http://app.example.com",
        "https://app.example.com:443",
        "app.example.com",
        "",
    ],
)
def test_missing_malformed_or_unapproved_origin_is_refused(origin: str | None) -> None:
    headers = {**COOKIE, "X-CSRF-Token": CSRF}
    if origin is not None:
        headers["Origin"] = origin
    result = check("POST", headers)
    assert slug(result) == "origin-not-allowed"
    assert result.problem is not None and result.problem.status == 403
    if origin:
        assert origin not in str(result.problem.body())


def test_two_origin_headers_are_refused() -> None:
    headers = [*COOKIE.items(), ("Origin", ORIGIN), ("Origin", ORIGIN), ("X-CSRF-Token", CSRF)]
    assert slug(check("POST", headers)) == "origin-not-allowed"


@pytest.mark.parametrize("site", ["cross-site", "none", "bogus"])
def test_contradicting_fetch_metadata_is_refused_even_with_an_allowed_origin(site: str) -> None:
    assert slug(check("POST", {**UNSAFE_OK, "Sec-Fetch-Site": site})) == "origin-not-allowed"


def test_sec_fetch_site_alone_never_substitutes_for_an_origin() -> None:
    headers = {**COOKIE, "X-CSRF-Token": CSRF, "Sec-Fetch-Site": "same-site"}
    assert slug(check("POST", headers)) == "origin-not-allowed"
    headers["Sec-Fetch-Site"] = "same-origin"
    assert slug(check("POST", headers)) == "origin-not-allowed"


@pytest.mark.parametrize(
    "csrf",
    [
        None,
        "",
        "A" * 43,
        csrf_token(b"x" * 32, DIGEST),  # another key
        csrf_token(CSRF_KEY, token_digest(new_session_token())),  # another session
        CSRF + "A",
        CSRF.lower() if CSRF.lower() != CSRF else CSRF.upper(),
    ],
)
def test_missing_or_invalid_csrf_token_is_refused(csrf: str | None) -> None:
    headers = {**COOKIE, "Origin": ORIGIN}
    if csrf is not None:
        headers["X-CSRF-Token"] = csrf
    result = check("POST", headers)
    assert slug(result) == "csrf-token-invalid"
    assert result.problem is not None and result.problem.status == 403


def test_two_csrf_headers_are_refused() -> None:
    headers = [*COOKIE.items(), ("Origin", ORIGIN), ("X-CSRF-Token", CSRF), ("X-CSRF-Token", CSRF)]
    assert slug(check("POST", headers)) == "csrf-token-invalid"


def test_bearer_requests_need_no_csrf_or_origin() -> None:
    result = check("POST", {"Authorization": f"Bearer {TOKEN}"})
    assert result.problem is None and result.credential is not None


def test_browser_origin_check_for_web_sign_in() -> None:
    assert check_browser_origin(request("POST", {"Origin": ORIGIN}), ORIGINS) is None
    assert check_browser_origin(request("POST", {}), ORIGINS) is not None
    assert check_browser_origin(request("POST", {"Origin": ORIGIN}), ()) is not None


# ------------------------------------------------------------------ client IP


def test_client_ip_is_the_peer_address_only() -> None:
    forwarded = {"X-Forwarded-For": "198.51.100.1", "Forwarded": "for=198.51.100.1"}
    assert client_ip(request(headers=forwarded)) == "203.0.113.7"
    assert client_ip(request(client=("2001:DB8:0:0::1", 1))) == "2001:db8::/64"
    assert client_ip(request(client=("::ffff:203.0.113.9", 1))) == "203.0.113.9"


def test_one_ipv6_slash_64_is_one_rate_limit_subject() -> None:
    same = {
        client_ip(request(client=(f"2001:db8:1:2:{suffix}", 1)))
        for suffix in ("0:0:0:1", "ffff:ffff:ffff:ffff", "dead:beef:0:7")
    }
    assert same == {"2001:db8:1:2::/64"}
    assert client_ip(request(client=("2001:db8:1:3::1", 1))) == "2001:db8:1:3::/64"
    assert client_ip(request(client=None)) == "unknown"
    assert client_ip(request(client=("testclient", 1))) == "testclient"


# --------------------------------------------------------------------- cookies


def _set_cookie(response: Response) -> SimpleCookie:
    header = response.headers["set-cookie"]
    jar: SimpleCookie = SimpleCookie()
    jar.load(header)
    return jar


def test_session_cookie_attributes() -> None:
    response = Response()
    set_session_cookie(response, TOKEN, timedelta(days=7))
    header = response.headers["set-cookie"]
    morsel = _set_cookie(response)[SESSION_COOKIE]
    assert morsel.value == TOKEN
    assert morsel["path"] == "/"
    assert morsel["max-age"] == str(7 * 24 * 3600)
    assert morsel["secure"] and morsel["httponly"]
    assert morsel["samesite"].lower() == "strict"
    assert morsel["domain"] == ""  # host-only, as the __Host- prefix requires
    assert "domain=" not in header.lower()


def test_clearing_the_cookie_keeps_the_prefix_attributes() -> None:
    response = Response()
    clear_session_cookie(response)
    morsel = _set_cookie(response)[SESSION_COOKIE]
    assert morsel.value == ""
    assert morsel["max-age"] == "0"
    assert morsel["secure"] and morsel["httponly"] and morsel["path"] == "/"


# ------------------------------------------------------------------------ CORS


def _cors_client(origins: tuple[str, ...]) -> TestClient:
    app = create_app()
    app.state.auth = AuthRuntime(
        rate_limit_key=b"r" * 32,
        email_token_key=b"e" * 32,
        csrf_key=CSRF_KEY,
        web_origins=origins,
        hasher=PasswordHasher(Argon2Parameters(time_cost=1, memory_cost_kib=1024, parallelism=1)),
    )
    return TestClient(app, raise_server_exceptions=False)


def _preflight(client: TestClient, origin: str, headers: str = "content-type,x-csrf-token") -> Any:
    return client.options(
        "/v1/auth/session",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "DELETE",
            "Access-Control-Request-Headers": headers,
        },
    )


def test_cors_reflects_only_the_exact_allowed_origin_with_credentials() -> None:
    client = _cors_client(ORIGINS)
    allowed = _preflight(client, ORIGIN)
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == ORIGIN
    assert allowed.headers["access-control-allow-credentials"] == "true"
    assert "origin" in allowed.headers["vary"].lower()
    simple = client.get("/health", headers={"Origin": ORIGIN})
    assert simple.headers["access-control-allow-origin"] == ORIGIN
    assert simple.headers["access-control-allow-credentials"] == "true"


@pytest.mark.parametrize(
    "origin", ["https://evil.example", "null", "https://app.example.com.evil.example"]
)
def test_cors_never_allows_another_origin_or_a_wildcard(origin: str) -> None:
    client = _cors_client(ORIGINS)
    refused = _preflight(client, origin)
    assert refused.status_code == 400
    assert "access-control-allow-origin" not in refused.headers
    simple = client.get("/health", headers={"Origin": origin})
    assert "access-control-allow-origin" not in simple.headers
    assert "*" not in simple.headers.get("access-control-allow-origin", "")


def test_cors_never_allows_a_browser_to_send_authorization() -> None:
    refused = _preflight(_cors_client(ORIGINS), ORIGIN, headers="authorization")
    assert refused.status_code == 400
    assert "authorization" not in refused.headers.get("access-control-allow-headers", "").lower()


def test_without_configured_origins_no_cors_header_is_ever_sent() -> None:
    client = _cors_client(())
    response = client.get("/health", headers={"Origin": ORIGIN})
    assert not [name for name in response.headers if name.startswith("access-control-")]
    # Before startup (no runtime) as well.
    plain = TestClient(create_app()).get("/health", headers={"Origin": ORIGIN})
    assert not [name for name in plain.headers if name.startswith("access-control-")]
