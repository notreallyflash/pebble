"""Authentication routes under ``/v1/auth`` (T3 B2: sessions, identity and transport).

* ``POST /v1/auth/web/sign-in``: Web only. Requires an exactly allowed ``Origin`` (login
  CSRF) and no ``Authorization`` header; issues the ``__Host-pebble_session`` cookie and the
  CSRF token. The session token is never in the body. A session the browser already holds
  for the same account is revoked; the presented token is never adopted.
* ``POST /v1/auth/android/sign-in``: Android only. Refuses any request with browser markers
  (``Origin``, ``Sec-Fetch-*``), a session cookie or an ``Authorization`` header; returns the
  opaque bearer token once, in the body, and sets no cookie.
* ``GET /v1/auth/session``: the caller's account and session; the CSRF token for cookie
  sessions. Never the token or its digest.
* ``DELETE /v1/auth/session``: sign-out. Revokes the current session only and clears the
  cookie; idempotent (no valid session is not an error), but the Origin and CSRF rules for
  unsafe cookie requests still apply.
* ``POST /v1/auth/sessions/revoke-others``: revokes every other session of the account and
  keeps the current one.

T3 B3 (registration and email lifecycle; ``app.auth.registration``, ``password_reset``,
``password_change``):

* ``POST /v1/auth/registrations``: an email address only; ``202``, the same body for new and
  existing addresses; never signs in.
* ``POST /v1/auth/email-verifications/check``: whether a verification token can be used;
  ``204`` with no body (never the address); consumes nothing.
* ``POST /v1/auth/email-verifications``: consumes a verification token and creates the
  account's password; ``204``; one generic ``400 invalid-token`` for every unusable token;
  never signs in.
* ``POST /v1/auth/email-verifications/resend``: ``202`` always.
* ``POST /v1/auth/password-resets``: ``202`` always.
* ``POST /v1/auth/password-resets/complete``: ``204``; revokes every session; never signs in.
* ``PUT /v1/auth/password``: signed in (cookie with Origin and CSRF token, or bearer);
  ``204``; revokes every other session and keeps the current one.

The six public routes are unauthenticated, so they never use ``CurrentSession`` and apply
the browser rules themselves through ``PublicRequest`` (``check_public_request``), before the
body is read. None of them uses ``DbSession``: they run short transactions on the engine, so
no pooled connection is held while HIBP or Argon2 runs. Neither does ``PUT /password``, for
the same reason (``app.auth.password_change``).

Every response is ``Cache-Control: no-store``.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Annotated, Any, Final, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import Engine, text

from app.auth import events
from app.auth.crypto import csrf_token, is_well_formed_token, token_digest
from app.auth.dependencies import CurrentSession
from app.auth.intake import accept_email_request
from app.auth.password_change import change_password
from app.auth.password_reset import complete_password_reset
from app.auth.registration import (
    accept_registration,
    check_verification_link,
    create_password,
)
from app.auth.runtime import AuthRuntime, auth_runtime, presented_credential
from app.auth.sessions import LIFETIMES, lock_account, revoke_account_sessions, revoke_session
from app.auth.sign_in import SignInResult, sign_in
from app.auth.transport import (
    SESSION_COOKIE,
    ClientType,
    CredentialCheck,
    ambiguous_credentials,
    check_browser_origin,
    check_public_request,
    clear_session_cookie,
    client_ip,
    has_browser_markers,
    set_session_cookie,
    unauthenticated,
    wrong_transport,
)
from app.db.session import DatabaseNotReadyError, DbSession, after_commit, auth_state

logger = logging.getLogger("pebble.auth")

router = APIRouter(prefix="/v1/auth", tags=["auth"])

NO_STORE: Final = {"Cache-Control": "no-store"}
# OpenAPI security requirements (see app.main for the schemes). A cookie request that changes
# state needs the CSRF header as well: both entries of one object are required together.
PUBLIC: Final[dict[str, Any]] = {"security": []}
READ_SECURITY: Final[dict[str, Any]] = {"security": [{"sessionCookie": []}, {"bearerToken": []}]}
UNSAFE_SECURITY: Final[dict[str, Any]] = {
    "security": [{"sessionCookie": [], "csrfToken": []}, {"bearerToken": []}]
}
# Generous bounds on raw input; the password policy maximum is applied after NFC.
MAX_EMAIL_INPUT: Final = 1024
MAX_PASSWORD_INPUT: Final = 1024
MAX_TOKEN_INPUT: Final = 256


class SignInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=MAX_EMAIL_INPUT)
    password: SecretStr = Field(min_length=1, max_length=MAX_PASSWORD_INPUT)


class SessionView(BaseModel):
    client_type: Literal["web", "android"]
    created_at: datetime
    idle_expires_at: datetime
    absolute_expires_at: datetime


class WebSignInResponse(BaseModel):
    account_id: UUID
    csrf_token: str
    session: SessionView


class AndroidSignInResponse(BaseModel):
    account_id: UUID
    token_type: Literal["Bearer"]
    token: str
    session: SessionView


class AccountView(BaseModel):
    id: UUID
    email: str
    email_verified: bool


class CurrentSessionResponse(BaseModel):
    account: AccountView
    session: SessionView
    csrf_token: str | None = Field(description="Present for Web (cookie) sessions only.")


class EmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=MAX_EMAIL_INPUT)


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr = Field(min_length=1, max_length=MAX_TOKEN_INPUT)


class PasswordCreation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr = Field(min_length=1, max_length=MAX_TOKEN_INPUT)
    password: SecretStr = Field(min_length=1, max_length=MAX_PASSWORD_INPUT)


class PasswordResetCompletion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr = Field(min_length=1, max_length=MAX_TOKEN_INPUT)
    password: SecretStr = Field(min_length=1, max_length=MAX_PASSWORD_INPUT)


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: SecretStr = Field(min_length=1, max_length=MAX_PASSWORD_INPUT)
    new_password: SecretStr = Field(min_length=1, max_length=MAX_PASSWORD_INPUT)


class Accepted(BaseModel):
    """The one body of every ``202``: it never says whether an account exists."""

    status: Literal["accepted"]
    detail: str


Runtime = Annotated[AuthRuntime, Depends(auth_runtime)]


def require_public_request(request: Request, runtime: Runtime) -> None:
    """Browser rules for the unauthenticated routes (they never use ``CurrentSession``)."""
    refused = check_public_request(request, runtime.web_origins)
    if refused is not None:
        raise refused


PublicRequest = Annotated[None, Depends(require_public_request)]


def _engine(request: Request) -> Engine:
    engine: Engine | None = getattr(request.app.state, "engine", None)
    if engine is None:
        raise DatabaseNotReadyError("the database is not initialised (lifespan not running)")
    return engine


def _sign_in(
    request: Request,
    runtime: AuthRuntime,
    body: SignInRequest,
    client_type: ClientType,
    replaces: bytes | None = None,
) -> SignInResult:
    return sign_in(
        _engine(request),
        runtime,
        email=body.email,
        password=body.password.get_secret_value(),
        ip=client_ip(request),
        client_type=client_type,
        replaces=replaces,
    )


@router.post(
    "/web/sign-in",
    response_model=WebSignInResponse,
    openapi_extra=PUBLIC,
    summary="Sign in from the Web app (session cookie)",
)
def web_sign_in(
    request: Request, response: Response, body: SignInRequest, runtime: Runtime
) -> WebSignInResponse:
    if "authorization" in request.headers:
        raise ambiguous_credentials()
    refused = check_browser_origin(request, runtime.web_origins)
    if refused is not None:
        raise refused
    held = request.cookies.get(SESSION_COOKIE)
    replaces = token_digest(held) if held is not None and is_well_formed_token(held) else None
    result = _sign_in(request, runtime, body, "web", replaces)
    set_session_cookie(response, result.token, LIFETIMES["web"].absolute)
    response.headers.update(NO_STORE)
    return WebSignInResponse(
        account_id=result.account_id,
        csrf_token=csrf_token(runtime.csrf_key, result.token_hash),
        session=SessionView(
            client_type="web",
            created_at=result.session.created_at,
            idle_expires_at=result.session.idle_expires_at,
            absolute_expires_at=result.session.absolute_expires_at,
        ),
    )


@router.post(
    "/android/sign-in",
    response_model=AndroidSignInResponse,
    openapi_extra=PUBLIC,
    summary="Sign in from the Android app (bearer token)",
)
def android_sign_in(
    request: Request, response: Response, body: SignInRequest, runtime: Runtime
) -> AndroidSignInResponse:
    if (
        has_browser_markers(request)
        or SESSION_COOKIE in request.cookies
        or "authorization" in request.headers
    ):
        raise wrong_transport()
    result = _sign_in(request, runtime, body, "android")
    response.headers.update(NO_STORE)
    return AndroidSignInResponse(
        account_id=result.account_id,
        token_type="Bearer",  # noqa: S106 - the RFC 6750 scheme name, not a secret
        token=result.token,
        session=SessionView(
            client_type="android",
            created_at=result.session.created_at,
            idle_expires_at=result.session.idle_expires_at,
            absolute_expires_at=result.session.absolute_expires_at,
        ),
    )


_ACCOUNT: Final = text(
    "SELECT a.email::text AS email, a.email_verified_at IS NOT NULL AS email_verified"
    " FROM app_auth.accounts AS a WHERE a.id = :account_id"
)


@router.get(
    "/session",
    response_model=CurrentSessionResponse,
    openapi_extra=READ_SECURITY,
    summary="The current account and session",
)
def current_session(
    session: DbSession, current: CurrentSession, runtime: Runtime, response: Response
) -> CurrentSessionResponse:
    account = session.execute(_ACCOUNT, {"account_id": current.account_id}).one()
    response.headers.update(NO_STORE)
    return CurrentSessionResponse(
        account=AccountView(
            id=current.account_id, email=account.email, email_verified=account.email_verified
        ),
        session=SessionView(
            client_type=current.client_type,
            created_at=current.created_at,
            idle_expires_at=current.idle_expires_at,
            absolute_expires_at=current.absolute_expires_at,
        ),
        csrf_token=(
            csrf_token(runtime.csrf_key, current.token_digest)
            if current.transport == "cookie"
            else None
        ),
    )


@router.delete(
    "/session",
    status_code=204,
    response_class=Response,
    openapi_extra=UNSAFE_SECURITY,
    summary="Sign out (revoke the current session)",
)
def sign_out(request: Request, session: DbSession) -> Response:
    state = auth_state(session)
    if state.session is not None:
        account_id = state.session.account_id
        if revoke_session(session.connection(), state.session.session_id, "sign_out"):
            after_commit(
                session,
                lambda: events.emit(
                    "auth.session.revoked", account_id=account_id, reason="sign_out"
                ),
            )
    elif state.problem is not None and state.problem.status != 401:
        # A refused Origin, CSRF token or transport is never treated as "already signed out".
        raise state.problem
    response = Response(status_code=204, headers=NO_STORE)
    if SESSION_COOKIE in request.cookies:
        clear_session_cookie(response)
    return response


@router.post(
    "/sessions/revoke-others",
    status_code=204,
    response_class=Response,
    openapi_extra=UNSAFE_SECURITY,
    summary="Revoke every other session of the account",
)
def revoke_other_sessions(session: DbSession, current: CurrentSession) -> Response:
    connection = session.connection()
    lock_account(connection, current.account_id)
    revoked = revoke_account_sessions(
        connection, current.account_id, "other_sessions_revoked", keep=current.session_id
    )
    if revoked:
        account_id = current.account_id
        after_commit(
            session,
            lambda: events.emit(
                "auth.session.revoked", account_id=account_id, reason="other_sessions_revoked"
            ),
        )
    return Response(status_code=204, headers=NO_STORE)


# ----------------------------------------------------------------- B3 public routes


def _accepted(response: Response, detail: str) -> Accepted:
    response.headers.update(NO_STORE)
    return Accepted(status="accepted", detail=detail)


@router.post(
    "/registrations",
    status_code=202,
    response_model=Accepted,
    openapi_extra=PUBLIC,
    summary="Register (the same 202 for new and existing addresses)",
)
def create_registration(
    request: Request,
    response: Response,
    _public: PublicRequest,
    body: EmailRequest,
    runtime: Runtime,
) -> Accepted:
    # Stores the request durably (no account is read) and commits before answering; the
    # background worker does the account-dependent work (app.auth.intake).
    accept_registration(_engine(request), runtime, email=body.email, ip=client_ip(request))
    return _accepted(response, "Check your inbox to continue.")


@router.post(
    "/email-verifications/check",
    status_code=204,
    response_class=Response,
    openapi_extra=PUBLIC,
    summary="Check that an emailed verification token can be used (consumes nothing)",
)
def check_email_verification(
    request: Request, _public: PublicRequest, body: TokenRequest, runtime: Runtime
) -> Response:
    check_verification_link(
        _engine(request), runtime, token=body.token.get_secret_value(), ip=client_ip(request)
    )
    return Response(status_code=204, headers=NO_STORE)


@router.post(
    "/email-verifications",
    status_code=204,
    response_class=Response,
    openapi_extra=PUBLIC,
    summary="Verify an email address and create the password with the emailed token",
)
def create_email_verification(
    request: Request, _public: PublicRequest, body: PasswordCreation, runtime: Runtime
) -> Response:
    create_password(
        _engine(request),
        runtime,
        token=body.token.get_secret_value(),
        password=body.password.get_secret_value(),
        ip=client_ip(request),
    )
    return Response(status_code=204, headers=NO_STORE)


@router.post(
    "/email-verifications/resend",
    status_code=202,
    response_model=Accepted,
    openapi_extra=PUBLIC,
    summary="Send a new verification email (the same 202 in every case)",
)
def resend_email_verification(
    request: Request,
    response: Response,
    _public: PublicRequest,
    body: EmailRequest,
    runtime: Runtime,
) -> Accepted:
    accept_email_request(
        _engine(request), runtime, "verification_resend", email=body.email, ip=client_ip(request)
    )
    return _accepted(response, "If the address needs verifying, a new link is on its way.")


@router.post(
    "/password-resets",
    status_code=202,
    response_model=Accepted,
    openapi_extra=PUBLIC,
    summary="Request a password reset email (the same 202 in every case)",
)
def create_password_reset(
    request: Request,
    response: Response,
    _public: PublicRequest,
    body: EmailRequest,
    runtime: Runtime,
) -> Accepted:
    accept_email_request(
        _engine(request), runtime, "password_reset", email=body.email, ip=client_ip(request)
    )
    return _accepted(response, "If the address has an account, a reset link is on its way.")


@router.post(
    "/password-resets/complete",
    status_code=204,
    response_class=Response,
    openapi_extra=PUBLIC,
    summary="Choose a new password with the emailed reset token (signs out everywhere)",
)
def complete_password_reset_route(
    request: Request, _public: PublicRequest, body: PasswordResetCompletion, runtime: Runtime
) -> Response:
    complete_password_reset(
        _engine(request),
        runtime,
        token=body.token.get_secret_value(),
        password=body.password.get_secret_value(),
        ip=client_ip(request),
    )
    return Response(status_code=204, headers=NO_STORE)


# ---------------------------------------------------------------- password change


@router.put(
    "/password",
    status_code=204,
    response_class=Response,
    openapi_extra=UNSAFE_SECURITY,
    summary="Change the password (signs out every other session)",
)
def change_password_route(
    request: Request,
    check: Annotated[CredentialCheck, Depends(presented_credential)],
    body: PasswordChangeRequest,
    runtime: Runtime,
) -> Response:
    # The CurrentSession rules (transport, Origin, CSRF, lookup) without the request
    # transaction, which would hold a pooled connection during Argon2.
    if check.problem is not None:
        raise check.problem
    if check.credential is None:
        raise unauthenticated()
    change_password(
        _engine(request),
        runtime,
        check.credential,
        current_password=body.current_password.get_secret_value(),
        new_password=body.new_password.get_secret_value(),
        ip=client_ip(request),
    )
    return Response(status_code=204, headers=NO_STORE)
