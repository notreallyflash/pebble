"""Authentication state built once at startup, and the header-level credential dependency.

``AuthRuntime`` holds the decoded keys (N5), the allowed browser origins (O9), the
password hasher (O4) and the breached-password checker (O3). The application lifespan
publishes it on ``app.state.auth``; nothing here reads the environment.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fastapi import Request

from app.auth.breach import BreachChecker, DisabledBreachChecker, HibpRangeChecker
from app.auth.passwords import PasswordHasher
from app.auth.sessions import AuthenticatedSession
from app.auth.transport import CredentialCheck, check_credentials
from app.config import Settings, decode_key
from app.errors import Problem


@dataclass(frozen=True, slots=True)
class AuthRuntime:
    rate_limit_key: bytes = field(repr=False)
    email_token_key: bytes = field(repr=False)
    csrf_key: bytes = field(repr=False)
    web_origins: tuple[str, ...]
    hasher: PasswordHasher
    breach: BreachChecker = field(default_factory=DisabledBreachChecker)

    @classmethod
    def from_settings(cls, settings: Settings, hasher: PasswordHasher | None = None) -> AuthRuntime:
        breach: BreachChecker = (
            HibpRangeChecker(settings.hibp_base_url)
            if settings.hibp_enabled
            else DisabledBreachChecker()
        )
        return cls(
            rate_limit_key=decode_key(settings.rate_limit_hmac_key),
            email_token_key=decode_key(settings.email_token_key),
            csrf_key=decode_key(settings.csrf_key),
            web_origins=settings.web_origins,
            hasher=hasher if hasher is not None else PasswordHasher(),
            breach=breach,
        )

    def close(self) -> None:
        close = getattr(self.breach, "close", None)
        if close is not None:
            close()


class AuthNotReadyError(RuntimeError):
    """The application lifespan has not created the authentication runtime."""


def auth_runtime(request: Request) -> AuthRuntime:
    runtime: AuthRuntime | None = getattr(request.app.state, "auth", None)
    if runtime is None:
        raise AuthNotReadyError("authentication is not initialised (lifespan not running)")
    return runtime


def presented_credential(request: Request) -> CredentialCheck:
    """FastAPI dependency: the request's credential after every transport rule (no database)."""
    runtime: AuthRuntime | None = getattr(request.app.state, "auth", None)
    return check_credentials(
        request,
        csrf_key=runtime.csrf_key if runtime is not None else None,
        allowed_origins=runtime.web_origins if runtime is not None else (),
    )


@dataclass(frozen=True, slots=True)
class AuthState:
    """What the request transaction established about the caller."""

    session: AuthenticatedSession | None = None
    problem: Problem | None = None
