"""Categories, transactions, receipts, derived balances and the wallet lock, exercised as
``pebble_backend`` with plain SQL (M5 slice 2, revision ``c7e1a4d95b38``).

No application code is involved: these tests show what the database itself allows. The rows
are committed once by the owner and every check runs in a transaction that is rolled back.

The cast is that of ``test_wallet_isolation.py``: Alice owns a family space with a locked
currency, and a personal one; Bob is a Member of the family space; Carol was removed from
it; Dave owns another family space whose currency is not locked. Each space has a few
categories, inserted as the backfill inserts them.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any, Final

import pytest
from sqlalchemy import Engine, text

from tests.database.test_wallet_isolation import HASH, NAMES, As, World, _seed, acting
from tests.spaces_support import delete_spaces_of

DENIED: Final = "42501"
CHECK: Final = "23514"
UNIQUE: Final = "23505"
FOREIGN_KEY: Final = "23503"

# (label, space, kind, name, domain_key, position)
CATEGORIES: Final = (
    ("food", "alice_family", "expense", "Food", "groceries", 1),
    ("rent", "alice_family", "expense", "Rent", "housing", 2),
    ("pay", "alice_family", "income", "Pay", "salary", 1),
    ("own", "alice_personal", "expense", "Own", "groceries", 1),
    ("own_pay", "alice_personal", "income", "Own pay", "salary", 1),
    ("dave_food", "dave_family", "expense", "Food", "groceries", 1),
)

_ADD: Final = (
    "INSERT INTO app.categories (id, space_id, kind, name, created_by, client_request_id,"
    " client_request_hash)"
    " VALUES (gen_random_uuid(), :s, :kind, :name, :by, gen_random_uuid(), :hash)"
)
_RENAME: Final = "UPDATE app.categories SET name = :name, updated_by = :by WHERE id = :c"
_ARCHIVE: Final = (
    "UPDATE app.categories SET archived_at = now(), archived_by = :by, updated_by = :by"
    " WHERE id = :c"
)
_SPEND: Final = (
    "INSERT INTO app.transactions (id, space_id, type, amount, occurred_on, wallet_id,"
    " category_id, created_by, client_request_id, client_request_hash)"
    " VALUES (:id, :s, :type, :amount, :on, :w, :c, :by, gen_random_uuid(), :hash)"
)
_RECEIPT: Final = (
    "INSERT INTO app.transaction_receipts (transaction_id, space_id, wallet_balance, warnings)"
    " VALUES (:t, :s, :balance, CAST(:warnings AS text[]))"
)
_LOCK: Final = "SELECT app.lock_wallet_for_record(:s, :w)"
_BALANCES: Final = "SELECT wallet_id, balance FROM app.wallet_balances(:s)"
DAY: Final = date(2026, 12, 10)
OPENED: Final = date(2026, 12, 1)


class Finance(World):
    def __init__(self) -> None:
        super().__init__()
        self.categories: dict[str, uuid.UUID] = {}


@pytest.fixture(scope="module")
def world(owner_engine: Engine) -> Iterator[Finance]:
    built = Finance()
    with owner_engine.begin() as connection:
        _seed(connection, built)
        for label, space, kind, name, domain_key, position in CATEGORIES:
            built.categories[label] = uuid.uuid4()
            connection.execute(
                text(
                    "INSERT INTO app.categories (id, space_id, kind, name, domain_key,"
                    " icon_key, position, created_by)"
                    " SELECT :id, s.id, :kind, :name, :domain_key, 'basket', :position,"
                    " s.created_by FROM app.spaces AS s WHERE s.id = :s"
                ),
                {
                    "id": built.categories[label], "s": built.spaces[space], "kind": kind,
                    "name": name, "domain_key": domain_key, "position": position,
                },
            )  # fmt: skip
    try:
        yield built
    finally:
        ids = list(built.people.values())
        delete_spaces_of(owner_engine, ids)
        with owner_engine.begin() as connection:
            connection.execute(
                text("DELETE FROM app_auth.accounts WHERE id = ANY(:ids)"), {"ids": ids}
            )


def become(user: As, user_id: uuid.UUID | None) -> None:
    """Continue the same transaction as someone else."""
    user.value("SELECT set_config('pebble.user_id', :id, true)", id=str(user_id or ""))


def spend(
    user: As,
    world: Finance,
    by: str,
    *,
    wallet: str = "shared",
    category: str = "food",
    space: str = "alice_family",
    kind: str = "expense",
    amount: str = "10",
    on: date = DAY,
) -> uuid.UUID:
    transaction_id = uuid.uuid4()
    assert user.count(
        _SPEND, id=transaction_id, s=world.spaces[space], type=kind, amount=Decimal(amount),
        on=on, w=world.wallets[wallet], c=world.categories[category], by=world.people[by],
        hash=HASH,
    ) == 1  # fmt: skip
    return transaction_id


def _spend_values(world: Finance, by: str, **changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "id": uuid.uuid4(), "s": world.spaces["alice_family"], "type": "expense",
        "amount": Decimal("10"), "on": DAY, "w": world.wallets["shared"],
        "c": world.categories["food"], "by": world.people[by], "hash": HASH,
    }  # fmt: skip
    return {**values, **changes}


# ------------------------------------------------------------------- what is visible

VISIBLE: Final[dict[str, set[str]]] = {
    "alice": {"food", "rent", "pay", "own", "own_pay"},
    "bob": {"food", "rent", "pay"},
    "carol": set(),
    "dave": {"dave_food"},
}


@pytest.mark.parametrize("name", NAMES)
def test_an_unscoped_query_returns_only_the_categories_of_the_callers_spaces(
    runtime_engine: Engine, world: Finance, name: str
) -> None:
    with acting(runtime_engine, world.people[name]) as user:
        seen = {row.id for row in user.rows("SELECT id FROM app.categories")}
    assert seen == {world.categories[label] for label in VISIBLE[name]}


def test_transactions_and_receipts_are_visible_to_active_members_only(
    runtime_engine: Engine, world: Finance
) -> None:
    family = world.spaces["alice_family"]
    with acting(runtime_engine, world.people["alice"]) as user:
        shared = spend(user, world, "alice")
        private = spend(user, world, "alice", wallet="private", category="own",
                        space="alice_personal")  # fmt: skip
        for transaction_id, space in ((shared, family), (private, world.spaces["alice_personal"])):
            assert user.count(_RECEIPT, t=transaction_id, s=space, balance=1, warnings=[]) == 1
        expected = {
            "alice": {shared, private},
            "bob": {shared},
            "carol": set(),
            "dave": set(),
        }
        for name in NAMES:
            become(user, world.people[name])
            assert {r.id for r in user.rows("SELECT id FROM app.transactions")} == expected[name]
            receipts = user.rows("SELECT transaction_id FROM app.transaction_receipts")
            assert {r.transaction_id for r in receipts} == expected[name]
        for identity in (None, uuid.uuid4()):
            become(user, identity)
            for table in ("categories", "transactions", "transaction_receipts"):
                assert user.rows(f"SELECT * FROM app.{table}") == []  # noqa: S608


# ------------------------------------------------------------------------ categories


def test_only_the_owner_adds_categories_and_only_in_their_own_name(
    runtime_engine: Engine, world: Finance
) -> None:
    family, people = world.spaces["alice_family"], world.people
    with acting(runtime_engine, people["alice"]) as alice:
        assert alice.count(_ADD, s=family, kind="expense", name="Pets", by=people["alice"],
                           hash=HASH) == 1  # fmt: skip
        added = alice.rows(
            "SELECT domain_key, icon_key, position FROM app.categories"
            " WHERE space_id = :s AND name = 'Pets'", s=family,
        )  # fmt: skip
        assert [tuple(row) for row in added] == [(None, "generic", None)]
        alice.refused(DENIED, _ADD, s=family, kind="expense", name="Toys", by=people["bob"],
                      hash=HASH)  # fmt: skip
        alice.refused(DENIED, _ADD, s=world.spaces["dave_family"], kind="expense", name="Toys",
                      by=people["alice"], hash=HASH)  # fmt: skip
        # Not born archived.
        alice.refused(
            DENIED,
            "INSERT INTO app.categories (id, space_id, kind, name, created_by,"
            " client_request_id, client_request_hash, archived_at, archived_by)"
            " VALUES (gen_random_uuid(), :s, 'expense', 'Old', :by, gen_random_uuid(), :hash,"
            " now(), :by)",
            s=family, by=people["alice"], hash=HASH,
        )  # fmt: skip
    for name in ("bob", "carol", "dave"):
        with acting(runtime_engine, people[name]) as other:
            other.refused(DENIED, _ADD, s=family, kind="expense", name="Toys", by=people[name],
                          hash=HASH)  # fmt: skip
    with acting(runtime_engine, None) as nobody:
        nobody.refused(DENIED, _ADD, s=family, kind="expense", name="Toys", by=people["alice"],
                       hash=HASH)  # fmt: skip


def test_a_category_is_either_seeded_or_added_by_a_request(
    owner_engine: Engine, world: Finance
) -> None:
    values = {"s": world.spaces["alice_family"], "by": world.people["alice"]}
    with acting(owner_engine, None) as owner:
        # Neither a domain key nor a request ID.
        owner.refused(
            CHECK,
            "INSERT INTO app.categories (id, space_id, kind, name, created_by)"
            " VALUES (gen_random_uuid(), :s, 'expense', 'Toys', :by)",
            **values,
        )
        # Both.
        owner.refused(
            CHECK,
            "INSERT INTO app.categories (id, space_id, kind, name, created_by, domain_key,"
            " position, client_request_id, client_request_hash)"
            " VALUES (gen_random_uuid(), :s, 'expense', 'Toys', :by, 'toys', 9,"
            " gen_random_uuid(), :hash)",
            **values, hash=HASH,
        )  # fmt: skip
        # A seeded row needs its position, and a domain key is used once per space.
        owner.refused(
            CHECK,
            "INSERT INTO app.categories (id, space_id, kind, name, created_by, domain_key)"
            " VALUES (gen_random_uuid(), :s, 'expense', 'Toys', :by, 'toys')",
            **values,
        )
        owner.refused(
            UNIQUE,
            "INSERT INTO app.categories (id, space_id, kind, name, created_by, domain_key,"
            " position) VALUES (gen_random_uuid(), :s, 'income', 'Toys', :by, 'groceries', 9)",
            **values,
        )


def test_only_the_owner_renames_and_archives(runtime_engine: Engine, world: Finance) -> None:
    people, food = world.people, world.categories["food"]
    with acting(runtime_engine, people["alice"]) as alice:
        assert alice.count(_RENAME, name="Groceries", by=people["alice"], c=food) == 1
        alice.refused(DENIED, _RENAME, name="Groceries", by=people["bob"], c=food)  # her name
        assert alice.count(_ARCHIVE, by=people["alice"], c=food) == 1
        # An archived category is not changed again and is never restored.
        assert alice.count(_RENAME, name="Again", by=people["alice"], c=food) == 0
        assert alice.count(
            "UPDATE app.categories SET archived_at = NULL, archived_by = NULL, updated_by = :by"
            " WHERE id = :c", by=people["alice"], c=food,
        ) == 0  # fmt: skip
        kept = alice.rows("SELECT name, domain_key, version FROM app.categories WHERE id = :c",
                          c=food)  # fmt: skip
        assert [tuple(row) for row in kept] == [("Groceries", "groceries", 1)]
    for name in ("bob", "carol", "dave"):
        with acting(runtime_engine, people[name]) as other:
            assert other.count(_RENAME, name="x", by=people[name], c=food) == 0
            assert other.count(_ARCHIVE, by=people[name], c=food) == 0


def test_fixed_category_columns_cannot_be_changed_and_nothing_is_deleted(
    runtime_engine: Engine, world: Finance
) -> None:
    with acting(runtime_engine, world.people["alice"]) as alice:
        for column, value in (
            ("kind", "'income'"),
            ("domain_key", "'other'"),
            ("icon_key", "'bag'"),
            ("position", "5"),
            ("space_id", "gen_random_uuid()"),
            ("created_by", "gen_random_uuid()"),
            ("created_at", "now()"),
            ("client_request_id", "gen_random_uuid()"),
        ):
            alice.refused(DENIED, f"UPDATE app.categories SET {column} = {value}")  # noqa: S608
        alice.refused(DENIED, "DELETE FROM app.categories")
        alice.refused(DENIED, "TRUNCATE app.categories")


def test_active_names_are_unique_per_space_and_kind_whatever_the_case(
    runtime_engine: Engine, world: Finance
) -> None:
    family, personal, alice_id = (
        world.spaces["alice_family"],
        world.spaces["alice_personal"],
        world.people["alice"],
    )
    with acting(runtime_engine, alice_id) as alice:

        def add(space: uuid.UUID, kind: str, name: str) -> dict[str, Any]:
            return {"s": space, "kind": kind, "name": name, "by": alice_id, "hash": HASH}

        for name in ("Food", "FOOD", "food", "fOOd"):
            alice.refused(UNIQUE, _ADD, **add(family, "expense", name))
        alice.refused(UNIQUE, _RENAME, name="RENT", by=alice_id, c=world.categories["food"])
        # The other kind, another space, and a change of case of its own name are fine.
        assert alice.count(_ADD, **add(family, "income", "Food")) == 1
        assert alice.count(_ADD, **add(personal, "expense", "Food")) == 1
        assert alice.count(_RENAME, name="FOOD", by=alice_id, c=world.categories["food"]) == 1
        # An archived name does not block an active one.
        assert alice.count(_ARCHIVE, by=alice_id, c=world.categories["food"]) == 1
        assert alice.count(_ADD, **add(family, "expense", "food")) == 1
        alice.refused(UNIQUE, _ADD, **add(family, "expense", "Food"))


def test_each_kind_keeps_one_active_category(
    runtime_engine: Engine, owner_engine: Engine, world: Finance
) -> None:
    alice_id, categories = world.people["alice"], world.categories
    with acting(runtime_engine, alice_id) as alice:
        # The only expense category of the personal space.
        alice.refused(CHECK, _ARCHIVE, by=alice_id, c=categories["own"])
        alice.refused(CHECK, _ARCHIVE, by=alice_id, c=categories["own_pay"])
        # One of two may go; the last one may not.
        assert alice.count(_ARCHIVE, by=alice_id, c=categories["rent"]) == 1
        alice.refused(CHECK, _ARCHIVE, by=alice_id, c=categories["food"])
        # The other kind is counted separately.
        alice.refused(CHECK, _ARCHIVE, by=alice_id, c=categories["pay"])
        # A new one frees the old one.
        assert alice.count(_ADD, s=world.spaces["alice_family"], kind="expense", name="Pets",
                           by=alice_id, hash=HASH) == 1  # fmt: skip
        assert alice.count(_ARCHIVE, by=alice_id, c=categories["food"]) == 1
    with acting(owner_engine, None) as owner:  # for every role
        owner.refused(CHECK, _ARCHIVE, by=alice_id, c=categories["own"])


def test_an_archived_space_accepts_no_category_change(owner_engine: Engine, world: Finance) -> None:
    alice_id, family = world.people["alice"], world.spaces["alice_family"]
    with acting(owner_engine, alice_id) as alice:  # a request, whatever the role
        alice.count(
            "UPDATE app.spaces SET archived_at = now(), archived_by = :by WHERE id = :s",
            by=alice_id, s=family,
        )  # fmt: skip
        alice.refused(CHECK, _ADD, s=family, kind="expense", name="Pets", by=alice_id, hash=HASH)
        alice.refused(CHECK, _RENAME, name="x", by=alice_id, c=world.categories["food"])
        alice.refused(CHECK, _ARCHIVE, by=alice_id, c=world.categories["rent"])


# ---------------------------------------------------------------------- transactions


def test_members_record_transactions_in_their_own_name_only(
    runtime_engine: Engine, world: Finance
) -> None:
    for name in ("alice", "bob"):
        with acting(runtime_engine, world.people[name]) as member:
            spend(member, world, name)
            spend(member, world, name, category="pay", kind="income", amount="0.0001")
            spend(member, world, name, wallet="bobs")  # any wallet of the space
    with acting(runtime_engine, world.people["bob"]) as bob:
        bob.refused(DENIED, _SPEND, **_spend_values(world, "alice"))  # someone else's name
        bob.refused(
            DENIED, _SPEND,
            **_spend_values(world, "bob", s=world.spaces["alice_personal"],
                            w=world.wallets["private"], c=world.categories["own"]),
        )  # fmt: skip
    for name in ("carol", "dave"):
        with acting(runtime_engine, world.people[name]) as outsider:
            outsider.refused(DENIED, _SPEND, **_spend_values(world, name))
    with acting(runtime_engine, None) as nobody:
        nobody.refused(DENIED, _SPEND, **_spend_values(world, "alice"))


def test_a_transaction_stays_inside_its_space(runtime_engine: Engine, world: Finance) -> None:
    with acting(runtime_engine, world.people["alice"]) as alice:
        # A wallet or a category of her other space.
        alice.refused(FOREIGN_KEY, _SPEND,
                      **_spend_values(world, "alice", w=world.wallets["private"]))  # fmt: skip
        alice.refused(FOREIGN_KEY, _SPEND,
                      **_spend_values(world, "alice", c=world.categories["own"]))  # fmt: skip
        alice.refused(FOREIGN_KEY, _SPEND,
                      **_spend_values(world, "alice", c=world.categories["dave_food"]))  # fmt: skip
        alice.refused(FOREIGN_KEY, _SPEND, **_spend_values(world, "alice", w=uuid.uuid4()))


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": Decimal("0")},
        {"amount": Decimal("-1")},
        {"type": "transfer"},
        {"on": date(2026, 11, 30)},  # the day before the wallet's opening date
        {"type": "income"},  # an expense category
    ],
)
def test_the_database_refuses_an_invalid_transaction_for_every_role(
    runtime_engine: Engine, owner_engine: Engine, world: Finance, changes: dict[str, Any]
) -> None:
    with acting(runtime_engine, world.people["alice"]) as alice:
        alice.refused(CHECK, _SPEND, **_spend_values(world, "alice", **changes))
    with acting(owner_engine, None) as owner:
        owner.refused(CHECK, _SPEND, **_spend_values(world, "alice", **changes))


def test_the_opening_date_itself_is_accepted(runtime_engine: Engine, world: Finance) -> None:
    with acting(runtime_engine, world.people["alice"]) as alice:
        spend(alice, world, "alice", on=OPENED)


def test_an_archived_space_takes_no_transaction_for_any_role(
    owner_engine: Engine, world: Finance
) -> None:
    """The trigger also refuses a space whose currency is not locked. That state cannot be
    reached with a wallet in it: ``wallets_write_check`` refuses the wallet first, and the
    lock is never taken away again (``spaces_currency_guard``)."""
    with acting(owner_engine, None) as owner:
        assert owner.count(_SPEND, **_spend_values(world, "alice")) == 1
        owner.count(
            "UPDATE app.spaces SET archived_at = now(), archived_by = :by WHERE id = :s",
            by=world.people["alice"], s=world.spaces["alice_family"],
        )  # fmt: skip
        owner.refused(CHECK, _SPEND, **_spend_values(world, "alice"))


def test_a_transaction_is_never_changed_or_deleted(runtime_engine: Engine, world: Finance) -> None:
    with acting(runtime_engine, world.people["alice"]) as alice:
        spend(alice, world, "alice")
        for statement in (
            "UPDATE app.transactions SET amount = 1",
            "UPDATE app.transactions SET note = 'x'",
            "UPDATE app.transactions SET occurred_on = DATE '2026-12-02'",
            "UPDATE app.transactions SET category_id = gen_random_uuid()",
            "DELETE FROM app.transactions",
            "TRUNCATE app.transactions",
        ):
            alice.refused(DENIED, statement)


def test_no_transaction_column_stores_a_balance(owner_engine: Engine) -> None:
    def columns(table: str) -> set[str]:
        with owner_engine.connect() as connection:
            return set(
                connection.execute(
                    text(
                        "SELECT a.attname::text FROM pg_catalog.pg_attribute AS a"
                        " WHERE a.attrelid = CAST(:t AS regclass) AND a.attnum > 0"
                        " AND NOT a.attisdropped"
                    ),
                    {"t": f"app.{table}"},
                ).scalars()
            )

    assert not {column for column in columns("transactions") if "balance" in column}
    assert columns("transaction_receipts") == {
        "transaction_id", "space_id", "wallet_balance", "warnings", "created_at",
    }  # fmt: skip


# --------------------------------------------------------------------------- balances


def test_a_balance_is_the_opening_balance_plus_income_minus_expenses(
    runtime_engine: Engine, world: Finance
) -> None:
    family, shared, bobs = (
        world.spaces["alice_family"],
        world.wallets["shared"],
        world.wallets["bobs"],
    )
    with acting(runtime_engine, world.people["alice"]) as user:
        spend(user, world, "alice", category="pay", kind="income", amount="0.1")
        spend(user, world, "alice", category="pay", kind="income", amount="0.2")
        spend(user, world, "alice", amount="1000.0001")
        become(user, world.people["bob"])
        spend(user, world, "bob", wallet="bobs", amount="0.75")
        expected = {
            shared: Decimal("-899.2001"),  # 100.5 + 0.1 + 0.2 - 1000.0001, exactly
            bobs: Decimal("-21.0000"),
        }
        for name in ("alice", "bob"):
            become(user, world.people[name])
            assert dict(tuple(row) for row in user.rows(_BALANCES, s=family)) == expected
        for name in ("carol", "dave"):
            become(user, world.people[name])
            assert user.rows(_BALANCES, s=family) == []
        # The other space's wallet is untouched, and a corrected opening balance carries over.
        become(user, world.people["alice"])
        assert dict(tuple(r) for r in user.rows(_BALANCES, s=world.spaces["alice_personal"])) == {
            world.wallets["private"]: Decimal("7.0000")
        }
        user.count("UPDATE app.wallets SET opening_balance = 0, updated_by = :by WHERE id = :w",
                   by=world.people["alice"], w=shared)  # fmt: skip
        assert dict(tuple(row) for row in user.rows(_BALANCES, s=family))[shared] == Decimal(
            "-999.7001"
        )


def test_a_receipt_never_changes_a_balance(runtime_engine: Engine, world: Finance) -> None:
    family = world.spaces["alice_family"]
    with acting(runtime_engine, world.people["alice"]) as alice:
        transaction_id = spend(alice, world, "alice", amount="0.5")
        before = dict(tuple(row) for row in alice.rows(_BALANCES, s=family))
        assert before[world.wallets["shared"]] == Decimal("100.0000")
        assert alice.count(_RECEIPT, t=transaction_id, s=family, balance=Decimal("123456.7891"),
                           warnings=["negative_balance"]) == 1  # fmt: skip
        assert dict(tuple(row) for row in alice.rows(_BALANCES, s=family)) == before
        stored = alice.rows("SELECT wallet_balance, warnings FROM app.transaction_receipts")
        assert [tuple(row) for row in stored] == [(Decimal("123456.7891"), ["negative_balance"])]


# --------------------------------------------------------------------------- receipts


def test_a_receipt_is_written_once_by_the_creator_and_never_changed(
    runtime_engine: Engine, world: Finance
) -> None:
    family = world.spaces["alice_family"]
    with acting(runtime_engine, world.people["alice"]) as user:
        first = spend(user, world, "alice")
        second = spend(user, world, "alice")
        # Bob is a member, but it is not his transaction.
        become(user, world.people["bob"])
        user.refused(DENIED, _RECEIPT, t=first, s=family, balance=1, warnings=[])
        become(user, world.people["carol"])
        user.refused(DENIED, _RECEIPT, t=first, s=family, balance=1, warnings=[])
        become(user, world.people["alice"])
        # Not for another space, and not for a transaction that does not exist.
        user.refused(DENIED, _RECEIPT, t=first, s=world.spaces["alice_personal"], balance=1,
                     warnings=[])  # fmt: skip
        user.refused(DENIED, _RECEIPT, t=uuid.uuid4(), s=family, balance=1, warnings=[])
        assert user.count(_RECEIPT, t=first, s=family, balance=Decimal("-1.5"), warnings=[]) == 1
        user.refused(UNIQUE, _RECEIPT, t=first, s=family, balance=2, warnings=[])
        user.refused(CHECK, _RECEIPT, t=second, s=family, balance=2, warnings=["made_up"])
        for statement in (
            "UPDATE app.transaction_receipts SET wallet_balance = 0",
            "UPDATE app.transaction_receipts SET warnings = '{}'",
            "DELETE FROM app.transaction_receipts",
            "TRUNCATE app.transaction_receipts",
        ):
            user.refused(DENIED, statement)


# ------------------------------------------------------------------- the wallet lock


def test_a_members_own_share_lock_finds_no_row_on_another_members_wallet(
    runtime_engine: Engine, world: Finance
) -> None:
    """Why the lock function exists: the update policy applies to row locks as well."""
    own = "SELECT id FROM app.wallets WHERE id = :w FOR SHARE"
    with acting(runtime_engine, world.people["bob"]) as bob:
        assert bob.rows("SELECT id FROM app.wallets WHERE id = :w", w=world.wallets["shared"])
        assert bob.rows(own, w=world.wallets["shared"]) == []
        assert len(bob.rows(own, w=world.wallets["bobs"])) == 1
    with acting(runtime_engine, world.people["alice"]) as alice:
        assert len(alice.rows(own, w=world.wallets["shared"])) == 1
        assert len(alice.rows(own, w=world.wallets["bobs"])) == 1


def test_the_lock_function_serves_active_members_of_the_wallets_space_only(
    runtime_engine: Engine, world: Finance
) -> None:
    family, personal = world.spaces["alice_family"], world.spaces["alice_personal"]
    shared, private = world.wallets["shared"], world.wallets["private"]
    for name in ("alice", "bob"):
        with acting(runtime_engine, world.people[name]) as member:
            assert member.value(_LOCK, s=family, w=shared) == OPENED
            assert member.value(_LOCK, s=family, w=world.wallets["bobs"]) == OPENED
            assert member.value(_LOCK, s=family, w=private) is None  # another space's wallet
            assert member.value(_LOCK, s=family, w=uuid.uuid4()) is None
            assert member.value(_LOCK, s=uuid.uuid4(), w=shared) is None
    with acting(runtime_engine, world.people["alice"]) as alice:
        assert alice.value(_LOCK, s=personal, w=private) == OPENED
        assert alice.value(_LOCK, s=personal, w=shared) is None
    with acting(runtime_engine, world.people["bob"]) as bob:
        assert bob.value(_LOCK, s=personal, w=private) is None
    for name in ("carol", "dave"):  # a former member and an outsider
        with acting(runtime_engine, world.people[name]) as other:
            assert other.value(_LOCK, s=family, w=shared) is None
            assert other.value(_LOCK, s=personal, w=private) is None
    for identity in (None, uuid.uuid4()):
        with acting(runtime_engine, identity) as nobody:
            assert nobody.value(_LOCK, s=family, w=shared) is None


def test_through_the_lock_function_a_member_records_in_a_wallet_they_still_cannot_change(
    runtime_engine: Engine, world: Finance
) -> None:
    shared, bob_id = world.wallets["shared"], world.people["bob"]
    with acting(runtime_engine, bob_id) as bob:
        assert bob.value(_LOCK, s=world.spaces["alice_family"], w=shared) == OPENED
        spend(bob, world, "bob")
        for statement in (
            "UPDATE app.wallets SET name = 'x', updated_by = :by WHERE id = :w",
            "UPDATE app.wallets SET opening_balance = 5, updated_by = :by WHERE id = :w",
            "UPDATE app.wallets SET opening_date = DATE '2026-11-01', updated_by = :by"
            " WHERE id = :w",
        ):
            assert bob.count(statement, by=bob_id, w=shared) == 0


def test_the_lock_function_is_secured_as_decided(owner_engine: Engine) -> None:
    with owner_engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT pg_catalog.pg_get_userbyid(p.proowner), p.prosecdef, p.proconfig,"
                " p.provolatile::text, pg_catalog.format_type(p.prorettype, NULL),"
                " pg_catalog.has_function_privilege('pebble_backend', p.oid, 'EXECUTE'),"
                " EXISTS (SELECT FROM pg_catalog.aclexplode(p.proacl) AS a WHERE a.grantee = 0),"
                " p.prosrc"
                " FROM pg_catalog.pg_proc AS p"
                " WHERE p.oid = 'app.lock_wallet_for_record(uuid, uuid)'::regprocedure"
            )
        ).one()
        assert tuple(row)[:7] == (
            "pebble_owner",
            True,
            ['search_path=""'],
            "v",
            "date",
            True,
            False,
        )
        source = str(row.prosrc)
        assert "FOR SHARE" in source
        assert "EXECUTE" not in source.upper()  # no dynamic SQL
        assert source.count("app.is_active_member(p_space_id)") == 2  # before and after the lock
        # The trigger functions are nobody's to call, and the balance function runs with the
        # caller's rights, so row-level security still decides what it sees.
        for function in (
            "check_category_write()",
            "check_transaction_write()",
            "check_wallet_opening_date()",
        ):
            assert not connection.execute(
                text("SELECT pg_catalog.has_function_privilege('pebble_backend', :f, 'EXECUTE')"),
                {"f": f"app.{function}"},
            ).scalar_one()
        assert not connection.execute(
            text(
                "SELECT prosecdef FROM pg_catalog.pg_proc"
                " WHERE oid = 'app.wallet_balances(uuid)'::regprocedure"
            )
        ).scalar_one()


# ------------------------------------------------------------------- the opening date


def test_an_opening_date_never_moves_past_a_transaction_for_any_role(
    runtime_engine: Engine, owner_engine: Engine, world: Finance
) -> None:
    move = "UPDATE app.wallets SET opening_date = :on, updated_by = :by WHERE id = :w"
    alice_id, shared = world.people["alice"], world.wallets["shared"]
    with acting(runtime_engine, alice_id) as alice:
        # Without transactions the date moves freely.
        assert alice.count(move, on=date(2026, 12, 25), by=alice_id, w=world.wallets["bobs"]) == 1
        spend(alice, world, "alice", on=DAY)
        alice.refused(CHECK, move, on=date(2026, 12, 11), by=alice_id, w=shared)
        assert alice.count(move, on=DAY, by=alice_id, w=shared) == 1  # up to the transaction
        assert alice.count(move, on=date(2026, 11, 1), by=alice_id, w=shared) == 1  # earlier
        alice.refused(CHECK, move, on=date(2026, 12, 31), by=alice_id, w=shared)
    with acting(owner_engine, None) as owner:
        spend(owner, world, "alice", on=DAY)
        owner.refused(CHECK, move, on=date(2026, 12, 11), by=alice_id, w=shared)
