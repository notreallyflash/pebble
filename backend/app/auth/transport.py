"""Credential transport: Web cookie or Android bearer, never both (O8, O9; correction A).

Everything here is a pure check on request headers: no database access, so a malformed or
cross-site request is refused before it can use a pooled connection.

* **Web** sessions travel only in the host-only ``__Host-pebble_session`` cookie
  (``Secure; HttpOnly; SameSite=Strict; Path=/``, no ``Domain``). Every unsafe request
  carrying it must come from an exactly allowed ``Origin``, must not be marked cross-site by
  ``Sec-Fetch-Site`` (an extra check, never sufficient alone), and must carry
  ``X-CSRF-Token`` = HMAC(CSRF key, SHA-256(session token)).
* **Android** sessions travel only in ``Authorization: Bearer <token>``. A bearer request that
  carries browser markers (``Origin`` or any ``Sec-Fetch-*`` header) is refused, so a script in
  a browser can never use a bearer token, nor obtain one from the Android sign-in route.
* A request presenting both a session cookie and an ``Authorization`` header is refused.
* Which transport a session may use is fixed by the route that created it (``web`` from the
  Web sign-in route, ``android`` from the Android one); the session lookup enforces the match.
  No request field ever chooses it.

Problems never echo a token, a header value or an origin.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Final, Literal

from starlette.requests import Request
from starlette.responses import Response

from app.auth.crypto import csrf_token_matches, is_well_formed_token, token_digest
from app.errors import Problem

SESSION_COOKIE: Final = "__Host-pebble_session"
CSRF_HEADER: Final = "X-CSRF-Token"
SAFE_METHODS: Final = frozenset({"GET", "HEAD", "OPTIONS"})
# Sec-Fetch-Site values compatible with an allowed origin (app.<domain> -> api.<domain> is
# same-site). "cross-site" and "none" are refused on unsafe requests.
_ACCEPTED_FETCH_SITES: Final = frozenset({"same-origin", "same-site"})
_BROWSER_MARKERS: Final = ("origin", "sec-fetch-site", "sec-fetch-mode", "sec-fetch-dest")

Transport = Literal["cookie", "bearer"]
ClientType = Literal["web", "android"]
CLIENT_TYPE_OF: Final[dict[Transport, ClientType]] = {"cookie": "web", "bearer": "android"}


@dataclass(frozen=True, slots=True)
class PresentedCredential:
    """A well-formed session token as presented, reduced at once to its SHA-256 digest."""

    transport: Transport
    token_digest: bytes = field(repr=False)

    @property
    def client_type(self) -> ClientType:
        return CLIENT_TYPE_OF[self.transport]


@dataclass(frozen=True, slots=True)
class CredentialCheck:
    """The outcome of the header checks: a credential, a refusal, or neither."""

    credential: PresentedCredential | None = None
    problem: Problem | None = None


# ------------------------------------------------------------------------ problems


def unauthenticated() -> Problem:
    """The single generic answer for a missing, unknown, expired or revoked session."""
    return Problem(401, "unauthenticated", "Authentication required")


def ambiguous_credentials() -> Problem:
    return Problem(
        400,
        "ambiguous-credentials",
        "Ambiguous credentials",
        "Send either the session cookie or an Authorization header, not both.",
    )


def wrong_transport() -> Problem:
    return Problem(
        400,
        "wrong-transport",
        "Credential not accepted here",
        "This route does not accept requests from a browser or with this credential.",
    )


def origin_not_allowed() -> Problem:
    return Problem(403, "origin-not-allowed", "Origin not allowed")


def csrf_token_invalid() -> Problem:
    return Problem(403, "csrf-token-invalid", "CSRF token missing or invalid")


# ------------------------------------------------------------------------ checks


def has_browser_markers(request: Request) -> bool:
    return any(name in request.headers for name in _BROWSER_MARKERS)


def check_browser_origin(request: Request, allowed_origins: tuple[str, ...]) -> Problem | None:
    """Exact allowed ``Origin`` (missing, ``null``, malformed or unknown is refused), and no
    contradicting ``Sec-Fetch-Site``. ``Sec-Fetch-Site`` alone never proves anything."""
    origins = request.headers.getlist("origin")
    if len(origins) != 1 or origins[0] not in allowed_origins:
        return origin_not_allowed()
    fetch_site = request.headers.getlist("sec-fetch-site")
    if len(fetch_site) > 1 or (fetch_site and fetch_site[0] not in _ACCEPTED_FETCH_SITES):
        return origin_not_allowed()
    return None


def check_public_request(request: Request, allowed_origins: tuple[str, ...]) -> Problem | None:
    """Transport rules for the unauthenticated routes (registration, verification, resend,
    password reset request and completion). They run without ``CurrentSession``, so they
    apply these rules themselves; no credential is ever read, looked up or adopted.

    * A session cookie together with an ``Authorization`` header: ``400`` (ambiguous).
    * Any ``Authorization`` header: ``400`` (wrong transport). These routes authenticate
      nobody, so a client must not send a credential they would silently ignore; the
      Android app sends none here.
    * A browser request (any ``Origin`` or ``Sec-Fetch-*`` header), or any request carrying
      the session cookie (only browsers hold it), must pass ``check_browser_origin``:
      exactly one allowed ``Origin`` (missing, ``null``, malformed or unknown is refused) and
      no ``Sec-Fetch-Site`` other than ``same-origin`` or ``same-site``: ``403``. Presenting
      a cookie, valid or not, never relaxes this.
    * A request without browser markers, cookie or ``Authorization`` (the Android app)
      passes. No CSRF token applies: there is no session.
    """
    has_cookie = SESSION_COOKIE in request.cookies
    has_authorization = "authorization" in request.headers
    if has_cookie and has_authorization:
        return ambiguous_credentials()
    if has_authorization:
        return wrong_transport()
    if has_cookie or has_browser_markers(request):
        return check_browser_origin(request, allowed_origins)
    return None


def _bearer_token(request: Request) -> str | Problem | None:
    values = request.headers.getlist("authorization")
    if not values:
        return None
    if len(values) != 1:
        return unauthenticated()
    scheme, _, token = values[0].partition(" ")
    if scheme.lower() != "bearer" or not is_well_formed_token(token):
        return unauthenticated()
    return token


def check_credentials(
    request: Request, *, csrf_key: bytes | None, allowed_origins: tuple[str, ...]
) -> CredentialCheck:
    """Read the request's session credential and apply every transport rule.

    ``csrf_key`` may be None only when the application has not started; a request that
    presents a credential is then refused as unauthenticated.
    """
    cookie = request.cookies.get(SESSION_COOKIE)
    bearer = _bearer_token(request)
    if cookie is not None and "authorization" in request.headers:
        return CredentialCheck(problem=ambiguous_credentials())
    if isinstance(bearer, Problem):
        return CredentialCheck(problem=bearer)
    if bearer is not None:
        if has_browser_markers(request):
            return CredentialCheck(problem=wrong_transport())
        return CredentialCheck(PresentedCredential("bearer", token_digest(bearer)))
    if cookie is None:
        return CredentialCheck()
    if not is_well_formed_token(cookie) or csrf_key is None:
        return CredentialCheck(problem=unauthenticated())
    digest = token_digest(cookie)
    if request.method not in SAFE_METHODS:
        refused = check_browser_origin(request, allowed_origins)
        if refused is not None:
            return CredentialCheck(problem=refused)
        presented = request.headers.getlist(CSRF_HEADER.lower())
        token = presented[0] if len(presented) == 1 else None
        if not csrf_token_matches(csrf_key, digest, token):
            return CredentialCheck(problem=csrf_token_invalid())
    return CredentialCheck(PresentedCredential("cookie", digest))


IPV6_SUBJECT_PREFIX: Final = 64


def client_ip(request: Request) -> str:
    """The rate-limit subject for the peer address the ASGI server reports.

    * IPv4: the address. IPv4-mapped IPv6 (``::ffff:a.b.c.d``) is treated as IPv4.
    * IPv6: the /64 network (``2001:db8:1:2::/64``). One subscriber or cloud instance
      normally holds a whole /64, so per-address limits would be trivially bypassed.
    * Forwarded headers are never read here. The server rewrites the peer address only for
      explicitly trusted proxies (N6: uvicorn ``--forwarded-allow-ips``; locally and in
      tests ``--no-proxy-headers``). A peer without an address (not expected over TCP)
      shares the single subject ``unknown``.
    """
    host = request.client.host if request.client else ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host or "unknown"
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return address.ipv4_mapped.compressed
        network = ipaddress.IPv6Network((address, IPV6_SUBJECT_PREFIX), strict=False)
        return network.compressed
    return address.compressed


# ------------------------------------------------------------------------ cookies


def set_session_cookie(response: Response, token: str, max_age: timedelta) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(max_age.total_seconds()),
        path="/",
        secure=True,
        httponly=True,
        samesite="strict",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="strict")
