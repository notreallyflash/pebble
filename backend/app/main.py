"""Pebble FastAPI application factory.

``create_app()`` builds the application without settings, secrets or a database, so the
OpenAPI document can be generated anywhere (``app.openapi_export``). Everything that needs the
database happens in the lifespan, at server startup:

0. every route is checked: endpoints and dependencies that use ``DbSession`` must be ``def``;
1. settings are read from ``PEBBLE_*`` environment variables (unless passed in);
2. the runtime engine is created (``app.db.engine``);
3. the §5.1 role guard runs (``app.db.role_guard``); any failure refuses startup;
4. the request session factory and the authentication runtime (keys, exact browser origins,
   password hasher, breached-password checker; ``app.auth.runtime``) are published on
   ``app.state``;
5. the background worker (``app.auth.worker``: email dispatch when SMTP is configured, the
   maintenance pass when enabled) starts on its own one-connection engine.

On shutdown the worker is stopped first, then the engine is disposed, closing every pooled
connection.

Every error response is problem details (``app.errors``). The OpenAPI document declares that
as each operation's ``default`` response with the ``application/problem+json`` media type, and
operations that accept input also declare the exact 422 body (``ValidationProblemDetails``)
in place of FastAPI's built-in validation-error schema.

Authentication (T3 B2): the document declares three security schemes, the Web session cookie
(``sessionCookie``), the CSRF header that must accompany it on unsafe requests (``csrfToken``)
and the Android opaque bearer token (``bearerToken``). CORS is exact-origin with credentials
(``app.auth.cors``), outside every other user middleware so that error responses carry it too.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Final

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from starlette.concurrency import run_in_threadpool

from app.api import auth, categories, health, invitations, me, spaces, transactions, wallets
from app.auth.cors import ExactOriginCORSMiddleware
from app.auth.runtime import AuthRuntime
from app.auth.transport import CSRF_HEADER, SESSION_COOKIE
from app.auth.worker import BackgroundWorker, build_worker
from app.config import Settings, load_settings
from app.db.engine import engine_from_settings
from app.db.role_guard import check_runtime_role
from app.db.session import assert_sync_database_endpoints, create_session_factory
from app.errors import (
    PROBLEM_MEDIA_TYPE,
    DatabaseErrorRedactionMiddleware,
    ProblemDetails,
    ValidationProblemDetails,
    install_error_handlers,
)

API_TITLE: Final = "Pebble API"
API_VERSION: Final = "0.1.0"
PROBLEM_RESPONSE: Final[dict[int | str, dict[str, Any]]] = {
    "default": {"model": ProblemDetails, "description": "Problem details (RFC 9457)"},
}


_SCHEMA_REF: Final = "#/components/schemas/{model}"

SECURITY_SCHEMES: Final[dict[str, dict[str, str]]] = {
    "sessionCookie": {
        "type": "apiKey",
        "in": "cookie",
        "name": SESSION_COOKIE,
        "description": "Web session: host-only, Secure, HttpOnly, SameSite=Strict cookie set by"
        " POST /v1/auth/web/sign-in. Never readable by scripts.",
    },
    "csrfToken": {
        "type": "apiKey",
        "in": "header",
        "name": CSRF_HEADER,
        "description": "Required with sessionCookie on every unsafe request, together with an"
        " allowed Origin. Returned by Web sign-in and GET /v1/auth/session.",
    },
    "bearerToken": {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "opaque",
        "description": "Android session: opaque token returned once by"
        " POST /v1/auth/android/sign-in. Not accepted from browsers.",
    },
}


def _problem_responses(schema: dict[str, Any]) -> dict[str, Any]:
    """Describe error responses as they are sent.

    * ``default`` (any problem) is ``application/problem+json``, not ``application/json``.
    * Operations that accept input (parameters or a body) also declare ``422`` with the exact
      ``ValidationProblemDetails`` body. FastAPI omits its own 422 (``HTTPValidationError``)
      when a ``default`` response exists, and that schema would be wrong for Pebble anyway.
    * An operation that declares further ``422`` problem types (``app.api.problems``) keeps
      their description: its ``422`` body is the validation problem or a plain problem.
    """
    needs_validation_schema = False
    for path_item in schema.get("paths", {}).values():
        for operation in path_item.values():
            responses = operation.get("responses", {})
            default = responses.get("default")
            if default and "application/json" in default.get("content", {}):
                default["content"] = {
                    PROBLEM_MEDIA_TYPE: default["content"].pop("application/json"),
                }
            if operation.get("parameters") or operation.get("requestBody"):
                validation = {"$ref": _SCHEMA_REF.format(model="ValidationProblemDetails")}
                named = responses.get("422")
                if named is None:
                    responses["422"] = {
                        "description": "Validation failed",
                        "content": {PROBLEM_MEDIA_TYPE: {"schema": validation}},
                    }
                else:
                    named["description"] = f"Validation failed. {named['description']}"
                    named["content"] = {
                        PROBLEM_MEDIA_TYPE: {
                            "schema": {
                                "anyOf": [
                                    validation,
                                    {"$ref": _SCHEMA_REF.format(model="ProblemDetails")},
                                ]
                            }
                        }
                    }
                needs_validation_schema = True
    if needs_validation_schema:
        model_schema = ValidationProblemDetails.model_json_schema(
            ref_template=_SCHEMA_REF, mode="serialization"
        )
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        components.update(model_schema.pop("$defs", {}))
        components["ValidationProblemDetails"] = model_schema
    return schema


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Checked against every route registered by now, before any connection is made.
        assert_sync_database_endpoints(app)
        active = settings if settings is not None else load_settings()
        engine = engine_from_settings(active)
        runtime: AuthRuntime | None = None
        worker: BackgroundWorker | None = None
        try:
            await run_in_threadpool(check_runtime_role, engine)
            app.state.engine = engine
            app.state.session_factory = create_session_factory(engine)
            runtime = AuthRuntime.from_settings(active)
            app.state.auth = runtime
            worker = build_worker(active, runtime.email_token_key)
            if worker is not None:
                worker.start()
            yield
        finally:
            # Each resource is released even if releasing an earlier one fails.
            try:
                if worker is not None:
                    await run_in_threadpool(worker.stop)
            finally:
                try:
                    if runtime is not None:
                        runtime.close()
                finally:
                    app.state.auth = None
                    app.state.session_factory = None
                    app.state.engine = None
                    await run_in_threadpool(engine.dispose)

    app = FastAPI(
        title=API_TITLE,
        version=API_VERSION,
        lifespan=lifespan,
        redoc_url=None,
        responses=PROBLEM_RESPONSE,
    )
    app.state.engine = None
    app.state.session_factory = None
    app.state.auth = None
    install_error_handlers(app)
    # Innermost user middleware: Starlette runs it just inside ServerErrorMiddleware.
    app.add_middleware(DatabaseErrorRedactionMiddleware)
    # Added last, so it is the outermost user middleware.
    app.add_middleware(ExactOriginCORSMiddleware)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(me.router)
    app.include_router(spaces.router)
    app.include_router(invitations.router)
    app.include_router(wallets.router)
    app.include_router(categories.router)
    app.include_router(transactions.router)

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            app.openapi_schema = _problem_responses(
                get_openapi(
                    title=app.title,
                    version=app.version,
                    openapi_version=app.openapi_version,
                    routes=app.routes,
                )
            )
            components = app.openapi_schema.setdefault("components", {})
            components["securitySchemes"] = SECURITY_SCHEMES
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
    return app
