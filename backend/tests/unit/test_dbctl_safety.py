"""Safety properties of infra/local/dbctl.py that do not need Docker."""

from __future__ import annotations

import argparse
import importlib.util
import io
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_dbctl() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "pebble_dbctl", REPO_ROOT / "infra" / "local" / "dbctl.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


dbctl = _load_dbctl()


def test_every_compose_call_is_pinned_to_file_directory_and_project() -> None:
    command = dbctl.compose_command("ps")
    assert command[:2] == ["docker", "compose"]
    assert command[command.index("-f") + 1] == str(REPO_ROOT / "compose.yaml")
    assert command[command.index("--project-directory") + 1] == str(REPO_ROOT)
    assert command[command.index("-p") + 1] == "pebble-local"
    assert command[-1] == "ps"


def test_child_environment_drops_compose_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "someone-else")
    monkeypatch.setenv("COMPOSE_FILE", "elsewhere.yaml")
    env = dbctl._child_env()
    assert "COMPOSE_PROJECT_NAME" not in env
    assert "COMPOSE_FILE" not in env


def test_secrets_directory_is_git_ignored() -> None:
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "infra/local/.secrets/" in gitignore
    assert dbctl.SECRETS_DIR == REPO_ROOT / "infra" / "local" / ".secrets"


@pytest.mark.parametrize(("ci", "yes"), [(None, False), (None, True), ("true", False), ("1", True)])
def test_non_interactive_reset_requires_ci_true_and_yes(
    monkeypatch: pytest.MonkeyPatch, ci: str | None, yes: bool
) -> None:
    if ci is None:
        monkeypatch.delenv("CI", raising=False)
    else:
        monkeypatch.setenv("CI", ci)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))  # not a TTY
    with pytest.raises(dbctl.DbctlError, match="destructive"):
        dbctl._confirm_destructive(argparse.Namespace(yes=yes), "db:reset")


def test_ci_reset_with_yes_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI", "true")
    dbctl._confirm_destructive(argparse.Namespace(yes=True), "db:reset")


def test_redaction_removes_registered_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    value = "s3cr3t-value-for-redaction-test-0123456789"
    dbctl._register_secret(value)
    assert value not in dbctl.redact(f"error near {value}!")


@pytest.mark.parametrize(
    ("verifier", "valid"),
    [
        ("SCRAM-SHA-256$4096:c2FsdHNhbHQ=$c3RvcmVka2V5:c2VydmVya2V5", True),
        ("md5abcdef0123456789abcdef0123456789", False),
        ("plain-password", False),
    ],
)
def test_only_scram_verifiers_are_accepted(verifier: str, valid: bool) -> None:
    assert bool(dbctl.SCRAM_VERIFIER.match(verifier)) is valid


# ------------------------------------------------------------------ db:reset (mocked)
#
# Every test below replaces subprocess.run underneath dbctl's own run(), so the real
# command construction, error handling and ordering are exercised, but nothing reaches
# Docker. The fake records every command; assertions are on that record, not only on
# the exception.

_VolumeLabels = tuple[str, str]
_EXPECTED: dict[str, _VolumeLabels] = {"pebble-local_pgdata": ("pebble-local", "pgdata")}


class FakeDocker:
    """In-memory Docker volume inventory that records every command it receives."""

    def __init__(
        self,
        volumes: dict[str, _VolumeLabels],
        *,
        after_down: dict[str, _VolumeLabels] | None = None,
        failing_inspect: frozenset[str] = frozenset(),
        inspect_fails_after_down: bool = False,
    ) -> None:
        self.volumes = dict(volumes)
        self.after_down = after_down
        self.failing_inspect = failing_inspect
        self.inspect_fails_after_down = inspect_fails_after_down
        self.down = False
        self.log: list[str] = []

    def record(self, entry: str) -> None:
        self.log.append(entry)

    def __call__(self, args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        stdout, returncode = b"", 0
        if args[:2] == ["docker", "compose"]:
            assert args[2:8] == [
                "-f",
                str(REPO_ROOT / "compose.yaml"),
                "--project-directory",
                str(REPO_ROOT),
                "-p",
                "pebble-local",
            ]
            entry = "compose " + " ".join(args[8:])
            if args[8:] == ["down"]:
                self.down = True
                if self.after_down is not None:
                    self.volumes = dict(self.after_down)
        elif args[:4] == ["docker", "volume", "ls", "-q"]:
            kind, _, value = args[5].partition("=")
            if kind == "label":
                project = value.removeprefix("com.docker.compose.project=")
                names = [n for n, (p, _) in self.volumes.items() if p == project]
            else:  # name filter: Docker matches substrings
                names = [n for n in self.volumes if value in n]
            entry = f"volume ls {kind}"
            stdout = "\n".join(names).encode()
        elif args[:3] == ["docker", "volume", "inspect"]:
            name = args[-1]
            entry = f"volume inspect {name}"
            fails = name in self.failing_inspect or (self.inspect_fails_after_down and self.down)
            if fails or name not in self.volumes:
                returncode = 1
            else:
                stdout = "|".join(self.volumes[name]).encode()
        elif args[:3] == ["docker", "volume", "rm"]:
            entry = f"volume rm {args[3]}"
            del self.volumes[args[3]]
        else:
            raise AssertionError(f"unexpected command: {args}")
        self.record(entry)
        return subprocess.CompletedProcess(
            args, returncode, stdout, b"" if not returncode else b"x"
        )


def _destructive(log: list[str]) -> list[str]:
    return [e for e in log if e == "compose down" or e.startswith("volume rm")]


def _arm(monkeypatch: pytest.MonkeyPatch, fake: FakeDocker, *, answer: str | BaseException) -> None:
    monkeypatch.setattr(dbctl.subprocess, "run", fake)
    for step in ("ensure_secrets", "check_ports_free", "wait_healthy", "cmd_bootstrap"):
        monkeypatch.setattr(dbctl, step, lambda *_a, _s=step, **_k: fake.record(f"<{_s}>"))
    monkeypatch.setattr(
        dbctl, "cmd_migrate", lambda *_a, **_k: pytest.fail("migrate must not run (--no-migrate)")
    )
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(sys, "stdin", type("Tty", (), {"isatty": staticmethod(lambda: True)})())

    def fake_input(_prompt: str = "") -> str:
        if isinstance(answer, BaseException):
            raise answer
        return answer

    monkeypatch.setattr("builtins.input", fake_input)


def _reset(yes: bool = False) -> None:
    dbctl.cmd_reset(argparse.Namespace(yes=yes, no_migrate=True))


_VALIDATE = ["volume ls label", "volume ls name", "volume inspect pebble-local_pgdata"]


def test_eof_at_the_confirmation_prompt_is_a_clean_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeDocker(_EXPECTED)
    _arm(monkeypatch, fake, answer=EOFError())
    with pytest.raises(dbctl.DbctlError, match="not confirmed"):
        _reset()
    assert fake.log == []
    assert fake.volumes == _EXPECTED


@pytest.mark.parametrize("answer", ["", "pebble", "core-banking-ledger", "PEBBLE-LOCAL", "yes"])
def test_refused_confirmation_issues_no_command_at_all(
    monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    fake = FakeDocker(_EXPECTED)
    _arm(monkeypatch, fake, answer=answer)
    with pytest.raises(dbctl.DbctlError, match="not confirmed"):
        _reset(yes=True)  # --yes without CI=true still needs the typed confirmation
    assert fake.log == []


def test_confirmed_reset_validates_before_and_after_shutdown_then_removes_pgdata_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeDocker(
        {**_EXPECTED, "pebble-local_pgdata_backup": ("", "")}  # unlabelled near-miss name
    )
    _arm(monkeypatch, fake, answer="pebble-local")
    _reset()
    assert fake.log == [
        "<ensure_secrets>",
        *_VALIDATE,
        "compose down",
        *_VALIDATE,
        "volume rm pebble-local_pgdata",
        "<check_ports_free>",
        "<wait_healthy>",
        "<cmd_bootstrap>",
    ]
    assert fake.volumes == {"pebble-local_pgdata_backup": ("", "")}


@pytest.mark.parametrize(
    "inventory",
    [
        # expected volume listed first, then an unexpected one of the same project
        {**_EXPECTED, "pebble-local_extra": ("pebble-local", "extra")},
        # unexpected volume listed first, then the expected one
        {"pebble-local_extra": ("pebble-local", "extra"), **_EXPECTED},
        # the expected name with foreign labels
        {"pebble-local_pgdata": ("someone-else", "pgdata")},
        # the expected name without any Compose labels
        {"pebble-local_pgdata": ("", "")},
    ],
    ids=["expected-then-unexpected", "unexpected-then-expected", "foreign-labels", "unlabelled"],
)
def test_unexpected_volume_is_refused_before_shutdown_and_nothing_is_removed(
    monkeypatch: pytest.MonkeyPatch, inventory: dict[str, _VolumeLabels]
) -> None:
    fake = FakeDocker(inventory)
    _arm(monkeypatch, fake, answer="pebble-local")
    with pytest.raises(dbctl.DbctlError, match="refusing to reset"):
        _reset()
    assert _destructive(fake.log) == []
    assert fake.down is False
    assert fake.volumes == inventory


def test_volume_appearing_during_shutdown_is_refused_before_any_removal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    after = {**_EXPECTED, "pebble-local_extra": ("pebble-local", "extra")}
    fake = FakeDocker(_EXPECTED, after_down=after)
    _arm(monkeypatch, fake, answer="pebble-local")
    with pytest.raises(dbctl.DbctlError, match="refusing to reset"):
        _reset()
    assert _destructive(fake.log) == ["compose down"]
    assert fake.volumes == after
    assert fake.log.index("compose down") < fake.log.index("volume inspect pebble-local_extra")


@pytest.mark.parametrize("after_down", [False, True], ids=["before-shutdown", "after-shutdown"])
def test_failed_inspection_refuses_without_removing_anything(
    monkeypatch: pytest.MonkeyPatch, after_down: bool
) -> None:
    fake = FakeDocker(
        _EXPECTED,
        failing_inspect=frozenset() if after_down else frozenset({"pebble-local_pgdata"}),
        inspect_fails_after_down=after_down,
    )
    _arm(monkeypatch, fake, answer="pebble-local")
    with pytest.raises(dbctl.DbctlError, match="command failed"):
        _reset()
    assert not any(e.startswith("volume rm") for e in fake.log)
    assert fake.down is after_down
    assert fake.volumes == _EXPECTED


def test_reset_with_no_data_volume_removes_nothing_and_continues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeDocker({})
    _arm(monkeypatch, fake, answer="pebble-local")
    _reset()
    assert not any(e.startswith("volume rm") for e in fake.log)
    assert fake.log[-3:] == ["<check_ports_free>", "<wait_healthy>", "<cmd_bootstrap>"]


def test_ci_reset_follows_the_same_validated_order(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeDocker(_EXPECTED)
    _arm(monkeypatch, fake, answer=AssertionError("CI must not prompt"))
    monkeypatch.setenv("CI", "true")
    _reset(yes=True)
    assert _destructive(fake.log) == ["compose down", "volume rm pebble-local_pgdata"]
    assert fake.log.index("volume inspect pebble-local_pgdata") < fake.log.index("compose down")
