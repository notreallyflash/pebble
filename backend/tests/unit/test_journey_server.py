"""infra/local/journey_server.py adds an account with a known password for the Android
journey job. These are the conditions under which it may start at all."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

LOCAL = Path(__file__).resolve().parents[3] / "infra" / "local"
ACTIONS = {"CI": "true", "GITHUB_ACTIONS": "true"}


def _load() -> ModuleType:
    sys.path.insert(0, str(LOCAL))  # the script imports its neighbour, dbctl
    try:
        spec = importlib.util.spec_from_file_location(
            "pebble_journey_server", LOCAL / "journey_server.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(LOCAL))


server = _load()


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {"CI": "true"},  # many tools set this on a developer's machine
        {"GITHUB_ACTIONS": "true"},
        {"CI": "1", "GITHUB_ACTIONS": "true"},
        {"CI": "true", "GITHUB_ACTIONS": "false"},
    ],
)
def test_it_starts_nowhere_but_in_github_actions(environment: dict[str, str]) -> None:
    refused = server.refusal(environment, [server.FLAG])
    assert refused is not None and "GitHub Actions only" in refused


@pytest.mark.parametrize("arguments", [[], ["--yes"], [server.FLAG, "extra"]])
def test_it_needs_to_be_told_the_database_is_disposable(arguments: list[str]) -> None:
    refused = server.refusal(ACTIONS, arguments)
    assert refused is not None and server.FLAG in refused
    assert server.refusal(ACTIONS, [server.FLAG]) is None


def test_main_refuses_before_it_touches_anything(monkeypatch: pytest.MonkeyPatch) -> None:
    def touched() -> None:
        raise AssertionError("the database was reached")

    monkeypatch.setattr(server, "create_account", touched)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("CI", "true")
    monkeypatch.setattr(sys, "argv", ["journey_server.py", server.FLAG])
    with pytest.raises(SystemExit) as stopped:
        server.main()
    assert "GitHub Actions only" in str(stopped.value)


def test_it_serves_the_ordinary_application_on_the_loopback_address_only() -> None:
    source = (LOCAL / "journey_server.py").read_text(encoding="utf-8")
    assert server.HOST == "127.0.0.1"
    assert '"app.main:create_app"' in source  # no route and no setting of its own
    assert "0.0.0.0" not in source  # noqa: S104 - asserting its absence
    assert server.EMAIL.endswith("@example.com")  # a reserved domain: no one's mailbox


def test_the_application_does_not_know_the_script() -> None:
    backend = LOCAL.parents[1] / "backend" / "app"
    for path in backend.rglob("*.py"):
        assert "journey" not in path.read_text(encoding="utf-8"), path
