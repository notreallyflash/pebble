"""Exact-origin CORS with credentials (O9).

The allowed origins come from settings, which the application reads only at startup (so the
OpenAPI document can be generated without them). This middleware therefore builds
Starlette's ``CORSMiddleware`` from ``app.state.auth.web_origins`` on first use.

* Only the configured exact origins are ever reflected; never ``*``, never a pattern.
* ``Access-Control-Allow-Credentials: true`` (the session cookie).
* Allowed request headers: ``Content-Type`` and ``X-CSRF-Token`` only.
  ``Authorization`` is deliberately absent, so a browser script can never send a bearer token
  cross-origin.
* With no origins configured, or before startup, no CORS header is ever added.

CORS only decides whether a browser lets a script read a response; it is not access
control. Unsafe cookie requests are refused on the server by the Origin and CSRF checks
(``app.auth.transport``) whatever CORS says.
"""

from __future__ import annotations

from typing import Final

from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

ALLOWED_METHODS: Final = ("GET", "POST", "PUT", "PATCH", "DELETE")
ALLOWED_HEADERS: Final = ("Content-Type", "X-CSRF-Token")
EXPOSED_HEADERS: Final = ("Retry-After", "Idempotent-Replayed")
PREFLIGHT_MAX_AGE: Final = 600


class ExactOriginCORSMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._origins: tuple[str, ...] = ()
        self._cors: CORSMiddleware | None = None

    def _middleware(self, origins: tuple[str, ...]) -> CORSMiddleware:
        if self._cors is None or origins != self._origins:
            self._cors = CORSMiddleware(
                self.app,
                allow_origins=list(origins),
                allow_methods=list(ALLOWED_METHODS),
                allow_headers=list(ALLOWED_HEADERS),
                allow_credentials=True,
                expose_headers=list(EXPOSED_HEADERS),
                max_age=PREFLIGHT_MAX_AGE,
            )
            self._origins = origins
        return self._cors

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        runtime = getattr(getattr(scope.get("app"), "state", None), "auth", None)
        origins: tuple[str, ...] = getattr(runtime, "web_origins", ())
        if not origins:
            await self.app(scope, receive, send)
            return
        await self._middleware(origins)(scope, receive, send)
