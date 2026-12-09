"""Unit tests run without any database and without the developer's PEBBLE_* environment."""

from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _no_pebble_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.upper().startswith("PEBBLE_"):
            monkeypatch.delenv(name)
