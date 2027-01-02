"""Upgrading a database that already holds spaces and wallets (``c7e1a4d95b38``).

The other suites only see the revision applied to a database without spaces. Here a
throwaway database next to ``pebble`` is migrated to ``a9d4c3f17b62`` (M5 slice 1), given
spaces as that version left them (personal and family, active and archived, with locked and
unlocked currencies, with and without wallets), and then upgraded. The ``pebble`` database is
never touched, and the throwaway database is dropped afterwards.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text

from app.finance import categories
from tests.database.test_wallet_isolation import HASH, World, _seed
from tests.integration.test_auth_migration_upgrade import (  # noqa: F401 - the shared fixture
    Scratch,
    scratch,
)

BEFORE = "a9d4c3f17b62"
AFTER = "c7e1a4d95b38"


def _snapshot(db: Scratch, table: str) -> list[Any]:
    return [
        row.data
        for row in db.rows(
            f"SELECT to_jsonb(t) AS data FROM app.{table} AS t"  # noqa: S608 - fixed names
            " ORDER BY to_jsonb(t)::text"
        )
    ]


def test_existing_spaces_get_the_sixteen_categories_and_nothing_else_changes(
    scratch: Scratch,  # noqa: F811 - the fixture
) -> None:
    scratch.upgrade(BEFORE)
    assert scratch.revision() == BEFORE
    world = World()
    with scratch.engine.begin() as connection:
        _seed(connection, world)  # a personal and a family space (locked), one unlocked
        # An archived family space that was renamed twice, with its own owner.
        world.spaces["archived"] = uuid.uuid4()
        connection.execute(
            text(
                "INSERT INTO app.spaces (id, type, name, primary_currency, created_by,"
                " client_request_id, client_request_hash)"
                " VALUES (:id, 'family', 'Old', 'JPY', :by, gen_random_uuid(), :hash)"
            ),
            {"id": world.spaces["archived"], "by": world.people["bob"], "hash": HASH},
        )
        connection.execute(
            text(
                "INSERT INTO app.space_members (space_id, profile_id, role)"
                " VALUES (:s, :p, 'owner')"
            ),
            {"s": world.spaces["archived"], "p": world.people["bob"]},
        )
        connection.execute(
            text(
                "UPDATE app.spaces SET version = 3, archived_at = now(), archived_by = :by"
                " WHERE id = :id"
            ),
            {"id": world.spaces["archived"], "by": world.people["bob"]},
        )
    before = {table: _snapshot(scratch, table) for table in ("spaces", "wallets", "audit_log")}
    assert len(before["spaces"]) == 4
    assert sorted(space["currency_locked_at"] is not None for space in before["spaces"]) == [
        False,
        False,
        True,
        True,
    ]

    scratch.upgrade(AFTER)
    assert scratch.revision() == AFTER

    # No space was touched: not its version, not its currency lock, nothing.
    for table, rows in before.items():
        assert _snapshot(scratch, table) == rows, table
    creators = {
        str(row.id): row.created_by for row in scratch.rows("SELECT id, created_by FROM app.spaces")
    }
    assert len(creators) == 4
    for space_id, creator in creators.items():
        seeded = scratch.rows(
            "SELECT kind, position, name, domain_key, icon_key, created_by, client_request_id,"
            " client_request_hash, archived_at, version FROM app.categories"
            " WHERE space_id = :id ORDER BY kind, position",
            id=space_id,
        )
        assert [tuple(row)[:5] for row in seeded] == [tuple(row) for row in categories.SEEDED]
        assert {tuple(row)[5:] for row in seeded} == {(creator, None, None, None, 1)}
    ((ids, total),) = scratch.rows("SELECT count(DISTINCT id), count(*) FROM app.categories")
    assert (ids, total) == (64, 64)

    # Balances are still the opening balances, and there is no transaction or receipt.
    balances = scratch.rows(
        "SELECT w.opening_balance, b.balance FROM app.wallets AS w"
        " JOIN app.wallet_balances(w.space_id) AS b ON b.wallet_id = w.id"
    )
    assert len(balances) == 3
    assert all(row.opening_balance == row.balance for row in balances)
    for table in ("transactions", "transaction_receipts"):
        assert scratch.rows(f"SELECT 1 FROM app.{table}") == []  # noqa: S608 - fixed names

    # The runtime role reads and inserts; it deletes none of the three.
    privileges = scratch.rows(
        "SELECT t.name, has_table_privilege('pebble_backend', 'app.' || t.name, 'SELECT'),"
        " has_table_privilege('pebble_backend', 'app.' || t.name, 'INSERT'),"
        " has_table_privilege('pebble_backend', 'app.' || t.name, 'DELETE')"
        " FROM (VALUES ('categories'), ('transactions'), ('transaction_receipts')) AS t (name)"
    )
    assert [tuple(row)[1:] for row in privileges] == [(True, True, False)] * 3

    # Applying the head again changes nothing.
    scratch.upgrade("head")
    ((total,),) = scratch.rows("SELECT count(*) FROM app.categories")
    assert total == 64
