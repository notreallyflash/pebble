"""Safety properties of infra/local/dbctl.py that do not need Docker."""

from __future__ import annotations

import argparse
import ast
import errno
import importlib.util
import io
import socket
import subprocess
import sys
import time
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


def _arm(
    monkeypatch: pytest.MonkeyPatch,
    fake: FakeDocker,
    *,
    answer: str | BaseException,
    port_state: dict[int, bool | BaseException] | None = None,
) -> None:
    """Fake Docker underneath run(); the real check_ports_free() runs on a faked probe.

    ``port_state`` maps a port to True (taken) or an exception the probe raises; every
    other port is free. Each probe is recorded, so its position in the log is checked.
    """
    monkeypatch.setattr(dbctl.subprocess, "run", fake)
    for step in ("ensure_secrets", "wait_healthy", "cmd_bootstrap"):
        monkeypatch.setattr(dbctl, step, lambda *_a, _s=step, **_k: fake.record(f"<{_s}>"))
    states = port_state or {}

    def fake_probe(port: int) -> bool:
        fake.record(f"<probe {port}>")
        state = states.get(port, False)
        if isinstance(state, BaseException):
            raise state
        return state

    monkeypatch.setattr(dbctl, "port_in_use", fake_probe)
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
# check_ports_free(): which services run (none, after shutdown), then every host port.
_PORT_CHECK = [
    "compose ps --status running --services",
    "<probe 56432>",
    "<probe 56433>",
    "<probe 56434>",
    "<probe 56435>",
]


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


def test_confirmed_reset_order_is_validate_stop_ports_revalidate_remove_recreate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeDocker(
        {**_EXPECTED, "pebble-local_pgdata_backup": ("", "")}  # unlabelled near-miss name
    )
    _arm(monkeypatch, fake, answer="pebble-local")
    _reset()
    assert fake.log == [
        "<ensure_secrets>",
        *_VALIDATE,  # inventory checked before shutdown
        "compose down",
        *_PORT_CHECK,  # ports checked after shutdown, before anything is removed
        *_VALIDATE,  # inventory revalidated after the port check
        "volume rm pebble-local_pgdata",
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
    assert fake.log[-(len(_PORT_CHECK) + 4) :] == [
        *_PORT_CHECK,
        "volume ls label",
        "volume ls name",
        "<wait_healthy>",
        "<cmd_bootstrap>",
    ]


def test_ci_reset_follows_the_same_validated_order(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeDocker(_EXPECTED)
    _arm(monkeypatch, fake, answer=AssertionError("CI must not prompt"))
    monkeypatch.setenv("CI", "true")
    _reset(yes=True)
    assert _destructive(fake.log) == ["compose down", "volume rm pebble-local_pgdata"]
    assert fake.log.index("volume inspect pebble-local_pgdata") < fake.log.index("compose down")


@pytest.mark.parametrize(
    "port_state",
    [
        {56433: True},  # the failure CI reported for pgbouncer
        {56432: True, 56435: True},
        {56434: dbctl.DbctlError("cannot check loopback port 56434: unexpected")},
    ],
    ids=["pgbouncer-taken", "two-taken", "probe-error"],
)
def test_taken_port_after_shutdown_refuses_before_any_volume_removal(
    monkeypatch: pytest.MonkeyPatch, port_state: dict[int, bool | BaseException]
) -> None:
    fake = FakeDocker(_EXPECTED)
    _arm(monkeypatch, fake, answer="pebble-local", port_state=port_state)
    with pytest.raises(dbctl.DbctlError, match="was NOT removed"):
        _reset()
    # Shutdown happened, the port check ran after it, and nothing followed the check.
    assert _destructive(fake.log) == ["compose down"]
    assert fake.log[: 1 + len(_VALIDATE) + 1] == ["<ensure_secrets>", *_VALIDATE, "compose down"]
    after_down = fake.log[1 + len(_VALIDATE) + 1 :]
    assert after_down[0] == "compose ps --status running --services"
    assert all(e.startswith("<probe ") or e.startswith("compose ps") for e in after_down)
    assert not any(e.startswith("volume") for e in after_down)
    assert "<wait_healthy>" not in fake.log
    assert fake.volumes == _EXPECTED


def test_failed_inspection_after_the_port_check_still_removes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeDocker(_EXPECTED, inspect_fails_after_down=True)
    _arm(monkeypatch, fake, answer="pebble-local")
    with pytest.raises(dbctl.DbctlError, match="command failed"):
        _reset()
    # Ports were checked, then the revalidation failed: it is the last thing that ran.
    assert fake.log[-(len(_PORT_CHECK) + len(_VALIDATE)) :] == [*_PORT_CHECK, *_VALIDATE]
    assert not any(e.startswith("volume rm") for e in fake.log)
    assert fake.volumes == _EXPECTED


# -------------------------------------------------------------- port_in_use (sockets)
#
# Real loopback sockets on whatever OS runs the suite, plus a recording fake socket for
# the platform-specific options and error mapping.


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_active_listener_is_reported_as_taken() -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        assert dbctl.port_in_use(listener.getsockname()[1]) is True


def test_bound_socket_without_listener_is_reported_as_taken() -> None:
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        assert dbctl.port_in_use(holder.getsockname()[1]) is True


def test_unused_port_is_reported_as_free() -> None:
    assert dbctl.port_in_use(_free_port()) is False


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux TIME_WAIT semantics")
def test_time_wait_left_by_a_stopped_server_is_not_reported_as_taken() -> None:
    """The CI failure: the server side closed first, the listener is gone, only TIME_WAIT
    sockets owning the port remain. A plain bind() fails; Docker (SO_REUSEADDR) can bind."""
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = int(server.getsockname()[1])
        for _ in range(5):
            client = socket.create_connection(("127.0.0.1", port))
            accepted, _ = server.accept()
            accepted.close()  # server side closes first -> TIME_WAIT on `port`
            time.sleep(0.005)
            client.close()
    time.sleep(0.05)
    # Precondition: the TIME_WAIT state really exists (a plain bind is refused).
    with socket.socket() as plain, pytest.raises(OSError) as refused:
        plain.bind(("127.0.0.1", port))
    assert refused.value.errno == errno.EADDRINUSE
    assert dbctl.port_in_use(port) is False


class _FakeSocket:
    """Records socket options and bind; connect is refused, bind raises ``bind_error``."""

    def __init__(self, log: list[object], bind_error: OSError | None) -> None:
        self.log = log
        self.bind_error = bind_error

    def __enter__(self) -> _FakeSocket:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def settimeout(self, _value: float) -> None:
        return None

    def connect_ex(self, _address: tuple[str, int]) -> int:
        self.log.append("connect")
        return errno.ECONNREFUSED

    def setsockopt(self, level: int, option: int, value: int) -> None:
        self.log.append(("setsockopt", level, option, value))

    def bind(self, _address: tuple[str, int]) -> None:
        self.log.append("bind")
        if self.bind_error is not None:
            raise self.bind_error


def _fake_sockets(
    monkeypatch: pytest.MonkeyPatch, platform: str, bind_error: OSError | None = None
) -> list[object]:
    log: list[object] = []
    monkeypatch.setattr(dbctl.sys, "platform", platform)
    monkeypatch.setattr(socket, "SO_EXCLUSIVEADDRUSE", -4, raising=False)  # absent on POSIX
    monkeypatch.setattr(dbctl.socket, "socket", lambda *_a: _FakeSocket(log, bind_error))
    return log


@pytest.mark.parametrize(
    ("platform", "option"),
    [
        ("linux", "SO_REUSEADDR"),
        ("darwin", "SO_REUSEADDR"),
        ("win32", "SO_EXCLUSIVEADDRUSE"),
    ],
)
def test_probe_sets_exactly_one_platform_option_before_bind(
    monkeypatch: pytest.MonkeyPatch, platform: str, option: str
) -> None:
    log = _fake_sockets(monkeypatch, platform)
    assert dbctl.port_in_use(56433) is False
    expected = ("setsockopt", socket.SOL_SOCKET, getattr(socket, option), 1)
    assert log == ["connect", expected, "bind"]  # nothing else, so never SO_REUSEPORT


def test_dbctl_code_never_references_so_reuseport() -> None:
    # SO_REUSEPORT would let a second listener share a live port. Only names in code
    # count: the docstring stating that it is never used is not code.
    tree = ast.parse((REPO_ROOT / "infra" / "local" / "dbctl.py").read_text(encoding="utf-8"))
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert "SO_REUSEADDR" in names
    assert "SO_REUSEPORT" not in names


@pytest.mark.parametrize("platform", ["linux", "win32"])
@pytest.mark.parametrize(
    "code",
    [
        pytest.param(errno.EADDRINUSE, id="in-use"),
        pytest.param(errno.EACCES, id="permission-denied"),
        # Excluded port ranges on Windows; this errno exists only there.
        pytest.param(
            getattr(errno, "WSAEACCES", -1),
            id="windows-access-denied",
            marks=pytest.mark.skipif(not hasattr(errno, "WSAEACCES"), reason="Windows-only errno"),
        ),
    ],
)
def test_unavailable_port_errors_are_reported_as_taken(
    monkeypatch: pytest.MonkeyPatch, platform: str, code: int
) -> None:
    _fake_sockets(monkeypatch, platform, OSError(code, "unavailable"))
    assert dbctl.port_in_use(56433) is True


@pytest.mark.parametrize("platform", ["linux", "win32"])
@pytest.mark.parametrize(
    "code",
    [errno.EADDRNOTAVAIL, errno.EINVAL, errno.ENOBUFS],
    ids=["address-not-available", "invalid", "no-buffers"],
)
def test_unexpected_bind_errors_raise_instead_of_reporting_free(
    monkeypatch: pytest.MonkeyPatch, platform: str, code: int
) -> None:
    _fake_sockets(monkeypatch, platform, OSError(code, "unexpected"))
    with pytest.raises(dbctl.DbctlError, match="cannot check loopback port 56433"):
        dbctl.port_in_use(56433)


# ------------------------------------------- db:test and db:check (T2 integration suite)


_FAKE_APP_KEYS = {
    "PEBBLE_RATE_LIMIT_HMAC_KEY": "RL-KEY",
    "PEBBLE_EMAIL_TOKEN_KEY": "EMAIL-KEY",
    "PEBBLE_CSRF_KEY": "CSRF-KEY",
}


def _capture_test_run(monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], dict[str, object]]:
    log: list[str] = []
    captured: dict[str, object] = {}
    monkeypatch.setattr(dbctl, "ensure_secrets", lambda: log.append("secrets"))
    monkeypatch.setattr(dbctl, "require_running", lambda *s: log.append(f"running:{','.join(s)}"))

    def restart_pooler() -> str:
        log.append("restart")
        return "T0"

    monkeypatch.setattr(dbctl, "restart_pooler", restart_pooler)
    monkeypatch.setattr(dbctl, "owner_url", lambda: "OWNER-URL")
    monkeypatch.setattr(dbctl, "runtime_url", lambda: "RUNTIME-URL")
    monkeypatch.setattr(dbctl, "app_key_env", lambda: dict(_FAKE_APP_KEYS))

    calls: list[tuple[list[str], dict[str, str]]] = []

    def fake_pytest(paths: list[str], env: dict[str, str], args: list[str]) -> None:
        log.append("pytest")
        calls.append((list(paths), dict(env)))
        captured.update(paths=list(paths), env=dict(env), args=list(args), calls=calls)

    monkeypatch.setattr(dbctl, "_pytest", fake_pytest)
    for name in ("compose", "_remove_pgdata_volume", "cmd_migrate", "cmd_bootstrap", "cmd_reset"):
        monkeypatch.setattr(dbctl, name, _forbidden(name))
    return log, captured


def _forbidden(name: str) -> object:
    def call(*_args: object, **_kwargs: object) -> None:
        raise AssertionError(f"db:test must never call {name}")

    return call


def test_db_test_runs_the_database_then_the_integration_suite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log, captured = _capture_test_run(monkeypatch)
    dbctl.cmd_test(argparse.Namespace(pytest_args=["-k", "guard"]))
    assert log == ["secrets", "running:postgres,pgbouncer,mailpit", "restart", "pytest"]
    # Exactly one pytest run, containing each suite exactly once.
    assert len(captured["calls"]) == 1  # type: ignore[arg-type]
    assert captured["paths"] == ["tests/database", "tests/integration"]
    assert captured["args"] == ["-k", "guard"]


def test_db_test_gives_the_application_only_the_pooled_runtime_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _log, captured = _capture_test_run(monkeypatch)
    dbctl.cmd_test(argparse.Namespace(pytest_args=[]))
    assert captured["env"] == {
        "PEBBLE_TEST_OWNER_URL": "OWNER-URL",
        "PEBBLE_TEST_RUNTIME_URL": "RUNTIME-URL",
        "PEBBLE_TEST_POOLER_RESTARTED_AT": "T0",
        "PEBBLE_DATABASE_URL": "RUNTIME-URL",
        **_FAKE_APP_KEYS,
    }
    assert "PEBBLE_MIGRATION_DATABASE_URL" not in str(captured["env"])


def test_runtime_url_targets_the_pooler_as_pebble_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dbctl, "read_secret", lambda _path: "pw")
    from sqlalchemy import make_url

    url = make_url(dbctl.runtime_url())
    assert (url.drivername, url.username, url.port) == (
        "postgresql+psycopg",
        "pebble_backend",
        56433,
    )
    assert dbctl.APP_RUNTIME_URL_ENV == "PEBBLE_DATABASE_URL"


def test_db_check_is_non_destructive_and_runs_both_suites(monkeypatch: pytest.MonkeyPatch) -> None:
    log, captured = _capture_test_run(monkeypatch)
    monkeypatch.setattr(dbctl, "_assert_at_head", lambda _config: log.append("at-head"))
    monkeypatch.setattr(dbctl, "_alembic_config", lambda: None)
    dbctl.cmd_check(argparse.Namespace(pytest_args=[]))
    assert log.index("at-head") < log.index("pytest")
    assert log.count("pytest") == 1
    assert log.count("restart") == 1
    assert len(captured["calls"]) == 1  # type: ignore[arg-type]
    assert captured["paths"] == ["tests/database", "tests/integration"]
    assert captured["env"] == {
        "PEBBLE_TEST_OWNER_URL": "OWNER-URL",
        "PEBBLE_TEST_RUNTIME_URL": "RUNTIME-URL",
        "PEBBLE_TEST_POOLER_RESTARTED_AT": "T0",
        "PEBBLE_DATABASE_URL": "RUNTIME-URL",
        **_FAKE_APP_KEYS,
    }


def test_unit_suite_script_never_runs_database_or_integration_tests() -> None:
    import json

    scripts = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8"))["scripts"]
    assert scripts["test:unit"].endswith("pytest tests/unit")


def test_pytest_child_never_inherits_the_migration_owner_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """db:check exports PEBBLE_MIGRATION_DATABASE_URL for Alembic in the runner process."""
    monkeypatch.setenv("PEBBLE_MIGRATION_DATABASE_URL", "OWNER-MIGRATION-URL")
    seen: dict[str, object] = {}

    def fake_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        seen.update(args=args, **kwargs)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(dbctl.subprocess, "run", fake_run)
    dbctl._pytest(["tests/database", "tests/integration"], {"PEBBLE_DATABASE_URL": "RT"}, ["--"])
    env = seen["env"]
    assert isinstance(env, dict)
    assert "PEBBLE_MIGRATION_DATABASE_URL" not in env
    assert env["PEBBLE_DATABASE_URL"] == "RT"
    assert seen["args"][-2:] == ["tests/database", "tests/integration"]  # type: ignore[index]
    assert seen["shell"] is False


def test_other_commands_still_inherit_the_full_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PEBBLE_MIGRATION_DATABASE_URL", "OWNER-MIGRATION-URL")
    assert dbctl._child_env()["PEBBLE_MIGRATION_DATABASE_URL"] == "OWNER-MIGRATION-URL"


def test_application_keys_are_three_separate_git_ignored_secret_files() -> None:
    # T3 (N5): generated like the passwords (secrets.token_urlsafe(32), never replaced) and
    # handed to the test process only through its environment.
    assert dict(dbctl.APP_KEY_FILES) == {
        "PEBBLE_RATE_LIMIT_HMAC_KEY": dbctl.SECRETS_DIR / "rate_limit_hmac_key",
        "PEBBLE_EMAIL_TOKEN_KEY": dbctl.SECRETS_DIR / "email_token_key",
        "PEBBLE_CSRF_KEY": dbctl.SECRETS_DIR / "csrf_key",
    }
    assert len(set(dbctl.APP_KEY_FILES.values())) == 3


def test_ensure_secrets_creates_missing_application_keys_without_replacing_any(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    secrets_dir = tmp_path / ".secrets"
    monkeypatch.setattr(dbctl, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(dbctl, "SECRETS_DIR", secrets_dir)
    monkeypatch.setattr(dbctl, "PGBOUNCER_AUTH_DIR", secrets_dir / "pgbouncer")
    monkeypatch.setattr(dbctl, "PGBOUNCER_USERLIST", secrets_dir / "pgbouncer" / "userlist.txt")
    for name in ("ADMIN_PASSWORD_FILE", "OWNER_PASSWORD_FILE", "BACKEND_PASSWORD_FILE"):
        monkeypatch.setattr(dbctl, name, secrets_dir / name.lower())
    keys = {env: secrets_dir / path.name for env, path in dbctl.APP_KEY_FILES.items()}
    monkeypatch.setattr(dbctl, "APP_KEY_FILES", keys)
    monkeypatch.setattr(dbctl, "restrict_secrets_dir", lambda: None)

    secrets_dir.mkdir()
    existing = "kept-existing-key-value-0123456789-abcdefghijkl"
    keys["PEBBLE_CSRF_KEY"].write_text(existing, encoding="ascii")
    dbctl.ensure_secrets()

    values = {env: path.read_text(encoding="ascii") for env, path in keys.items()}
    assert values["PEBBLE_CSRF_KEY"] == existing
    for env in ("PEBBLE_RATE_LIMIT_HMAC_KEY", "PEBBLE_EMAIL_TOKEN_KEY"):
        assert len(values[env]) == 43
    assert len(set(values.values())) == 3
    assert dbctl.app_key_env() == values
