"""Startup role guard (§5.1): every failure condition, from controlled catalog facts."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

import pytest

from app.db.role_guard import (
    EXPECTED_ATTRIBUTES,
    EXPECTED_ROLE_SETTINGS,
    RoleFacts,
    RoleGuardError,
    _normalise_duration,
    check_runtime_role,
    evaluate_role_facts,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
SENTINEL = "verifier-or-password-material-never-shown"


def compliant() -> RoleFacts:
    return RoleFacts(
        current_user="pebble_backend",
        session_user="pebble_backend",
        attributes=dict(EXPECTED_ATTRIBUTES),
        role_settings=tuple(sorted(f"{k}={v}" for k, v in EXPECTED_ROLE_SETTINGS.items())),
        effective_settings=dict(EXPECTED_ROLE_SETTINGS),
        memberships=(),
        reachable_roles=(),
        owned_objects=(),
        database_privileges={"connect": True, "create": False, "temporary": False},
        schemas_with_create=(),
        schema_usage={"app": True, "app_auth": True, "pebble_migrations": False},
    )


def with_changes(**changes: Any) -> RoleFacts:
    return dataclasses.replace(compliant(), **changes)


def with_attribute(name: str, value: bool | int) -> RoleFacts:
    attributes = dict(EXPECTED_ATTRIBUTES)
    attributes[name] = value
    return with_changes(attributes=attributes)


def test_the_compliant_runtime_role_passes() -> None:
    assert evaluate_role_facts(compliant()) == []


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        (with_changes(current_user="pebble_owner", session_user="pebble_owner"), "identity:"),
        (with_changes(current_user="pebble_owner"), "identity:"),  # SET ROLE
        (with_changes(session_user="postgres"), "identity:"),
        (with_changes(attributes=None), "no pg_roles row"),
        (with_attribute("rolcanlogin", False), "attribute rolcanlogin"),
        (with_attribute("rolsuper", True), "attribute rolsuper"),
        (with_attribute("rolcreatedb", True), "attribute rolcreatedb"),
        (with_attribute("rolcreaterole", True), "attribute rolcreaterole"),
        (with_attribute("rolinherit", True), "attribute rolinherit"),
        (with_attribute("rolreplication", True), "attribute rolreplication"),
        (with_attribute("rolbypassrls", True), "attribute rolbypassrls"),
        (with_attribute("rolconnlimit", 5), "attribute rolconnlimit"),
        (with_changes(role_settings=()), "role settings"),
        (
            with_changes(effective_settings={**EXPECTED_ROLE_SETTINGS, "statement_timeout": "0"}),
            "effective settings",
        ),
        (
            with_changes(effective_settings={"lock_timeout": "3s"}),
            "effective settings",
        ),
        (with_changes(role_settings=("statement_timeout=0",)), "role settings"),
        (
            with_changes(
                role_settings=(
                    *compliant().role_settings,
                    "search_path=public",
                )
            ),
            "role settings",
        ),
        (with_changes(memberships=("pebble_owner -> pebble_backend",)), "role memberships"),
        (with_changes(memberships=("pebble_backend -> someone",)), "role memberships"),
        (with_changes(reachable_roles=("neon_superuser",)), "transitive role paths"),
        (with_changes(reachable_roles=("pg_read_all_data",)), "transitive role paths"),
        (with_changes(owned_objects=("schema app",)), "ownership must be none"),
        (with_changes(owned_objects=("table app.t",)), "ownership must be none"),
        (
            with_changes(owned_objects=("object in another database (oid 5)",)),
            "ownership must be none",
        ),
        (
            with_changes(
                database_privileges={"connect": False, "create": False, "temporary": False}
            ),
            "CONNECT: missing",
        ),
        (
            with_changes(database_privileges={"connect": True, "create": True, "temporary": False}),
            "CREATE: must not be held",
        ),
        (
            with_changes(database_privileges={"connect": True, "create": False, "temporary": True}),
            "TEMPORARY: must not be held",
        ),
        (with_changes(schemas_with_create=("public",)), "schema privilege CREATE"),
        (with_changes(schemas_with_create=("app",)), "schema privilege CREATE"),
        (
            with_changes(schema_usage={"app": False, "app_auth": True}),
            "USAGE on app: missing",
        ),
        (with_changes(schema_usage={"app": True}), "USAGE on app_auth: missing"),
        (
            with_changes(schema_usage={"app": True, "app_auth": True, "pebble_migrations": True}),
            "USAGE on pebble_migrations: must not be held",
        ),
    ],
)
def test_each_violation_is_reported(facts: RoleFacts, expected: str) -> None:
    failures = evaluate_role_facts(facts)
    assert len(failures) == 1, failures
    assert expected in failures[0]


def test_missing_migration_schema_is_not_a_failure() -> None:
    # A database without pebble_migrations has, trivially, no USAGE on it.
    assert evaluate_role_facts(with_changes(schema_usage={"app": True, "app_auth": True})) == []


def test_the_owner_login_fails_on_identity_ownership_and_privileges() -> None:
    owner = with_changes(
        current_user="pebble_owner",
        session_user="pebble_owner",
        role_settings=(),
        owned_objects=("schema app", "schema app_auth", "schema pebble_migrations"),
        schemas_with_create=("app", "app_auth", "pebble_migrations"),
        schema_usage={"app": True, "app_auth": True, "pebble_migrations": True},
    )
    failures = "\n".join(evaluate_role_facts(owner))
    for expected in ("identity:", "role settings", "ownership", "schema privilege CREATE"):
        assert expected in failures
    assert "USAGE on pebble_migrations" in failures


def test_long_lists_are_truncated() -> None:
    owned = tuple(f"table app.t{i:02d}" for i in range(25))
    (failure,) = evaluate_role_facts(with_changes(owned_objects=owned))
    assert "table app.t09" in failure
    assert "table app.t10" not in failure
    assert "(and 15 more)" in failure


def test_guard_error_lists_every_failure_and_no_secret() -> None:
    error = RoleGuardError(["identity: x", "attribute rolsuper: expected False, found True"])
    assert error.failures == ("identity: x", "attribute rolsuper: expected False, found True")
    assert "refusing to start" in str(error)
    assert SENTINEL not in str(error)


def test_expected_role_settings_match_the_bootstrap_file() -> None:
    bootstrap = (REPO_ROOT / "infra" / "db" / "bootstrap-roles.sql").read_text(encoding="utf-8")
    applied = dict(
        re.findall(r"^ALTER ROLE pebble_backend SET (\w+) = '([^']+)';$", bootstrap, re.MULTILINE)
    )
    assert applied == dict(EXPECTED_ROLE_SETTINGS)


def test_expected_attributes_match_the_bootstrap_file() -> None:
    bootstrap = (REPO_ROOT / "infra" / "db" / "bootstrap-roles.sql").read_text(encoding="utf-8")
    statement = re.search(r"ALTER ROLE pebble_backend\s+WITH ([^;]+);", bootstrap)
    assert statement is not None
    words = statement.group(1).split()
    assert words == [
        "LOGIN",
        "NOSUPERUSER",
        "NOCREATEDB",
        "NOCREATEROLE",
        "NOINHERIT",
        "NOREPLICATION",
        "NOBYPASSRLS",
        "CONNECTION",
        "LIMIT",
        "-1",
    ]
    assert EXPECTED_ATTRIBUTES == {
        "rolcanlogin": True,
        "rolsuper": False,
        "rolcreatedb": False,
        "rolcreaterole": False,
        "rolinherit": False,
        "rolreplication": False,
        "rolbypassrls": False,
        "rolconnlimit": -1,
    }


# ------------------------------------------- one transaction, explicitly rolled back


class FakeConnection:
    def __init__(self, log: list[str], *, fail: bool) -> None:
        self.log = log
        self.fail = fail

    def __enter__(self) -> FakeConnection:
        self.log.append("connect")
        return self

    def __exit__(self, *_: object) -> None:
        self.log.append("close")

    def rollback(self) -> None:
        self.log.append("rollback")


class FakeEngine:
    def __init__(self, *, fail: bool = False) -> None:
        self.log: list[str] = []
        self.fail = fail

    def connect(self) -> FakeConnection:
        return FakeConnection(self.log, fail=self.fail)


def test_guard_rolls_back_its_single_transaction(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.db import role_guard

    engine = FakeEngine()

    def collect(connection: FakeConnection) -> RoleFacts:
        connection.log.append("collect")
        return compliant()

    monkeypatch.setattr(role_guard, "collect_role_facts", collect)
    check_runtime_role(engine)  # type: ignore[arg-type]
    assert engine.log == ["connect", "collect", "rollback", "close"]


def test_guard_rolls_back_when_collection_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.db import role_guard

    engine = FakeEngine()

    def collect(connection: FakeConnection) -> RoleFacts:
        raise RuntimeError("catalog read failed")

    monkeypatch.setattr(role_guard, "collect_role_facts", collect)
    with pytest.raises(RuntimeError, match="catalog read failed"):
        check_runtime_role(engine)  # type: ignore[arg-type]
    assert engine.log == ["connect", "rollback", "close"]


def test_guard_raises_after_rolling_back_on_violations(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.db import role_guard

    engine = FakeEngine()
    monkeypatch.setattr(
        role_guard, "collect_role_facts", lambda _c: with_attribute("rolbypassrls", True)
    )
    with pytest.raises(RoleGuardError, match="rolbypassrls"):
        check_runtime_role(engine)  # type: ignore[arg-type]
    assert engine.log == ["connect", "rollback", "close"]


@pytest.mark.parametrize(
    ("raw", "normalised"),
    [("15000ms", "15s"), ("3000ms", "3s"), ("1500ms", "1500ms"), ("0ms", "0ms"), ("0", "0")],
)
def test_effective_durations_are_normalised_to_the_bootstrap_form(
    raw: str, normalised: str
) -> None:
    assert _normalise_duration(raw) == normalised
