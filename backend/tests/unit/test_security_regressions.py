"""Security regression checks that need no database.

Behaviour is tested elsewhere (settings, engine, guard, sessions, errors, idempotency, money).
These checks guard properties that behaviour tests cannot see on their own: what is in the
locked dependency set, and what kinds of statements and references exist anywhere in the
application package. They inspect the syntax tree (not raw text), so comments and docstrings
that explain the rules do not trip them.
"""

from __future__ import annotations

import ast
import re
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

BACKEND = Path(__file__).resolve().parents[2]
APP = BACKEND / "app"
APP_FILES = sorted(APP.rglob("*.py"))

APPROVED_RUNTIME = {
    "sqlalchemy",
    "alembic",
    "psycopg",
    "fastapi",
    "pydantic-settings",
    "uvicorn",
    # T3 (N4, approved 2026-12-09): Argon2id, the HIBP range check, email normalisation.
    "argon2-cffi",
    "httpx",
    "email-validator",
}
APPROVED_DEV = {"pytest", "ruff", "mypy"}
FORBIDDEN_PACKAGES = {
    # No JWT, Redis, asyncpg, message broker or extra infrastructure (T3 N4).
    "pyjwt",
    "python-jose",
    "joserfc",
    "itsdangerous",
    "celery",
    "kombu",
    "pika",
    "aiosmtplib",
    "passlib",
    "bcrypt",
    "authlib",
    "psycopg-pool",
    "asyncpg",
    "redis",
    "aiosqlite",
    "supabase",
    "boto3",
}


def _lock() -> dict[str, Any]:
    return tomllib.loads((BACKEND / "uv.lock").read_text(encoding="utf-8"))


def _locked_packages() -> dict[str, dict[str, Any]]:
    return {package["name"]: package for package in _lock()["package"]}


def _requirement_names(requirements: list[str]) -> set[str]:
    return {re.split(r"[\[<>=!~; ]", req, maxsplit=1)[0].lower() for req in requirements}


# ------------------------------------------------------------------- dependencies


def test_direct_dependencies_are_exactly_the_approved_set() -> None:
    project = tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))
    assert _requirement_names(project["project"]["dependencies"]) == APPROVED_RUNTIME
    assert _requirement_names(project["dependency-groups"]["dev"]) == APPROVED_DEV


@pytest.mark.parametrize("package", sorted(FORBIDDEN_PACKAGES))
def test_forbidden_packages_are_absent_from_the_lock(package: str) -> None:
    assert package not in _locked_packages()


def test_sqlalchemy_asyncio_extra_is_not_installed() -> None:
    root = _locked_packages()["pebble-backend"]
    extras = {
        dep.get("extra") for dep in root.get("dependencies", []) if dep["name"] == "sqlalchemy"
    }
    assert extras <= {None}


def test_opentelemetry_api_is_only_a_fastapi_requirement() -> None:
    """FastAPI 0.166 requires opentelemetry-api; nothing in Pebble uses or configures it."""
    packages = _locked_packages()
    dependants = sorted(
        name
        for name, package in packages.items()
        for dep in package.get("dependencies", [])
        if dep["name"] == "opentelemetry-api"
    )
    assert dependants == ["fastapi"]
    assert not any("opentelemetry" in name for name in _imported_modules())


# ------------------------------------------------------------------ application code


def _trees() -> Iterator[tuple[Path, ast.Module]]:
    for path in APP_FILES:
        yield path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _docstring_nodes(tree: ast.Module) -> set[int]:
    nodes: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                nodes.add(id(body[0].value))
    return nodes


def _string_constants() -> Iterator[tuple[Path, str]]:
    for path, tree in _trees():
        docstrings = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
            ):
                yield path, node.value


def _imported_modules() -> set[str]:
    modules: set[str] = set()
    for _path, tree in _trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
    return modules


def test_the_application_package_is_scanned() -> None:
    names = {path.relative_to(APP).as_posix() for path in APP_FILES}
    assert {"config.py", "db/engine.py", "db/session.py", "db/identity.py"} <= names


SESSION_STATE_SQL = re.compile(
    # A statement keyword followed by an argument, so bare words such as the "reset" pool
    # event name are not mistaken for SQL.
    r"(^|;)\s*(SET|RESET|DISCARD|LISTEN|UNLISTEN|PREPARE|DEALLOCATE|LOAD)\s+\S"
    r"|pg_(try_)?advisory_lock(_shared)?\s*\("
    # Any set_config whose third argument is not the literal true.
    r"|set_config\((?![^)]*,\s*true\s*\))",
    re.IGNORECASE | re.MULTILINE,
)


def test_no_session_level_state_on_the_pooled_connection() -> None:
    """Transaction pooling: no session SET, RESET, LISTEN or PREPARE, no session-level
    advisory locks and no ``set_config(..., false)`` in application SQL."""
    offending = [
        (path.name, value) for path, value in _string_constants() if SESSION_STATE_SQL.search(value)
    ]
    assert offending == []


def test_identity_is_only_ever_set_transaction_locally() -> None:
    set_config = [value for _path, value in _string_constants() if "set_config" in value]
    assert set_config == ["SELECT pg_catalog.set_config('pebble.user_id', :user_id, true)"]


@pytest.mark.parametrize(
    "forbidden",
    ["MIGRATION_DATABASE_URL", "TEST_OWNER_URL", "pebble_owner", ".env", "env_file="],
)
def test_application_code_never_references_owner_credentials_or_dotenv(forbidden: str) -> None:
    hits = [(path.name, value) for path, value in _string_constants() if forbidden in value]
    assert hits == []


def test_no_async_engine_or_driver() -> None:
    modules = _imported_modules()
    assert "sqlalchemy.ext.asyncio" not in modules
    assert not {"asyncpg", "jwt", "jose", "redis", "psycopg_pool"} & modules


FLOAT_TYPES = {"Float", "REAL", "DOUBLE", "DOUBLE_PRECISION", "FLOAT"}


def test_no_floating_point_column_types_in_the_application() -> None:
    imported = {
        alias.name
        for _path, tree in _trees()
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("sqlalchemy")
        for alias in node.names
    }
    assert not imported & FLOAT_TYPES


def test_verified_identity_is_built_only_from_a_looked_up_session() -> None:
    """Only ``app.auth.sessions`` builds one (from a session row found by token digest)."""
    calls = [
        path.relative_to(APP).as_posix()
        for path, tree in _trees()
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "VerifiedIdentity"
    ]
    assert calls == ["auth/sessions.py"]


@pytest.mark.parametrize(
    "statement",
    [
        "SET search_path = app",
        "  set statement_timeout = 0",
        "RESET ALL",
        "DISCARD ALL",
        "LISTEN pebble",
        "PREPARE q AS SELECT 1",
        "SELECT pg_advisory_lock(1)",
        "SELECT pg_catalog.set_config('pebble.user_id', :u, false)",
        "SELECT pg_catalog.set_config('pebble.user_id', :u, :is_local)",
        "SELECT pg_catalog.set_config('x', 'y', 'false')",
        "SELECT 1; SET search_path = app",
        "SELECT 1\nSET search_path = app",
        "SELECT pg_advisory_lock_shared(1)",
        "SELECT pg_try_advisory_lock_shared(1)",
    ],
)
def test_the_session_state_check_catches_forbidden_statements(statement: str) -> None:
    assert SESSION_STATE_SQL.search(statement)


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT pg_catalog.set_config('pebble.user_id', :user_id, true)",
        "SELECT pg_advisory_xact_lock(1)",
        "SELECT current_user, session_user",
        "UPDATE app.t SET name = :name",
        "reset",  # a SQLAlchemy event name, not SQL
        "connect",
    ],
)
def test_the_session_state_check_allows_transaction_scoped_statements(statement: str) -> None:
    assert not SESSION_STATE_SQL.search(statement)


def test_the_documented_server_command_never_trusts_forwarded_headers() -> None:
    """N6: uvicorn trusts X-Forwarded-For from 127.0.0.1 unless told not to."""
    readme = (BACKEND / "README.md").read_text(encoding="utf-8")
    commands = [line for line in readme.splitlines() if "uvicorn app.main:create_app" in line]
    assert commands
    assert all("--no-proxy-headers" in line for line in commands)
    assert "forwarded_allow_ips" not in " ".join(commands)
