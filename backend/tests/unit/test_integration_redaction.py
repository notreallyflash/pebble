"""The integration suite's hooks keep its database passwords out of pytest's output.

``tests/integration/conftest.py`` redacts what pytest prints about a test: tracebacks (with
arguments and, with ``-l``, local variables), string comparisons and captured output. Here a
small set of tests, most of them failing, runs in a separate pytest process with that conftest
as a plugin and made-up passwords in the two URL settings. No database and no network: the
port number is invalid, so libpq refuses it before connecting.

Covered: the passwords of ``PEBBLE_DATABASE_URL`` and ``PEBBLE_TEST_OWNER_URL``, the only two the
suite holds. Not covered, because the hooks do not promise it: output that does not pass
through a test report (``-s``, errors while collecting, the database suite) and other passwords,
which are recognised only in the forms ``_CREDENTIAL`` lists.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.integration.conftest import APP_URL_ENV, OWNER_URL_ENV, SecretUrl, _redact

BACKEND_DIR = Path(__file__).resolve().parents[2]

# As long as the generated local passwords (43 characters).
RUNTIME_PASSWORD = "RtSentinel-7f3Kq9Zx2Lm8Vb4Nc6Jd1Hg5Ps0Wy_Qa"  # noqa: S105 - made up
OWNER_PASSWORD = "OwSentinel_4Tz8Ue1Rk6Xi3Bo9Fn2Gm7Cv5Dl0-Sj"  # noqa: S105 - made up
RUNTIME_URL = f"postgresql+psycopg://pebble_backend:{RUNTIME_PASSWORD}@127.0.0.1:99999/pebble"
OWNER_URL = f"postgresql+psycopg://pebble_owner:{OWNER_PASSWORD}@127.0.0.1:99999/pebble"

INNER_TESTS = """
import logging

import pytest

from app.db.engine import create_runtime_engine


def test_runtime_connection(app_database_url):
    create_runtime_engine(
        app_database_url, pool_size=1, pool_timeout=1, connect_timeout=1
    ).connect()


def test_owner_connection(owner_engine):
    owner_engine.connect()


def test_comparison(app_database_url):
    assert app_database_url == "postgresql://expected"


def test_captured_output(owner_url):
    print("printed", owner_url.password, "end")
    logging.getLogger("inner").warning("logged %s end", owner_url.password)
    raise RuntimeError("after the output")


def test_passing_output(owner_url):
    print("passing", owner_url.password, "end")


@pytest.fixture
def broken(app_database_url):
    raise RuntimeError(f"cannot use {app_database_url} here")


def test_setup(broken):
    pass


def test_unrelated():
    value = 41
    assert value == 42, "an unrelated detail"
"""

# The conftest's fixtures without its hooks: what pytest prints when nothing redacts it.
FIXTURES_ONLY = """
from tests.integration.conftest import app_database_url, owner_engine, owner_url
"""


@pytest.fixture(autouse=True)
def _made_up_urls(monkeypatch: pytest.MonkeyPatch, _no_pebble_environment: None) -> None:
    monkeypatch.setenv(APP_URL_ENV, RUNTIME_URL)
    monkeypatch.setenv(OWNER_URL_ENV, OWNER_URL)


def _run_inner(folder: Path, *options: str, plugin: str = "tests.integration.conftest") -> str:
    """The complete output of the inner pytest run, which must end as the tests above should."""
    (folder / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (folder / "fixtures_only.py").write_text(FIXTURES_ONLY, encoding="utf-8")
    (folder / "test_inner.py").write_text(INNER_TESTS, encoding="utf-8")
    # pytest prints more on CI and with PYTEST_ADDOPTS: the same output everywhere instead.
    dropped = {"CI", "BUILD_NUMBER", "PYTEST_ADDOPTS"}
    env = {name: value for name, value in os.environ.items() if name.upper() not in dropped}
    env["PYTHONPATH"] = os.pathsep.join([str(BACKEND_DIR), str(folder)])
    result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
        [
            *(sys.executable, "-m", "pytest", "-p", plugin, "-p", "no:cacheprovider"),
            *("--color=no", "-rA", "--tb=long", *options, "test_inner.py"),
        ],
        cwd=folder,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "5 failed, 1 passed" in output and "1 error in" in output, output
    return output


def _fragments(output: str, password: str, length: int = 8) -> set[str]:
    """Every part of the password, ``length`` characters long, that the output contains."""
    parts = {password[i : i + length] for i in range(len(password) - length + 1)}
    return {part for part in parts if part in output}


@pytest.mark.parametrize("options", [(), ("-l",), ("-vv", "-l")], ids=["default", "l", "vv-l"])
def test_no_password_reaches_the_output_and_the_diagnosis_remains(
    tmp_path: Path, options: tuple[str, ...]
) -> None:
    output = _run_inner(tmp_path, *options)

    assert _fragments(output, RUNTIME_PASSWORD) == set()
    assert _fragments(output, OWNER_PASSWORD) == set()

    # Failed connections: which role, which test and which error.
    for role, test in (("pebble_backend", "runtime"), ("pebble_owner", "owner")):
        assert f"user={role} password=***" in output
        assert f"_ test_{test}_connection _" in output
    assert "OperationalError" in output
    assert 'invalid port number: "99999"' in output
    # A comparison with a URL says so without the values.
    assert "comparison with a database URL (values redacted)" in output
    # Captured output of failing and passing tests keeps everything else.
    for line in ("printed *** end", "logged *** end", "passing *** end"):
        assert line in output
    assert "RuntimeError: after the output" in output
    # An error in a fixture.
    assert "ERROR at setup of test_setup" in output
    assert (
        "RuntimeError: cannot use postgresql+psycopg://pebble_backend:***@127.0.0.1:99999/pebble"
        " here" in output
    )
    # A failure without a password is reported exactly as usual, its summary line included.
    assert "AssertionError: an unrelated detail\nE       assert 41 == 42" in output
    assert "FAILED test_inner.py::test_unrelated - AssertionError: an unrelated detail" in output


def test_without_the_hooks_the_same_run_shows_both_passwords(tmp_path: Path) -> None:
    """Negative control: the tests above pass because of the hooks."""
    output = _run_inner(tmp_path, plugin="fixtures_only")
    assert RUNTIME_PASSWORD in output
    assert OWNER_PASSWORD in output
    assert f"printed {OWNER_PASSWORD} end" in output


@pytest.mark.parametrize(
    ("shown", "redacted"),
    [
        (
            "'user=pebble_owner password=ShortenedVal...12 port=1'",
            "'user=pebble_owner password=*** port=1'",
        ),
        (
            "{'user': 'pebble_backend', 'password': 'ShortenedVal...', 'port': 1}",
            "{'user': 'pebble_backend', 'password': '***', 'port': 1}",
        ),
        (
            "postgresql://pebble_backend:ShortenedVal@127.0.0.1/pebble",
            "postgresql://pebble_backend:***@127.0.0.1/pebble",
        ),
    ],
    ids=["conninfo", "arguments", "url"],
)
def test_a_shortened_password_is_recognised_by_its_form(shown: str, redacted: str) -> None:
    """pytest shortens long values, so the whole password may not be there to replace."""
    assert _redact(shown) == redacted


def test_text_without_a_password_is_left_alone() -> None:
    text = "user=pebble_owner host=127.0.0.1 port=56432: password authentication failed"
    assert _redact(text) == text


def test_passwords_are_redacted_when_only_one_url_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(APP_URL_ENV)
    assert _redact(f"a {OWNER_PASSWORD} b") == "a *** b"


def test_a_secret_url_is_the_url_everywhere_but_in_its_repr() -> None:
    url = SecretUrl(RUNTIME_URL)
    assert str(url) == url == RUNTIME_URL
    assert repr(url) == "'<database URL redacted>'"
    assert _fragments(repr({"url": url}), RUNTIME_PASSWORD) == set()
