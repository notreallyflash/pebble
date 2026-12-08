"""Static consistency of the local stack's authentication rules (no Docker needed).

infra/db/pg_hba.conf admits pebble_backend only from PgBouncer's pinned address in
compose.yaml. These tests fail if the two files drift apart or the rules are weakened.
"""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
COMPOSE = (REPO_ROOT / "compose.yaml").read_text(encoding="utf-8")
HBA_FILE = REPO_ROOT / "infra" / "db" / "pg_hba.conf"


def _hba_rules() -> list[list[str]]:
    rules = []
    for raw in HBA_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            rules.append(line.split())
    return rules


def _compose_value(key: str) -> str:
    matches = re.findall(rf"^\s+(?:- )?{re.escape(key)}:\s*(\S+)\s*$", COMPOSE, flags=re.MULTILINE)
    assert len(matches) == 1, f"expected exactly one {key} in compose.yaml, found {matches}"
    return str(matches[0])


def test_postgres_uses_the_repository_hba_file() -> None:
    assert "- hba_file=/etc/postgresql/pg_hba.conf" in COMPOSE
    assert "- ./infra/db/pg_hba.conf:/etc/postgresql/pg_hba.conf:ro" in COMPOSE


def test_pgbouncer_address_is_pinned_inside_the_subnet_and_outside_the_dynamic_range() -> None:
    subnet = ipaddress.ip_network(_compose_value("subnet"))
    dynamic = ipaddress.ip_network(_compose_value("ip_range"))
    gateway = ipaddress.ip_address(_compose_value("gateway"))
    pgbouncer = ipaddress.ip_address(_compose_value("ipv4_address"))
    assert dynamic.subnet_of(subnet)  # type: ignore[arg-type]
    assert pgbouncer in subnet
    assert pgbouncer not in dynamic
    assert pgbouncer != gateway


def test_runtime_role_is_accepted_only_from_pgbouncer_and_rejected_everywhere_else() -> None:
    pgbouncer = _compose_value("ipv4_address")
    rules = _hba_rules()
    runtime = [r for r in rules if r[0] != "local" and r[2] in ("pebble_backend", "all")]
    # First matching rule decides: the allow rule, then the explicit reject, before any
    # rule that could admit pebble_backend from another address.
    assert runtime[0] == ["host", "pebble", "pebble_backend", f"{pgbouncer}/32", "scram-sha-256"]
    assert runtime[1] == ["host", "all", "pebble_backend", "all", "reject"]


def test_every_tcp_rule_uses_scram_or_reject_and_socket_rules_use_peer() -> None:
    for rule in _hba_rules():
        if rule[0] == "local":
            assert rule[-1] == "peer"
        else:
            assert rule[0] == "host"
            assert rule[-1] in ("scram-sha-256", "reject")
        assert "replication" not in rule[1]
        assert rule[-1] not in ("trust", "password", "md5")
