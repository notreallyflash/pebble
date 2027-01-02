"""The CI workflow keeps its security properties and every T1 and T2 gate."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "ci.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
QUALITY, DATABASE = TEXT.split("\n  database:\n", 1)


def _runs(job: str) -> list[str]:
    return re.findall(r"^\s+run: (.+)$", job, re.MULTILINE)


def test_least_privilege_permissions() -> None:
    assert re.search(r"^permissions:\n  contents: read\n\n", TEXT, re.MULTILINE)
    assert TEXT.count("permissions:") == 1


def test_every_action_is_pinned_to_a_full_commit_sha() -> None:
    uses = re.findall(r"uses: (\S+)", TEXT)
    assert uses
    for action in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", action), action


def test_no_repository_secrets_are_used() -> None:
    assert "secrets." not in TEXT


def test_checkout_never_persists_credentials() -> None:
    assert TEXT.count("persist-credentials: false") == TEXT.count("actions/checkout@")


@pytest.mark.parametrize(
    "command",
    [
        "uv lock --check --project backend",
        "uv sync --locked --project backend",
        "uv run --locked --project backend python infra/local/dbctl.py lint",
        "uv run --locked --directory backend python -m pytest tests/unit",
        "uv run --locked --directory backend python -m app.openapi_export --check",
    ],
)
def test_quality_job_gates(command: str) -> None:
    assert command in _runs(QUALITY)


def test_database_job_runs_every_t1_step_and_both_suites_twice() -> None:
    runs = _runs(DATABASE)
    dbctl = [run.split("dbctl.py ", 1)[1] for run in runs if "dbctl.py" in run]
    assert dbctl == [
        "up",
        "bootstrap",
        "migrate",
        "test",
        "reset --yes --no-migrate",
        "migrate --stepwise",
        "test",
        "logs",
        "ci-down --yes",
    ]
    assert 'CI: "true"' in DATABASE


def test_the_workflow_uses_nothing_that_can_be_billed() -> None:
    """Zero spend: standard hosted runners only, and no cache, artifact, registry or deploy."""
    assert re.findall(r"^\s+runs-on: (.+)$", TEXT, re.MULTILINE) == ["ubuntu-24.04"] * 2
    used = {name for name, _ in re.findall(r"uses: ([\w./-]+)@(\w+)", TEXT)}
    assert used == {"actions/checkout", "astral-sh/setup-uv"}
    # setup-uv caches by default on hosted runners (enable-cache: auto, restore-cache: true,
    # save-cache: auto), so each use switches all three off explicitly.
    for job in (QUALITY, DATABASE):
        (inputs,) = re.findall(r"uses: astral-sh/setup-uv@\w+.*\n\s+with:\n((?:\s{10}.+\n)+)", job)
        settings = dict(re.findall(r"^\s+([\w-]+): (.+)$", inputs, re.MULTILINE))
        cache = {name: value for name, value in settings.items() if "cache" in name}
        assert cache == {"enable-cache": "false", "restore-cache": "false", "save-cache": "false"}
    # Nothing else in the workflow may turn a cache on or use the cache action.
    assert re.findall(r"^\s+[\w-]*cache[\w-]*: (.+)$", TEXT, re.MULTILINE) == ["false"] * 6
    assert "actions/cache" not in TEXT
    for word in ("services:", "container:", "environment:", "docker login", "docker push"):
        assert word not in TEXT, word
