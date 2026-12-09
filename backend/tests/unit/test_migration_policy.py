"""Forward-only migration policy (O14), checked statically on every revision file."""

from __future__ import annotations

import ast
import configparser
import inspect
import re
from pathlib import Path
from types import ModuleType

import pytest
from alembic.config import Config
from alembic.script import Script, ScriptDirectory

BACKEND_DIR = Path(__file__).resolve().parents[2]
LOCK_TIMEOUT_SQL = re.compile(r"^SET LOCAL lock_timeout = '\d+(ms|s)'$")


def _scripts() -> list[Script]:
    directory = ScriptDirectory.from_config(Config(str(BACKEND_DIR / "alembic.ini")))
    return list(directory.walk_revisions("base", "heads"))


SCRIPTS = _scripts()


def _module(script: Script) -> ModuleType:
    module = script.module
    assert isinstance(module, ModuleType)
    return module


def test_there_is_exactly_one_head_and_one_root() -> None:
    directory = ScriptDirectory.from_config(Config(str(BACKEND_DIR / "alembic.ini")))
    assert len(directory.get_heads()) == 1
    assert len(directory.get_bases()) == 1


def test_alembic_ini_holds_no_database_url() -> None:
    parser = configparser.ConfigParser()
    parser.read(BACKEND_DIR / "alembic.ini", encoding="utf-8")
    assert not parser.has_option("alembic", "sqlalchemy.url")


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda s: s.revision)
def test_downgrade_raises_not_implemented(script: Script) -> None:
    with pytest.raises(NotImplementedError):
        _module(script).downgrade()


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda s: s.revision)
def test_upgrade_first_sets_a_local_lock_timeout(script: Script) -> None:
    source = inspect.getsource(_module(script).upgrade)
    function = ast.parse(source).body[0]
    assert isinstance(function, ast.FunctionDef)
    body = function.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]  # skip a docstring
    first = body[0]
    assert isinstance(first, ast.Expr)
    call = first.value
    assert isinstance(call, ast.Call)
    assert ast.unparse(call.func) == "op.execute"
    argument = call.args[0]
    assert isinstance(argument, ast.Constant)
    assert isinstance(argument.value, str)
    assert LOCK_TIMEOUT_SQL.match(argument.value)


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda s: s.revision)
def test_revision_never_uses_session_state_resets_or_concurrent_index_unjustified(
    script: Script,
) -> None:
    source = Path(script.path).read_text(encoding="utf-8").upper()
    assert "DISCARD ALL" not in source
    if "CONCURRENTLY" in source:
        pytest.fail(
            "CREATE INDEX CONCURRENTLY needs its own non-transactional revision and an"
            " explicit justification; update this test when the first one is approved."
        )


def test_new_revision_template_enforces_the_policy() -> None:
    template = (BACKEND_DIR / "migrations" / "script.py.mako").read_text(encoding="utf-8")
    assert "op.execute(\"SET LOCAL lock_timeout = '5s'\")" in template
    assert "raise NotImplementedError" in template
