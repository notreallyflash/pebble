"""Pebble local database runner (transition phase T1).

The single cross-platform entry point behind the root ``npm run db:*`` scripts. It runs
under the backend's locked environment::

    uv run --locked --project backend python infra/local/dbctl.py <command>

Design rules (see docs/CONTRIBUTING.md, "Local database"):

* Every Docker Compose call passes ``-f <absolute compose.yaml>``,
  ``--project-directory <repository root>`` and ``-p pebble-local``. Nothing here can
  address another Compose project, container or volume.
* Subprocesses use argument lists with ``shell=False``. No credential is ever placed
  on a command line, in an environment variable of a container, or in output.
  Secrets reach child processes only through stdin or the child's private environment.
* Credentials are generated with :mod:`secrets` into ``infra/local/.secrets/``
  (Git-ignored, permission-restricted), created only when missing and reused across
  restarts and resets. Nothing rotates them automatically.
* Role passwords are set with psql's own ``\\password`` meta-command (libpq computes the
  SCRAM-SHA-256 verifier client-side). The verifier PostgreSQL stores is then copied,
  byte for byte, into PgBouncer's auth file. No SCRAM code is implemented here.
"""

from __future__ import annotations

import argparse
import csv
import errno
import io
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO_ROOT / "compose.yaml"
PROJECT = "pebble-local"
BACKEND_DIR = REPO_ROOT / "backend"
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
BOOTSTRAP_SQL = REPO_ROOT / "infra" / "db" / "bootstrap-roles.sql"

SECRETS_DIR = REPO_ROOT / "infra" / "local" / ".secrets"
ADMIN_PASSWORD_FILE = SECRETS_DIR / "postgres_admin_password"
OWNER_PASSWORD_FILE = SECRETS_DIR / "pebble_owner_password"
BACKEND_PASSWORD_FILE = SECRETS_DIR / "pebble_backend_password"
# T3 (N5): the application's three independent authentication keys, local values only.
# Each file holds secrets.token_urlsafe(32): the URL-safe base64 of 32 random bytes.
APP_KEY_FILES: Mapping[str, Path] = {
    "PEBBLE_RATE_LIMIT_HMAC_KEY": SECRETS_DIR / "rate_limit_hmac_key",
    "PEBBLE_EMAIL_TOKEN_KEY": SECRETS_DIR / "email_token_key",
    "PEBBLE_CSRF_KEY": SECRETS_DIR / "csrf_key",
}
PGBOUNCER_AUTH_DIR = SECRETS_DIR / "pgbouncer"
PGBOUNCER_USERLIST = PGBOUNCER_AUTH_DIR / "userlist.txt"

DATABASE = "pebble"
OWNER_ROLE = "pebble_owner"
RUNTIME_ROLE = "pebble_backend"
HOST = "127.0.0.1"
DIRECT_PORT = 56432
POOLER_PORT = 56433
HOST_PORTS: Mapping[int, str] = {
    DIRECT_PORT: "postgres",
    POOLER_PORT: "pgbouncer",
    56434: "mailpit",
    56435: "mailpit",
}
PGDATA_VOLUME_KEY = "pgdata"
PGDATA_VOLUME_NAME = f"{PROJECT}_{PGDATA_VOLUME_KEY}"

# Environment handed to Alembic and pytest (child process / in-process only).
MIGRATION_URL_ENV = "PEBBLE_MIGRATION_DATABASE_URL"
TEST_OWNER_URL_ENV = "PEBBLE_TEST_OWNER_URL"
TEST_RUNTIME_URL_ENV = "PEBBLE_TEST_RUNTIME_URL"
TEST_POOLER_RESTARTED_ENV = "PEBBLE_TEST_POOLER_RESTARTED_AT"
# The FastAPI application's own runtime setting (backend/app/config.py), used by the
# integration suite. It always carries the PgBouncer URL for pebble_backend.
APP_RUNTIME_URL_ENV = "PEBBLE_DATABASE_URL"
# Suites run by `db:test` / `db:check`, relative to backend/, in this order.
DATABASE_TEST_PATHS = ("tests/database", "tests/integration")

SCRAM_VERIFIER = re.compile(
    r"^SCRAM-SHA-256\$[0-9]+:[A-Za-z0-9+/]+={0,2}\$[A-Za-z0-9+/]+={0,2}:[A-Za-z0-9+/]+={0,2}$"
)
LOCAL_SYSTEM_SID = "S-1-5-18"
_SECRET_VALUES: set[str] = set()


class DbctlError(Exception):
    """A user-facing failure; printed without a traceback."""


# --------------------------------------------------------------------------- output


def info(message: str) -> None:
    print(f"[dbctl] {message}", flush=True)


def redact(text: str) -> str:
    """Remove every known secret value from text before it could be shown."""
    for value in sorted(_SECRET_VALUES, key=len, reverse=True):
        if value:
            text = text.replace(value, "***")
    return text


def _register_secret(value: str) -> None:
    _SECRET_VALUES.add(value)
    # In GitHub Actions, also ask the runner to mask the value in any log line.
    # The workflow command itself is consumed by the runner and never displayed.
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::add-mask::{value}", flush=True)


# ----------------------------------------------------------------------- processes


def _child_env(
    extra: Mapping[str, str] | None = None, *, drop: Iterable[str] = ()
) -> dict[str, str]:
    dropped = set(drop)
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_") and k not in dropped}
    if extra:
        env.update(extra)
    return env


def run(
    args: Sequence[str],
    *,
    stdin: bytes | None = None,
    capture: bool = False,
    check: bool = True,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    drop_env: Iterable[str] = (),
) -> subprocess.CompletedProcess[bytes]:
    """Run an argument-array subprocess (never through a shell)."""
    # Fixed argument arrays with shell=False (S603/S607 are reviewed in pyproject.toml).
    result = subprocess.run(
        list(args),
        input=stdin,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        cwd=cwd,
        env=_child_env(env, drop=drop_env),
        check=False,
        shell=False,
    )
    if check and result.returncode != 0:
        detail = ""
        if capture:
            detail = redact((result.stderr or b"").decode("utf-8", "replace")).strip()
        program = " ".join(args[:2])
        raise DbctlError(
            f"command failed (exit {result.returncode}): {program}"
            + (f"\n{detail}" if detail else "")
        )
    return result


def compose_command(*args: str) -> list[str]:
    """Docker Compose argument list, always pinned to this file and project."""
    return [
        "docker",
        "compose",
        "-f",
        str(COMPOSE_FILE),
        "--project-directory",
        str(REPO_ROOT),
        "-p",
        PROJECT,
        *args,
    ]


def compose(
    *args: str, stdin: bytes | None = None, capture: bool = False, check: bool = True
) -> subprocess.CompletedProcess[bytes]:
    return run(compose_command(*args), stdin=stdin, capture=capture, check=check)


def psql_admin(*psql_args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    """psql as the platform administrator inside the postgres container.

    Socket connection with peer authentication: no password is involved, and the
    command runs only inside this project's own postgres service.
    """
    return compose(
        "exec",
        "-T",
        "-u",
        "postgres",
        "postgres",
        "psql",
        "-X",
        "-q",
        "-v",
        "ON_ERROR_STOP=1",
        "-d",
        DATABASE,
        *psql_args,
        stdin=stdin,
        capture=True,
    )


# ------------------------------------------------------------------------- secrets


def _current_user_sid() -> str:
    out = run(["whoami", "/user", "/fo", "csv", "/nh"], capture=True).stdout
    row = next(csv.reader(io.StringIO(out.decode("utf-8", "replace").strip())))
    sid = row[-1].strip()
    if not sid.startswith("S-1-"):
        raise DbctlError("could not determine the current Windows user SID")
    return sid


def restrict_secrets_dir() -> None:
    """Limit the secrets directory to the current user (inherited by its contents)."""
    if sys.platform == "win32":
        sid = _current_user_sid()
        # Current user and LocalSystem only, as Windows OpenSSH requires for private
        # keys. Inheritance is removed, then any other explicit entry is dropped.
        run(
            [
                "icacls",
                str(SECRETS_DIR),
                "/inheritance:r",
                "/grant:r",
                f"*{sid}:(OI)(CI)F",
                f"*{LOCAL_SYSTEM_SID}:(OI)(CI)F",
            ],
            capture=True,
        )
        for principal in _foreign_acl_sids(sid):
            run(["icacls", str(SECRETS_DIR), "/remove:g", f"*{principal}"], capture=True)
        # Files created earlier get the same inherited ACL (no explicit entries).
        for path in sorted(SECRETS_DIR.rglob("*")):
            run(["icacls", str(path), "/reset"], capture=True)
    else:
        SECRETS_DIR.chmod(0o700)
        for path in (ADMIN_PASSWORD_FILE, OWNER_PASSWORD_FILE, BACKEND_PASSWORD_FILE):
            if path.exists():
                path.chmod(0o600)
        # PgBouncer runs as uid 70 in its container and must read the auth file; the
        # parent directory (0700) still keeps other host users out.
        if PGBOUNCER_AUTH_DIR.exists():
            PGBOUNCER_AUTH_DIR.chmod(0o755)
        if PGBOUNCER_USERLIST.exists():
            PGBOUNCER_USERLIST.chmod(0o644)


def _foreign_acl_sids(user_sid: str) -> list[str]:
    """SIDs other than the user and LocalSystem that hold an entry on the directory."""
    script = (
        "(Get-Acl -LiteralPath $env:PEBBLE_SECRETS_DIR).Access | ForEach-Object { "
        "$_.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value }"
    )
    out = run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture=True,
        env={"PEBBLE_SECRETS_DIR": str(SECRETS_DIR)},
    ).stdout.decode("utf-8", "replace")
    allowed = {user_sid, LOCAL_SYSTEM_SID}
    return sorted({line.strip() for line in out.splitlines() if line.strip()} - allowed)


def describe_secrets_acl() -> list[str]:
    """Principals with access to the secrets directory (names only, for the report)."""
    entries = []
    if sys.platform == "win32":
        out = run(["icacls", str(SECRETS_DIR)], capture=True).stdout.decode("utf-8", "replace")
        for raw in out.splitlines():
            line = raw.replace(str(SECRETS_DIR), "").strip()
            if ":(" in line:
                entries.append(line)
    else:
        entries.append(f"mode {SECRETS_DIR.stat().st_mode & 0o777:o}")
    return entries


def _create_secret_file(path: Path, value: str) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(value.encode("ascii"))


def read_secret(path: Path) -> str:
    try:
        value = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        raise DbctlError(
            f"missing secret {path.relative_to(REPO_ROOT)}; run `npm run db:up` first"
        ) from None
    if len(value) < 32:
        raise DbctlError(f"secret {path.relative_to(REPO_ROOT)} is malformed")
    _register_secret(value)
    return value


def ensure_secrets() -> None:
    """Create any missing credential file; never replace an existing one."""
    SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    restrict_secrets_dir()
    PGBOUNCER_AUTH_DIR.mkdir(exist_ok=True)

    generated = []
    for path in (
        ADMIN_PASSWORD_FILE,
        OWNER_PASSWORD_FILE,
        BACKEND_PASSWORD_FILE,
        *APP_KEY_FILES.values(),
    ):
        if not path.exists():
            # 256 bits from the OS CSPRNG; URL-safe alphabet, no quoting issues.
            _create_secret_file(path, secrets.token_urlsafe(32))
            generated.append(path.name)
    if not PGBOUNCER_USERLIST.exists():
        # Placeholder until bootstrap copies the pebble_backend verifier in.
        _create_secret_file(PGBOUNCER_USERLIST, "")
        generated.append(f"pgbouncer/{PGBOUNCER_USERLIST.name}")
    restrict_secrets_dir()
    if generated:
        info(f"generated local credential files: {', '.join(generated)} (values not shown)")
    for path in (
        ADMIN_PASSWORD_FILE,
        OWNER_PASSWORD_FILE,
        BACKEND_PASSWORD_FILE,
        *APP_KEY_FILES.values(),
    ):
        read_secret(path)


def app_key_env() -> dict[str, str]:
    """The application's authentication keys, for the test process environment only."""
    return {name: read_secret(path) for name, path in APP_KEY_FILES.items()}


def database_url(role: str, password: str, port: int) -> str:
    url = URL.create(
        "postgresql+psycopg",
        username=role,
        password=password,
        host=HOST,
        port=port,
        database=DATABASE,
    )
    return url.render_as_string(hide_password=False)


def owner_url() -> str:
    return database_url(OWNER_ROLE, read_secret(OWNER_PASSWORD_FILE), DIRECT_PORT)


def runtime_url() -> str:
    return database_url(RUNTIME_ROLE, read_secret(BACKEND_PASSWORD_FILE), POOLER_PORT)


# ------------------------------------------------------------------------- docker


def running_services() -> set[str]:
    out = compose("ps", "--status", "running", "--services", capture=True).stdout
    return {line.strip() for line in out.decode().splitlines() if line.strip()}


def require_running(*services: str) -> None:
    missing = set(services) - running_services()
    if missing:
        raise DbctlError(
            f"service(s) not running in {PROJECT}: {', '.join(sorted(missing))}; "
            "run `npm run db:up`"
        )


# Bind errors meaning the port cannot be used now: held by another socket, or not
# permitted (e.g. a Windows excluded port range). Any other error is unexpected.
_PORT_UNAVAILABLE_ERRNOS = frozenset(
    {errno.EADDRINUSE, errno.EACCES, getattr(errno, "WSAEACCES", errno.EACCES)}
)


def port_in_use(port: int) -> bool:
    """True if something listens on 127.0.0.1:port, or the port cannot be bound.

    The bind probe matches how Docker publishes a port. On Linux and macOS it sets
    SO_REUSEADDR, as Docker's (Go) port publisher does, so TIME_WAIT connections left
    on the port by a stopped stack do not count as "in use": they do not stop Docker
    either. A live listener or another bound socket still fails the bind. On Windows
    the probe keeps SO_EXCLUSIVEADDRUSE. SO_REUSEPORT is never used. An unexpected bind
    error raises DbctlError instead of being read as either free or busy.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        if probe.connect_ex((HOST, port)) == 0:
            return True
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if sys.platform == "win32":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((HOST, port))
        except OSError as exc:
            if exc.errno in _PORT_UNAVAILABLE_ERRNOS:
                return True
            raise DbctlError(
                f"cannot check loopback port {port}: {exc}. Nothing was started."
            ) from exc
    return False


def check_ports_free() -> None:
    running = running_services()
    busy = [
        f"{port} ({service})"
        for port, service in HOST_PORTS.items()
        if service not in running and port_in_use(port)
    ]
    if busy:
        raise DbctlError(
            "required loopback port(s) already in use: "
            + ", ".join(busy)
            + ". Nothing was started. Free the port(s); dbctl never picks alternatives "
            "and never stops other projects."
        )


def wait_healthy(*services: str) -> None:
    compose("up", "-d", "--wait", "--wait-timeout", "180", *services)


# ------------------------------------------------------------------------ commands


def cmd_up(_: argparse.Namespace) -> None:
    ensure_secrets()
    check_ports_free()
    wait_healthy()
    compose("ps")
    info("stack is up. First time or after a reset: npm run db:bootstrap, then npm run db:migrate")


def cmd_down(_: argparse.Namespace) -> None:
    # Stops and removes this project's containers and network. Volumes are kept.
    compose("down")
    info(f"stopped {PROJECT}; the data volume {PGDATA_VOLUME_NAME} is preserved")


def cmd_status(_: argparse.Namespace) -> None:
    compose("ps", "--all")


def cmd_logs(args: argparse.Namespace) -> None:
    compose("logs", "--no-color", "--tail", str(args.tail), *args.services)


def _sql_rows(sql: str, **variables: str) -> list[str]:
    """Run one query as the administrator; values are bound as psql variables.

    The SQL is sent on stdin (where psql interpolates :'name' as a safely quoted
    literal), never assembled from values with string formatting.
    """
    options = [arg for name, value in variables.items() for arg in ("-v", f"{name}={value}")]
    out = psql_admin("-At", *options, stdin=sql.encode("utf-8")).stdout.decode("utf-8", "replace")
    return [line for line in out.splitlines() if line]


def _set_password_with_psql(role: str, password: str) -> None:
    """Set a role password with psql's \\password (client-side SCRAM via libpq).

    The plaintext travels only on psql's stdin inside the container (no TTY there, so
    psql reads the prompt answers from stdin). The server receives a pre-computed
    verifier; statement logging is off and error-statement logging is suppressed for
    this session, so neither value can reach the server log.
    """
    script = (
        "SET log_statement = 'none';\n"
        "SET log_min_error_statement = 'panic';\n"
        f"\\password {role}\n{password}\n{password}\n"
    ).encode("ascii")
    psql_admin(stdin=script)


def _stored_verifier(role: str) -> str | None:
    # The "v:" marker keeps a NULL password (empty value) distinguishable from no row.
    rows = _sql_rows(
        "SELECT 'v:' || coalesce(rolpassword, '') FROM pg_catalog.pg_authid"
        " WHERE rolname = :'role';",
        role=role,
    )
    if not rows:
        return None
    verifier = rows[0].strip().removeprefix("v:")
    if not verifier:
        return ""
    _register_secret(verifier)
    if not SCRAM_VERIFIER.match(verifier):
        raise DbctlError(f"{role} has a non-SCRAM password stored; refusing to continue")
    return verifier


def _owner_can_log_in(password: str) -> bool:
    try:
        with psycopg.connect(
            host=HOST,
            port=DIRECT_PORT,
            dbname=DATABASE,
            user=OWNER_ROLE,
            password=password,
            connect_timeout=10,
            prepare_threshold=None,
        ) as conn:
            row = conn.execute("SELECT current_user").fetchone()
            return row is not None and row[0] == OWNER_ROLE
    except psycopg.OperationalError:
        return False


def _runtime_can_log_in_via_pooler(password: str) -> bool:
    try:
        with psycopg.connect(
            host=HOST,
            port=POOLER_PORT,
            dbname=DATABASE,
            user=RUNTIME_ROLE,
            password=password,
            connect_timeout=10,
            prepare_threshold=None,
        ) as conn:
            row = conn.execute("SELECT current_user, session_user").fetchone()
            return row == (RUNTIME_ROLE, RUNTIME_ROLE)
    except psycopg.OperationalError:
        return False


def _write_userlist(verifier: str) -> bool:
    """Write the PgBouncer auth file (pebble_backend only). True if it changed."""
    content = f'"{RUNTIME_ROLE}" "{verifier}"\n'
    try:
        if PGBOUNCER_USERLIST.read_text(encoding="ascii") == content:
            return False
    except FileNotFoundError:
        pass
    fd, tmp_name = tempfile.mkstemp(dir=PGBOUNCER_AUTH_DIR, prefix=".userlist.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content.encode("ascii"))
        os.replace(tmp, PGBOUNCER_USERLIST)
    finally:
        if tmp.exists():
            tmp.unlink()
    restrict_secrets_dir()
    return True


def restart_pooler() -> str:
    """Restart PgBouncer so no pooled server session predates the current role state.

    Returns the database server's clock reading taken just before the restart.
    """
    before = _sql_rows("SELECT pg_catalog.now();")[0]
    compose("restart", "pgbouncer")
    wait_healthy("pgbouncer")
    return before


def provision_credentials() -> None:
    owner_password = read_secret(OWNER_PASSWORD_FILE)
    backend_password = read_secret(BACKEND_PASSWORD_FILE)

    if not _owner_can_log_in(owner_password):
        _set_password_with_psql(OWNER_ROLE, owner_password)
        if not _owner_can_log_in(owner_password):
            raise DbctlError("pebble_owner cannot log in after setting its password")
        info("pebble_owner password set from the local secret file (value not shown)")
    else:
        info("pebble_owner password already matches the local secret file")

    verifier = _stored_verifier(RUNTIME_ROLE)
    if verifier is None:
        raise DbctlError("pebble_backend does not exist; bootstrap SQL did not run")
    if not verifier:
        _set_password_with_psql(RUNTIME_ROLE, backend_password)
        verifier = _stored_verifier(RUNTIME_ROLE)
        info("pebble_backend password set from the local secret file (value not shown)")
    if not verifier:
        raise DbctlError("pebble_backend has no stored verifier")

    changed = _write_userlist(verifier)
    restart_pooler()
    if not _runtime_can_log_in_via_pooler(backend_password):
        # The stored verifier belongs to another password: reset it from the secret file.
        _set_password_with_psql(RUNTIME_ROLE, backend_password)
        verifier = _stored_verifier(RUNTIME_ROLE)
        if not verifier:
            raise DbctlError("pebble_backend has no stored verifier")
        changed = _write_userlist(verifier) or changed
        restart_pooler()
        if not _runtime_can_log_in_via_pooler(backend_password):
            raise DbctlError("pebble_backend cannot log in through PgBouncer")
    if _stored_verifier(RUNTIME_ROLE) != verifier:
        raise DbctlError("PgBouncer auth file and pg_authid verifiers differ")
    info(
        "PgBouncer auth file holds the pebble_backend SCRAM verifier identical to "
        f"pg_authid ({'updated' if changed else 'unchanged'}); pooled login verified"
    )


def cmd_bootstrap(_: argparse.Namespace) -> None:
    ensure_secrets()
    require_running("postgres", "pgbouncer")
    psql_admin("-1", "-f", "-", stdin=BOOTSTRAP_SQL.read_bytes())
    info("bootstrap-roles.sql applied (roles, attributes, memberships, schemas, citext, timeouts)")
    provision_credentials()


def _alembic_config() -> Config:
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def _migration_env() -> None:
    os.environ[MIGRATION_URL_ENV] = owner_url()


def cmd_migrate(args: argparse.Namespace) -> None:
    ensure_secrets()
    require_running("postgres")
    _migration_env()
    config = _alembic_config()
    if args.stepwise:
        script = ScriptDirectory.from_config(config)
        revisions = list(reversed(list(script.walk_revisions("base", "heads"))))
        for revision in revisions:
            info(f"stepwise upgrade to {revision.revision}")
            command.upgrade(config, revision.revision)
    else:
        command.upgrade(config, "heads")
    _assert_at_head(config)


def _assert_at_head(config: Config) -> None:
    heads = set(ScriptDirectory.from_config(config).get_heads())
    engine = create_engine(
        owner_url(), poolclass=NullPool, connect_args={"prepare_threshold": None}
    )
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection, opts={"version_table_schema": "pebble_migrations"}
            )
            current = set(context.get_current_heads())
    finally:
        engine.dispose()
    if current != heads:
        raise DbctlError(
            f"database revision {sorted(current) or ['<none>']} is not head {sorted(heads)}; "
            "run `npm run db:migrate`"
        )
    info(f"database is at head {sorted(heads)}")


def _pytest(paths: Iterable[str], extra_env: Mapping[str, str], pytest_args: Sequence[str]) -> None:
    pytest_args = [arg for arg in pytest_args if arg != "--"]
    result = run(
        [sys.executable, "-m", "pytest", *paths, *pytest_args],
        cwd=BACKEND_DIR,
        env=extra_env,
        # db:check exported the owner URL for Alembic in this process; the test process (and
        # the application under test) must never inherit it.
        drop_env=(MIGRATION_URL_ENV,),
        check=False,
    )
    if result.returncode != 0:
        raise DbctlError(f"pytest failed (exit {result.returncode})")


def cmd_test(args: argparse.Namespace) -> None:
    """Database suite, then the application integration suite, in one pytest run.

    Neither suite resets, migrates or deletes anything. URLs reach pytest only through the
    child process environment; the application reads the runtime URL as its own setting.
    """
    ensure_secrets()
    require_running("postgres", "pgbouncer", "mailpit")  # B3 delivers to Mailpit
    restarted_at = restart_pooler()
    runtime = runtime_url()
    env = {
        TEST_OWNER_URL_ENV: owner_url(),
        TEST_RUNTIME_URL_ENV: runtime,
        TEST_POOLER_RESTARTED_ENV: restarted_at,
        APP_RUNTIME_URL_ENV: runtime,
        **app_key_env(),
    }
    _pytest(list(DATABASE_TEST_PATHS), env, args.pytest_args)


def cmd_check(args: argparse.Namespace) -> None:
    """Non-destructive: health, revision state, then the database and integration suites."""
    ensure_secrets()
    require_running("postgres", "pgbouncer", "mailpit")
    _migration_env()
    _assert_at_head(_alembic_config())
    cmd_test(args)
    info("db:check passed (no data was reset)")


def _confirm_destructive(args: argparse.Namespace, action: str) -> None:
    if os.environ.get("CI") == "true" and args.yes:
        return
    if not sys.stdin.isatty():
        raise DbctlError(
            f"{action} is destructive. Run it in an interactive terminal, or in CI with "
            "CI=true and --yes. Nothing was changed."
        )
    print(
        f"This permanently deletes the local database volume {PGDATA_VOLUME_NAME} "
        f"of Compose project {PROJECT}. No other project is touched. Credentials are kept."
    )
    try:
        answer = input(f"Type {PROJECT} to confirm: ")
    except EOFError:
        # End of input (Ctrl+Z / Ctrl+D or a closed stdin) is a refusal, not an error.
        raise DbctlError("not confirmed (no input); nothing was changed") from None
    if answer.strip() != PROJECT:
        raise DbctlError("not confirmed; nothing was changed")


def _docker_lines(args: Sequence[str]) -> list[str]:
    out = run(args, capture=True).stdout.decode("utf-8", "replace")
    return [line.strip() for line in out.splitlines() if line.strip()]


def _validated_volume_inventory() -> list[str]:
    """This project's volumes, all checked; raises before anything can be removed.

    The inventory is every volume labelled with this Compose project, plus any volume
    whose name is exactly the expected data-volume name (whatever its labels). Every
    entry must carry the project label ``pebble-local``, the Compose volume label
    ``pgdata`` and the name ``pebble-local_pgdata``. Any other volume, an unlabelled
    look-alike or a failed inspection raises ``DbctlError``. The result is therefore
    empty or exactly ``[PGDATA_VOLUME_NAME]``.
    """
    labelled = _docker_lines(
        ["docker", "volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}"]
    )
    # Docker's name filter matches substrings; keep exact matches only.
    named = [
        name
        for name in _docker_lines(
            ["docker", "volume", "ls", "-q", "--filter", f"name={PGDATA_VOLUME_NAME}"]
        )
        if name == PGDATA_VOLUME_NAME
    ]
    inventory = sorted(set(labelled) | set(named))
    for name in inventory:
        result = run(
            [
                "docker",
                "volume",
                "inspect",
                "-f",
                '{{index .Labels "com.docker.compose.project"}}|'
                '{{index .Labels "com.docker.compose.volume"}}',
                name,
            ],
            capture=True,
        )
        labels_raw = result.stdout.decode("utf-8", "replace").strip()
        project_label, _, volume_label = labels_raw.partition("|")
        if (project_label, volume_label, name) != (PROJECT, PGDATA_VOLUME_KEY, PGDATA_VOLUME_NAME):
            raise DbctlError(
                f"refusing to reset: volume {name!r} (labels {labels_raw!r}) is not the "
                f"expected {PGDATA_VOLUME_NAME}. No volume was removed; inspect it by hand."
            )
    return inventory


def _remove_pgdata_volume() -> None:
    """Re-enumerate and revalidate after shutdown, then remove the data volume only."""
    names = _validated_volume_inventory()
    if not names:
        info("no data volume to remove")
        return
    # Validation is complete before the first removal; at most PGDATA_VOLUME_NAME is left.
    for name in names:
        run(["docker", "volume", "rm", name], capture=True)
        info(f"removed volume {name}")


def cmd_reset(args: argparse.Namespace) -> None:
    _confirm_destructive(args, "db:reset")
    ensure_secrets()
    # Refuse before stopping anything if the inventory is already unexpected.
    _validated_volume_inventory()
    compose("down")
    # Ports are checked after shutdown (this stack's own listeners are gone) and before
    # any data is removed: a port that is still taken leaves the volume untouched.
    try:
        check_ports_free()
    except DbctlError as exc:
        raise DbctlError(
            f"{exc} The stack is stopped and the data volume {PGDATA_VOLUME_NAME} was "
            "NOT removed. Free the port(s), then run db:reset again, or db:up to keep "
            "the existing data."
        ) from None
    _remove_pgdata_volume()
    wait_healthy()
    cmd_bootstrap(args)
    if not args.no_migrate:
        cmd_migrate(argparse.Namespace(stepwise=False))
    info("reset complete; credentials were reused, not regenerated")


def cmd_ci_down(args: argparse.Namespace) -> None:
    """CI teardown: this project's containers, network and volume only."""
    if not (os.environ.get("CI") == "true" and args.yes):
        raise DbctlError("ci-down runs only in CI (CI=true) with --yes")
    compose("down", "--volumes", "--remove-orphans")


def cmd_secrets(_: argparse.Namespace) -> None:
    ensure_secrets()
    names = sorted(
        p.relative_to(SECRETS_DIR).as_posix() for p in SECRETS_DIR.rglob("*") if p.is_file()
    )
    info(f"secret files present: {', '.join(names)} (values never shown)")
    for entry in describe_secrets_acl():
        info(f"access: {entry}")


def cmd_lint(_: argparse.Namespace) -> None:
    python = sys.executable
    steps = [
        [python, "-m", "ruff", "format", "--check", ".", "../infra/local"],
        [python, "-m", "ruff", "check", ".", "../infra/local"],
        [python, "-m", "mypy"],
    ]
    for step in steps:
        info(" ".join(step[1:]))
        if run(step, cwd=BACKEND_DIR, check=False).returncode != 0:
            raise DbctlError(f"{step[2]} failed")


# ---------------------------------------------------------------------------- main


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dbctl", description=__doc__.splitlines()[0] if __doc__ else None
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "up", help="generate missing secrets, check ports, start the stack"
    ).set_defaults(func=cmd_up)
    sub.add_parser("down", help="stop the stack; keep the data volume").set_defaults(func=cmd_down)
    sub.add_parser("status", help="show this project's containers").set_defaults(func=cmd_status)
    logs = sub.add_parser("logs", help="recent logs")
    logs.add_argument("--tail", type=int, default=200)
    logs.add_argument("services", nargs="*")
    logs.set_defaults(func=cmd_logs)
    sub.add_parser("bootstrap", help="roles, schemas, citext, timeouts, passwords").set_defaults(
        func=cmd_bootstrap
    )
    migrate = sub.add_parser("migrate", help="Alembic upgrade to head as pebble_owner (direct)")
    migrate.add_argument("--stepwise", action="store_true", help="upgrade one revision at a time")
    migrate.set_defaults(func=cmd_migrate)
    for name, func, text in (
        ("test", cmd_test, "database and integration suites (runtime role through PgBouncer)"),
        ("check", cmd_check, "non-destructive: revision state + database and integration"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("pytest_args", nargs=argparse.REMAINDER)
        p.set_defaults(func=func)
    reset = sub.add_parser("reset", help="DESTRUCTIVE: recreate the pebble-local data volume")
    reset.add_argument("--yes", action="store_true", help="only honoured when CI=true")
    reset.add_argument("--no-migrate", action="store_true")
    reset.set_defaults(func=cmd_reset)
    ci_down = sub.add_parser("ci-down", help="CI only: remove this project's containers and volume")
    ci_down.add_argument("--yes", action="store_true")
    ci_down.set_defaults(func=cmd_ci_down)
    sub.add_parser(
        "secrets", help="ensure secret files exist; show names and access only"
    ).set_defaults(func=cmd_secrets)
    sub.add_parser("lint", help="ruff format --check, ruff check, mypy --strict").set_defaults(
        func=cmd_lint
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except DbctlError as exc:
        print(f"[dbctl] ERROR: {redact(str(exc))}", file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        print("[dbctl] interrupted", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
