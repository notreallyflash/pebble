"""Wallets, the currency gate and derived balances, exercised as ``pebble_backend`` with plain SQL.

No application code is involved: these tests show what the database itself allows. The rows
are committed once by the owner and every check runs in a transaction that is rolled back.

The cast: Alice owns a family space with a locked currency, and a personal one; Bob is a
Member of the family space; Carol was removed from it; Dave owns another family space that
has no financial record yet, so its currency is not locked.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any, Final

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.auth_support import insert_account, unique_email
from tests.spaces_support import delete_spaces_of

NAMES: Final = ("alice", "bob", "carol", "dave")
DENIED: Final = "42501"  # insufficient_privilege: a missing grant, a failed policy or the trigger
CHECK: Final = "23514"

_INSERT: Final = (
    "INSERT INTO app.wallets (id, space_id, name, opening_balance, opening_date, created_by,"
    " client_request_id, client_request_hash)"
    " VALUES (gen_random_uuid(), :s, 'New', 0, DATE '2026-12-01', :by, gen_random_uuid(), :hash)"
)
_GATE: Final = "SELECT app.lock_space_currency(:s, :expected)"
_SPACE_STATE: Final = (
    "SELECT currency_locked_at IS NOT NULL, version, primary_currency::text"
    " FROM app.spaces WHERE id = :s"
)
HASH: Final = b"h" * 32


class World:
    def __init__(self) -> None:
        self.people: dict[str, uuid.UUID] = {}
        self.spaces: dict[str, uuid.UUID] = {}
        self.wallets: dict[str, uuid.UUID] = {}


def _seed(connection: Connection, world: World) -> None:
    def run(sql: str, **values: Any) -> None:
        connection.execute(text(sql), values)

    for name in NAMES:
        world.people[name] = insert_account(connection, email=unique_email(name), password=None)
        run("INSERT INTO app.profiles (id, display_name) VALUES (:id, :n)",
            id=world.people[name], n=name)  # fmt: skip
    for label, kind, creator, locked in (
        ("alice_personal", "personal", "alice", True),
        ("alice_family", "family", "alice", True),
        ("dave_family", "family", "dave", False),
    ):
        world.spaces[label] = uuid.uuid4()
        family = kind == "family"
        run(
            "INSERT INTO app.spaces (id, type, name, primary_currency, created_by,"
            " client_request_id, client_request_hash, currency_locked_at)"
            " VALUES (:id, :kind, :label, 'EUR', :by, :key, :hash,"
            " CASE WHEN :locked THEN now() END)",
            id=world.spaces[label], kind=kind, label=label, by=world.people[creator],
            key=uuid.uuid4() if family else None, hash=HASH if family else None, locked=locked,
        )  # fmt: skip
        run("INSERT INTO app.space_members (space_id, profile_id, role) VALUES (:s, :p, 'owner')",
            s=world.spaces[label], p=world.people[creator])  # fmt: skip
    family_id = world.spaces["alice_family"]
    run("INSERT INTO app.space_members (space_id, profile_id, role) VALUES (:s, :p, 'member')",
        s=family_id, p=world.people["bob"])  # fmt: skip
    run("INSERT INTO app.space_members (space_id, profile_id, role, status, ended_at)"
        " VALUES (:s, :p, 'member', 'removed', now())",
        s=family_id, p=world.people["carol"])  # fmt: skip
    for label, space, creator, amount in (
        ("shared", "alice_family", "alice", "100.5000"),
        ("bobs", "alice_family", "bob", "-20.2500"),
        ("private", "alice_personal", "alice", "7.0000"),
    ):
        world.wallets[label] = uuid.uuid4()
        run(
            "INSERT INTO app.wallets (id, space_id, name, opening_balance, opening_date,"
            " created_by, client_request_id, client_request_hash)"
            " VALUES (:id, :s, :label, :amount, DATE '2026-12-01', :by, gen_random_uuid(), :hash)",
            id=world.wallets[label], s=world.spaces[space], label=label, amount=Decimal(amount),
            by=world.people[creator], hash=HASH,
        )  # fmt: skip


@pytest.fixture(scope="module")
def world(owner_engine: Engine) -> Iterator[World]:
    built = World()
    with owner_engine.begin() as connection:
        _seed(connection, built)
    try:
        yield built
    finally:
        ids = list(built.people.values())
        delete_spaces_of(owner_engine, ids)
        with owner_engine.begin() as connection:
            connection.execute(
                text("DELETE FROM app_auth.accounts WHERE id = ANY(:ids)"), {"ids": ids}
            )


class As:
    """One user's transaction, rolled back at the end."""

    def __init__(self, connection: Connection) -> None:
        self.connection = connection

    def rows(self, sql: str, **values: Any) -> list[Any]:
        return list(self.connection.execute(text(sql), values))

    def value(self, sql: str, **values: Any) -> Any:
        return self.connection.execute(text(sql), values).scalar_one()

    def count(self, sql: str, **values: Any) -> int:
        """Rows an INSERT or UPDATE affected."""
        return int(self.connection.execute(text(sql), values).rowcount)

    def refused(self, sqlstate: str, sql: str, **values: Any) -> None:
        savepoint = self.connection.begin_nested()
        with pytest.raises(DBAPIError) as caught:
            self.connection.execute(text(sql), values)
        assert getattr(caught.value.orig, "sqlstate", None) == sqlstate, caught.value
        savepoint.rollback()


@contextmanager
def acting(engine: Engine, user_id: uuid.UUID | None) -> Iterator[As]:
    with engine.connect() as connection, connection.begin() as transaction:
        if user_id is not None:
            connection.execute(
                text("SELECT set_config('pebble.user_id', :id, true)"), {"id": str(user_id)}
            )
        yield As(connection)
        transaction.rollback()


# ------------------------------------------------------------------- what is visible

VISIBLE: Final[dict[str, set[str]]] = {
    "alice": {"shared", "bobs", "private"},
    "bob": {"shared", "bobs"},
    "carol": set(),
    "dave": set(),
}


@pytest.mark.parametrize("name", NAMES)
def test_an_unscoped_query_returns_only_the_wallets_of_the_callers_spaces(
    runtime_engine: Engine, world: World, name: str
) -> None:
    with acting(runtime_engine, world.people[name]) as user:
        seen = {row.id for row in user.rows("SELECT id FROM app.wallets")}
    assert seen == {world.wallets[label] for label in VISIBLE[name]}


def test_without_a_known_identity_no_wallet_is_visible(
    runtime_engine: Engine, world: World
) -> None:
    for identity in (None, uuid.uuid4()):
        with acting(runtime_engine, identity) as nobody:
            assert nobody.rows("SELECT id FROM app.wallets") == []
            assert nobody.rows(
                "SELECT * FROM app.wallet_balances(:s)", s=world.spaces["alice_family"]
            ) == []  # fmt: skip


def test_balances_are_derived_for_members_only(runtime_engine: Engine, world: World) -> None:
    family, personal = world.spaces["alice_family"], world.spaces["alice_personal"]
    balances = "SELECT wallet_id, balance FROM app.wallet_balances(:s)"
    expected = {
        world.wallets["shared"]: Decimal("100.5000"),
        world.wallets["bobs"]: Decimal("-20.2500"),
    }
    for name in ("alice", "bob"):
        with acting(runtime_engine, world.people[name]) as member:
            assert dict(tuple(row) for row in member.rows(balances, s=family)) == expected
    with acting(runtime_engine, world.people["alice"]) as alice:
        assert dict(tuple(row) for row in alice.rows(balances, s=personal)) == {
            world.wallets["private"]: Decimal("7.0000")
        }
        # A balance follows the opening balance: nothing else stores it.
        alice.count(
            "UPDATE app.wallets SET opening_balance = 1.2345, updated_by = :by WHERE id = :w",
            by=world.people["alice"], w=world.wallets["shared"],
        )  # fmt: skip
        changed = dict(tuple(row) for row in alice.rows(balances, s=family))
        assert changed[world.wallets["shared"]] == Decimal("1.2345")
    for name in ("bob", "carol", "dave"):
        with acting(runtime_engine, world.people[name]) as other:
            assert other.rows(balances, s=personal) == []  # the personal space stays private
    for name in ("carol", "dave"):
        with acting(runtime_engine, world.people[name]) as outsider:
            assert outsider.rows(balances, s=family) == []


def test_no_column_stores_a_balance(owner_engine: Engine) -> None:
    with owner_engine.connect() as connection:
        columns = connection.execute(
            text(
                "SELECT a.attname::text FROM pg_catalog.pg_attribute AS a"
                " WHERE a.attrelid = 'app.wallets'::regclass AND a.attnum > 0"
                " AND NOT a.attisdropped"
            )
        ).scalars()
        assert {column for column in columns if "balance" in column} == {"opening_balance"}


# ----------------------------------------------------------------- what can be written


def test_members_create_wallets_in_their_own_name_only(
    runtime_engine: Engine, world: World
) -> None:
    family, personal = world.spaces["alice_family"], world.spaces["alice_personal"]
    people = world.people
    for name in ("alice", "bob"):
        with acting(runtime_engine, people[name]) as member:
            assert member.count(_INSERT, s=family, by=people[name], hash=HASH) == 1
    with acting(runtime_engine, people["bob"]) as bob:
        bob.refused(DENIED, _INSERT, s=family, by=people["alice"], hash=HASH)  # someone else
        bob.refused(DENIED, _INSERT, s=personal, by=people["bob"], hash=HASH)
    for name in ("carol", "dave"):
        with acting(runtime_engine, people[name]) as outsider:
            outsider.refused(DENIED, _INSERT, s=family, by=people[name], hash=HASH)
            outsider.refused(DENIED, _INSERT, s=personal, by=people[name], hash=HASH)
    with acting(runtime_engine, None) as nobody:
        nobody.refused(DENIED, _INSERT, s=family, by=people["alice"], hash=HASH)


def test_a_wallet_needs_a_space_whose_currency_is_locked_even_for_the_schema_owner(
    runtime_engine: Engine, owner_engine: Engine, world: World
) -> None:
    unlocked, dave_id = world.spaces["dave_family"], world.people["dave"]
    with acting(runtime_engine, dave_id) as dave:
        dave.refused(CHECK, _INSERT, s=unlocked, by=dave_id, hash=HASH)
    with acting(owner_engine, None) as owner:
        owner.refused(CHECK, _INSERT, s=unlocked, by=dave_id, hash=HASH)
        # And not in an archived space, locked or not.
        owner.count(
            "UPDATE app.spaces SET archived_at = now(), archived_by = :by WHERE id = :s",
            by=world.people["alice"], s=world.spaces["alice_family"],
        )  # fmt: skip
        owner.refused(
            CHECK, _INSERT, s=world.spaces["alice_family"], by=world.people["alice"], hash=HASH
        )


def test_the_owner_edits_any_wallet_and_a_member_only_the_details_of_their_own(
    runtime_engine: Engine, world: World
) -> None:
    people, wallets = world.people, world.wallets
    rename = "UPDATE app.wallets SET name = 'x', updated_by = :by WHERE id = :w"
    opening = "UPDATE app.wallets SET opening_balance = 5, updated_by = :by WHERE id = :w"
    date = "UPDATE app.wallets SET opening_date = DATE '2026-11-01', updated_by = :by WHERE id = :w"
    with acting(runtime_engine, people["alice"]) as alice:
        for statement in (rename, opening, date):
            for label in ("shared", "bobs", "private"):
                assert alice.count(statement, by=people["alice"], w=wallets[label]) == 1
        alice.refused(DENIED, rename, by=people["bob"], w=wallets["shared"])  # not in her name
    with acting(runtime_engine, people["bob"]) as bob:
        assert bob.count(rename, by=people["bob"], w=wallets["bobs"]) == 1
        for statement in (opening, date):
            bob.refused(DENIED, statement, by=people["bob"], w=wallets["bobs"])
        for statement in (rename, opening, date):
            assert bob.count(statement, by=people["bob"], w=wallets["shared"]) == 0
            assert bob.count(statement, by=people["bob"], w=wallets["private"]) == 0
    for name in ("carol", "dave"):
        with acting(runtime_engine, people[name]) as outsider:
            assert outsider.count("UPDATE app.wallets SET name = 'x', updated_by = :by",
                                  by=people[name]) == 0  # fmt: skip


def test_fixed_columns_cannot_be_changed_and_nothing_can_be_deleted(
    runtime_engine: Engine, world: World
) -> None:
    with acting(runtime_engine, world.people["alice"]) as alice:
        for column, value in (
            ("space_id", "gen_random_uuid()"),
            ("created_by", "gen_random_uuid()"),
            ("archived_at", "now()"),
            ("created_at", "now()"),
            ("client_request_id", "gen_random_uuid()"),
        ):
            alice.refused(DENIED, f"UPDATE app.wallets SET {column} = {value}")  # noqa: S608
        alice.refused(DENIED, "DELETE FROM app.wallets")
        alice.refused(DENIED, "TRUNCATE app.wallets")


# ------------------------------------------------------------------ the currency gate


def test_the_gate_locks_the_currency_only_for_a_member_and_only_on_a_match(
    runtime_engine: Engine, owner_engine: Engine, world: World
) -> None:
    space_id, dave_id = world.spaces["dave_family"], world.people["dave"]
    for name in ("alice", "bob", "carol"):  # not members of Dave's space
        with acting(runtime_engine, world.people[name]) as outsider:
            assert outsider.value(_GATE, s=space_id, expected="EUR") is None
    with acting(runtime_engine, None) as nobody:
        assert nobody.value(_GATE, s=space_id, expected="EUR") is None
    with acting(runtime_engine, dave_id) as dave:
        assert tuple(dave.rows(_SPACE_STATE, s=space_id)[0]) == (False, 1, "EUR")
        # Another currency: the current one comes back and nothing is locked.
        assert dave.value(_GATE, s=space_id, expected="SEK") == "EUR"
        assert tuple(dave.rows(_SPACE_STATE, s=space_id)[0]) == (False, 1, "EUR")
        dave.refused(CHECK, _INSERT, s=space_id, by=dave_id, hash=HASH)
        # The same currency: locked in this transaction, and the version does not move.
        assert dave.value(_GATE, s=space_id, expected="EUR") == "EUR"
        assert tuple(dave.rows(_SPACE_STATE, s=space_id)[0]) == (True, 1, "EUR")
        assert dave.count(_INSERT, s=space_id, by=dave_id, hash=HASH) == 1
        dave.refused(
            CHECK,
            "UPDATE app.spaces SET primary_currency = 'SEK', updated_by = :by WHERE id = :s",
            by=dave_id, s=space_id,
        )  # fmt: skip
        assert dave.count(
            "UPDATE app.spaces SET name = 'Renamed', updated_by = :by WHERE id = :s",
            by=dave_id, s=space_id,
        ) == 1  # fmt: skip
    # The transaction was rolled back: so was the lock, with the wallet.
    with acting(owner_engine, None) as owner:
        assert tuple(owner.rows(_SPACE_STATE, s=space_id)[0]) == (False, 1, "EUR")
        assert owner.rows("SELECT 1 FROM app.wallets WHERE space_id = :s", s=space_id) == []


def test_the_gate_keeps_an_existing_lock_and_still_reports_the_currency(
    runtime_engine: Engine, world: World
) -> None:
    space_id = world.spaces["alice_family"]
    locked_at = "SELECT currency_locked_at FROM app.spaces WHERE id = :s"
    for name in ("alice", "bob"):  # a Member passes the gate too, without rights on the space
        with acting(runtime_engine, world.people[name]) as member:
            before = member.value(locked_at, s=space_id)
            assert member.value(_GATE, s=space_id, expected="EUR") == "EUR"
            assert member.value(_GATE, s=space_id, expected="SEK") == "EUR"
            assert member.value(locked_at, s=space_id) == before
    with acting(runtime_engine, world.people["carol"]) as removed:
        assert removed.value(_GATE, s=space_id, expected="EUR") is None


def test_the_gate_refuses_an_archived_space(owner_engine: Engine, world: World) -> None:
    space_id, dave_id = world.spaces["dave_family"], world.people["dave"]
    with acting(owner_engine, dave_id) as dave:  # the owner role, acting with Dave's identity
        dave.count(
            "UPDATE app.spaces SET archived_at = now(), archived_by = :by WHERE id = :s",
            by=dave_id, s=space_id,
        )  # fmt: skip
        assert dave.value(_GATE, s=space_id, expected="EUR") is None
        assert tuple(dave.rows(_SPACE_STATE, s=space_id)[0]) == (False, 1, "EUR")


def test_the_gate_and_the_balances_are_not_public(owner_engine: Engine) -> None:
    with owner_engine.connect() as connection:
        for function in (
            "app.lock_space_currency(uuid, text)",
            "app.wallet_balances(uuid)",
            "app.check_wallet_write()",
        ):
            public = connection.execute(
                text("SELECT pg_catalog.has_function_privilege('public', :f, 'EXECUTE')"),
                {"f": function},
            ).scalar_one()
            assert public is False, function
        definer = connection.execute(
            text(
                "SELECT p.proname::text, p.prosecdef, p.proconfig FROM pg_catalog.pg_proc AS p"
                " WHERE p.pronamespace = 'app'::regnamespace"
                " AND p.proname IN ('lock_space_currency', 'check_wallet_write',"
                " 'wallet_balances') ORDER BY 1"
            )
        ).all()
        assert [tuple(row) for row in definer] == [
            ("check_wallet_write", True, ['search_path=""']),
            ("lock_space_currency", True, ['search_path=""']),
            ("wallet_balances", False, ['search_path=""']),
        ]
