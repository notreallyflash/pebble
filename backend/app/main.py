"""Pebble FastAPI application factory.

``create_app()`` builds the application without settings, secrets or a database, so the
OpenAPI document can be generated anywhere (``app.openapi_export``). Everything that needs the
database happens in the lifespan, at server startup:

0. every route is checked: endpoints and dependencies that use ``DbSession`` must be ``def``;
1. settings are read from ``PEBBLE_*`` environment variables (unless passed in);
2. the runtime engine is created (``app.db.engine``);
3. the §5.1 role guard runs (``app.db.role_guard``); any failure refuses startup;
4. the request session factory is published on ``app.state``.

On shutdown the engine is disposed, closing every pooled connection.

Every error response is problem details (``app.errors``). The OpenAPI document declares that
as each operation's ``default`` response with the ``application/problem+json`` media type, and
operations that accept input also declare the exact 422 body (``ValidationProblemDetails``)
in place of FastAPI's built-in validation-error schema.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Final

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from starlette.concurrency import run_in_threadpool

from app.api import health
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


def _problem_responses(schema: dict[str, Any]) -> dict[str, Any]:
    """Describe error responses as they are sent.

    * ``default`` (any problem) is ``application/problem+json``, not ``application/json``.
    * Operations that accept input (parameters or a body) also declare ``422`` with the exact
      ``ValidationProblemDetails`` body. FastAPI omits its own 422 (``HTTPValidationError``)
      when a ``default`` response exists, and that schema would be wrong for Pebble anyway.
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
                responses["422"] = {
                    "description": "Validation failed",
                    "content": {
                        PROBLEM_MEDIA_TYPE: {
                            "schema": {"$ref": _SCHEMA_REF.format(model="ValidationProblemDetails")}
                        }
                    },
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
        try:
            await run_in_threadpool(check_runtime_role, engine)
            app.state.engine = engine
            app.state.session_factory = create_session_factory(engine)
            yield
        finally:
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
    install_error_handlers(app)
    # Innermost user middleware: Starlette runs it just inside ServerErrorMiddleware.
    app.add_middleware(DatabaseErrorRedactionMiddleware)
    app.include_router(health.router)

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
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
    return app
