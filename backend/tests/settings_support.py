"""Shared test settings: fixed, test-only authentication keys (never used anywhere else).

The keys are public test fixtures, generated once with ``secrets.token_urlsafe(32)``. They
satisfy the N5 rules (URL-safe base64, 32 bytes, all different). Real keys come only from
the environment (``infra/local/.secrets`` locally).
"""

from __future__ import annotations

from typing import Any, Final

from pydantic import SecretStr

from app.config import Settings

TEST_KEYS: Final[dict[str, str]] = {
    "rate_limit_hmac_key": "Qd3m6-E6bmUUHkOdrEOpO0okgA5KGes5jmWtyCFu0R0",
    "email_token_key": "iVT13k05moY7FwgTK7MYlTSXzmDHtCmf23zZPCdDA-k",
    "csrf_key": "W6pWY_O2O-LpokgYVcOWYJFcAwpL2P5PVi-ko0h7waM",
}
TEST_KEY_ENV: Final[dict[str, str]] = {
    f"PEBBLE_{name.upper()}": value for name, value in TEST_KEYS.items()
}


def make_settings(database_url: str, **overrides: Any) -> Settings:
    """Settings for tests: the given runtime URL, the test keys, no breached-password calls
    and no background worker (tests drive stored requests, dispatch and maintenance
    themselves; only the test environment may disable the worker)."""
    values: dict[str, Any] = {
        "database_url": SecretStr(database_url),
        **{name: SecretStr(value) for name, value in TEST_KEYS.items()},
        "hibp_enabled": False,
        # No background threads unless a test asks for them.
        "environment": "test",
        "auth_worker_enabled": False,
        "maintenance_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)
