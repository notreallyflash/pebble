"""Endpoint dependencies for authenticated routes.

``CurrentSession`` is the verified caller's session. It shares the request's ``DbSession``
(FastAPI caches the dependency per request), so the lookup, the identity and the endpoint's
own queries all run in one transaction on one connection. Without a valid credential it
raises the problem recorded by the transport checks or the lookup: 400 for ambiguous or
misplaced credentials, 403 for a refused Origin or CSRF token, otherwise the generic 401.

Public routes (binding for B3). Transport problems (ambiguous credentials, a bearer token
from a browser, a refused Origin or CSRF token, an unknown session) are only *recorded* by the
request session; ``CurrentSession`` raises them. A route that does not declare
``CurrentSession`` never sees them: a refused cookie request simply runs without identity. The
unauthenticated B3 routes (registration, email verification, verification resend, password
reset request and completion) must therefore enforce the browser rules themselves, as Web
sign-in does: a request carrying ``Origin`` must carry exactly an allowed one, a request marked
``Sec-Fetch-Site: cross-site`` or ``none`` is refused, and neither may rely on
``CurrentSession``. Requests without browser markers (the Android app) are not subject to
Origin checks, and CSRF tokens do not apply because there is no session.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.auth.sessions import AuthenticatedSession
from app.auth.transport import unauthenticated
from app.db.session import DbSession, auth_state


def require_session(session: DbSession) -> AuthenticatedSession:
    state = auth_state(session)
    if state.session is not None:
        return state.session
    raise state.problem if state.problem is not None else unauthenticated()


CurrentSession = Annotated[AuthenticatedSession, Depends(require_session)]
