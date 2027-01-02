"""Row-level security of the M4 tables, exercised as ``pebble_backend`` with plain SQL.

No application code is involved: these tests show what the database itself allows when a
query forgets its ``WHERE space_id = ...``. The rows are committed once by the owner and every
check runs in a transaction that is rolled back.

The cast: Alice owns the family space; Bob is a Member; Carol was removed from it (her
invitation is still ``accepted``); Dave owns another family space; Erin and Frank are invited
to Alice's, but Frank's address is unverified. Alice and Dave also have personal spaces.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Final

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.auth_support import insert_account, unique_email
from tests.spaces_support import delete_spaces_of

NAMES: Final = ("alice", "bob", "carol", "dave", "erin", "frank")
DENIED: Final = "42501"  # insufficient_privilege: a missing grant or a failed policy check
CHECK: Final = "23514"
UNIQUE: Final = "23505"


class World:
    def __init__(self) -> None:
        self.people: dict[str, uuid.UUID] = {}
        self.spaces: dict[str, uuid.UUID] = {}
        self.invitations: dict[str, uuid.UUID] = {}
        self.emails = {name: unique_email(name) for name in NAMES}


def _seed(connection: Connection, world: World) -> None:
    def run(sql: str, **values: Any) -> None:
        connection.execute(text(sql), values)

    for name in NAMES:
        world.people[name] = insert_account(
            connection, email=world.emails[name], verified=name != "frank", password=None
        )
        run("INSERT INTO app.profiles (id, display_name) VALUES (:id, :n)",
            id=world.people[name], n=name)  # fmt: skip
    for label, kind, creator in (
        ("alice_personal", "personal", "alice"),
        ("dave_personal", "personal", "dave"),
        ("alice_family", "family", "alice"),
        ("dave_family", "family", "dave"),
    ):
        world.spaces[label] = uuid.uuid4()
        family = kind == "family"
        run(
            "INSERT INTO app.spaces (id, type, name, primary_currency, created_by,"
            " client_request_id, client_request_hash)"
            " VALUES (:id, :kind, :label, 'EUR', :by, :key, :hash)",
            id=world.spaces[label], kind=kind, label=label, by=world.people[creator],
            key=uuid.uuid4() if family else None, hash=b"h" * 32 if family else None,
        )  # fmt: skip
        run("INSERT INTO app.space_members (space_id, profile_id, role) VALUES (:s, :p, 'owner')",
            s=world.spaces[label], p=world.people[creator])  # fmt: skip
        run(
            "INSERT INTO app.audit_log (id, space_id, entity_type, entity_id, action, actor_type)"
            " VALUES (gen_random_uuid(), :s, 'space', :s, 'create', 'system')",
            s=world.spaces[label],
        )
    family_id = world.spaces["alice_family"]
    run("INSERT INTO app.space_members (space_id, profile_id, role) VALUES (:s, :p, 'member')",
        s=family_id, p=world.people["bob"])  # fmt: skip
    run("INSERT INTO app.space_members (space_id, profile_id, role, status, ended_at)"
        " VALUES (:s, :p, 'member', 'removed', now())",
        s=family_id, p=world.people["carol"])  # fmt: skip
    for name, status in (("carol", "accepted"), ("erin", "pending"), ("frank", "pending")):
        world.invitations[name] = uuid.uuid4()
        accepted = status == "accepted"
        run(
            "INSERT INTO app.invitations (id, space_id, invited_email, token_hash, invited_by,"
            " status, created_at, expires_at, responded_at, accepted_profile_id,"
            " client_request_id, client_request_hash)"
            " VALUES (:id, :s, :email, :hash, :by, :status, now() - interval '1 day',"
            " now() + interval '6 days', CASE WHEN :accepted THEN now() - interval '1 hour' END,"
            " :profile, gen_random_uuid(), :hash)",
            id=world.invitations[name], s=family_id, email=world.emails[name],
            hash=uuid.uuid4().bytes * 2, by=world.people["alice"], status=status,
            accepted=accepted, profile=world.people[name] if accepted else None,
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

    def ids(self, sql: str, **values: Any) -> set[Any]:
        return {row[0] for row in self.rows(sql, **values)}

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

VISIBLE_SPACES: Final[dict[str, set[str]]] = {
    "alice": {"alice_personal", "alice_family"},
    "bob": {"alice_family"},
    "carol": set(),
    "dave": {"dave_personal", "dave_family"},
    "erin": set(),
    "frank": set(),
}


@pytest.mark.parametrize("name", NAMES)
def test_an_unscoped_query_returns_only_the_callers_spaces(
    runtime_engine: Engine, world: World, name: str
) -> None:
    expected = {world.spaces[label] for label in VISIBLE_SPACES[name]}
    with acting(runtime_engine, world.people[name]) as user:
        assert user.ids("SELECT id FROM app.spaces") == expected
        assert user.ids("SELECT id FROM app.profiles") == {world.people[name]}
        others = user.ids(
            "SELECT space_id FROM app.space_members WHERE profile_id <> :me", me=world.people[name]
        )
        assert others <= expected
        # Every space, tried one by one through the helpers.
        for label, space_id in world.spaces.items():
            visible = label in VISIBLE_SPACES[name]
            ((active, role),) = user.rows(
                "SELECT app.is_active_member(:s), app.member_role(:s)", s=space_id
            )
            assert active is visible
            assert (role is not None) is visible
            members = user.rows("SELECT * FROM app.list_space_members(:s)", s=space_id)
            assert bool(members) is visible


def test_membership_rows_seen_by_member_former_member_and_outsider(
    runtime_engine: Engine, world: World
) -> None:
    family = world.spaces["alice_family"]
    query = "SELECT profile_id FROM app.space_members WHERE space_id = :s"
    everyone = {world.people[name] for name in ("alice", "bob", "carol")}
    for name, expected in (
        ("alice", everyone),
        ("bob", everyone),
        ("carol", {world.people["carol"]}),  # only her own ended membership
        ("dave", set()),
        ("erin", set()),
    ):
        with acting(runtime_engine, world.people[name]) as user:
            assert user.ids(query, s=family) == expected, name
    with acting(runtime_engine, world.people["bob"]) as bob:
        active = bob.ids("SELECT profile_id FROM app.list_space_members(:s)", s=family)
    assert active == {world.people["alice"], world.people["bob"]}


def test_invitations_are_visible_to_the_owner_and_the_verified_invitee_only(
    runtime_engine: Engine, world: World
) -> None:
    sent = world.invitations
    for name, expected in (
        ("alice", set(sent.values())),
        ("bob", set()),
        ("carol", {sent["carol"]}),
        ("dave", set()),
        ("erin", {sent["erin"]}),
        ("frank", set()),  # the address matches but was never verified
    ):
        with acting(runtime_engine, world.people[name]) as user:
            assert user.ids("SELECT id FROM app.invitations") == expected, name
            previews = {
                label
                for label, invitation_id in sent.items()
                if user.rows("SELECT * FROM app.invitation_preview(:i)", i=invitation_id)
            }
            assert previews == ({name} if name in ("carol", "erin") else set()), name


@pytest.mark.parametrize("identity", [None, uuid.UUID(int=1)])
def test_without_a_known_identity_nothing_is_visible(
    runtime_engine: Engine, world: World, identity: uuid.UUID | None
) -> None:
    with acting(runtime_engine, identity) as nobody:
        for table in ("profiles", "spaces", "space_members", "invitations"):
            assert nobody.rows(f"SELECT 1 FROM app.{table}") == [], table  # noqa: S608


def test_nobody_can_read_the_audit_log_directly(runtime_engine: Engine, world: World) -> None:
    with acting(runtime_engine, world.people["alice"]) as alice:
        alice.refused(DENIED, "SELECT id FROM app.audit_log")


# ------------------------------------------------------------------- what can be written


@pytest.mark.parametrize("name", ["bob", "carol", "dave", "erin", "frank"])
def test_nobody_can_add_themselves_or_others_to_a_space(
    runtime_engine: Engine, world: World, name: str
) -> None:
    """Including Carol, whose old invitation is accepted, and Erin, whose is pending."""
    insert = "INSERT INTO app.space_members (space_id, profile_id, role) VALUES (:s, :p, :r)"
    me = world.people[name]
    with acting(runtime_engine, me) as user:
        for label in ("alice_personal", "alice_family"):
            for role in ("owner", "member"):
                user.refused(DENIED, insert, s=world.spaces[label], p=me, r=role)
                user.refused(DENIED, insert, s=world.spaces[label], p=uuid.uuid4(), r=role)
    # The Owner cannot add people without an invitation either.
    with acting(runtime_engine, world.people["alice"]) as alice:
        alice.refused(DENIED, insert, s=world.spaces["alice_family"], p=me, r="member")


def test_a_former_member_cannot_reactivate_the_membership(
    runtime_engine: Engine, world: World
) -> None:
    with acting(runtime_engine, world.people["carol"]) as carol:
        carol.refused(
            DENIED,
            "UPDATE app.space_members SET status = 'active', ended_at = NULL"
            " WHERE profile_id = app.current_user_id()",
        )


def test_no_member_can_change_an_active_membership_or_any_role(
    runtime_engine: Engine, world: World
) -> None:
    for name in ("alice", "bob"):
        with acting(runtime_engine, world.people[name]) as user:
            assert user.count("UPDATE app.space_members SET ended_by = NULL") == 0
            user.refused(DENIED, "UPDATE app.space_members SET role = 'owner'")
            user.refused(DENIED, "UPDATE app.space_members SET profile_id = :p", p=uuid.uuid4())


def test_updates_never_reach_another_persons_rows(runtime_engine: Engine, world: World) -> None:
    with acting(runtime_engine, world.people["dave"]) as dave:
        assert dave.ids(
            "UPDATE app.profiles SET display_name = 'x' RETURNING id"
        ) == {world.people["dave"]}  # fmt: skip
        assert dave.count("UPDATE app.invitations SET status = 'revoked'") == 0
        assert dave.ids(
            "UPDATE app.spaces SET name = 'x', updated_by = app.current_user_id() RETURNING id"
        ) == {world.spaces["dave_personal"], world.spaces["dave_family"]}
    with acting(runtime_engine, world.people["bob"]) as bob:
        assert bob.count("UPDATE app.invitations SET status = 'revoked'") == 0


_RENAME: Final = "UPDATE app.spaces SET name = 'x', updated_by = :by WHERE id = :s"
_CURRENCY: Final = "UPDATE app.spaces SET primary_currency = 'SEK', updated_by = :by WHERE id = :s"


@pytest.mark.parametrize("statement", [_RENAME, _CURRENCY])
def test_only_the_owner_can_change_a_space(
    runtime_engine: Engine, world: World, statement: str
) -> None:
    family, alice_id = world.spaces["alice_family"], world.people["alice"]
    targets = (family, world.spaces["alice_personal"])
    for name in ("bob", "carol", "dave", "erin", "frank"):
        with acting(runtime_engine, world.people[name]) as user:
            for space_id in targets:
                assert user.count(statement, s=space_id, by=world.people[name]) == 0, name
    with acting(runtime_engine, alice_id) as alice:
        for space_id in targets:
            assert alice.count(statement, s=space_id, by=alice_id) == 1
        alice.refused(DENIED, statement, s=family, by=world.people["bob"])  # someone else's name
        for column in ("currency_locked_at = now()", "archived_at = now()", "type = 'personal'"):
            alice.refused(DENIED, f"UPDATE app.spaces SET {column} WHERE id = :s", s=family)  # noqa: S608


def test_a_locked_currency_never_changes_for_anyone(
    runtime_engine: Engine, owner_engine: Engine, world: World
) -> None:
    """Locking is committed on Dave's family space, which no other test needs unlocked."""
    space_id, dave_id = world.spaces["dave_family"], world.people["dave"]
    with owner_engine.begin() as connection:
        connection.execute(
            text("UPDATE app.spaces SET currency_locked_at = now() WHERE id = :s"), {"s": space_id}
        )
    with acting(runtime_engine, dave_id) as dave:
        dave.refused(CHECK, _CURRENCY, s=space_id, by=dave_id)
        assert dave.count(_RENAME, s=space_id, by=dave_id) == 1  # the name stays editable
        other = world.spaces["dave_personal"]
        assert dave.count(_CURRENCY, s=other, by=dave_id) == 1  # the lock is per space
    with acting(owner_engine, None) as owner:
        owner.refused(CHECK, _CURRENCY, s=space_id, by=dave_id)
        for value in ("NULL", "now() + interval '1 day'"):
            owner.refused(
                CHECK,
                f"UPDATE app.spaces SET currency_locked_at = {value} WHERE id = :s",  # noqa: S608
                s=space_id,
            )


def test_an_archived_space_cannot_be_changed(
    runtime_engine: Engine, owner_engine: Engine, world: World
) -> None:
    space_id, alice_id = world.spaces["alice_family"], world.people["alice"]
    archive = text("UPDATE app.spaces SET archived_at = :at, archived_by = :by WHERE id = :s")
    with owner_engine.begin() as connection:
        now = connection.execute(text("SELECT now()")).scalar_one()
        connection.execute(archive, {"at": now, "by": alice_id, "s": space_id})
    try:
        with acting(runtime_engine, alice_id) as alice:
            assert alice.count(_RENAME, s=space_id, by=alice_id) == 0
    finally:
        with owner_engine.begin() as connection:
            connection.execute(archive, {"at": None, "by": None, "s": space_id})


def test_no_table_allows_delete_and_profiles_cannot_be_inserted(
    runtime_engine: Engine, world: World
) -> None:
    with acting(runtime_engine, world.people["alice"]) as alice:
        for table in ("profiles", "spaces", "space_members", "invitations", "audit_log"):
            alice.refused(DENIED, f"DELETE FROM app.{table}")  # noqa: S608
            alice.refused(DENIED, f"TRUNCATE app.{table}")
        alice.refused(DENIED, "INSERT INTO app.profiles (id) VALUES (gen_random_uuid())")


def test_a_space_cannot_be_created_in_someone_elses_name(
    runtime_engine: Engine, world: World
) -> None:
    with acting(runtime_engine, world.people["dave"]) as dave:
        dave.refused(
            DENIED,
            "INSERT INTO app.spaces (id, type, name, primary_currency, created_by,"
            " client_request_id, client_request_hash)"
            " VALUES (gen_random_uuid(), 'family', 'x', 'EUR', :by, gen_random_uuid(), :h)",
            by=world.people["alice"],
            h=b"h" * 32,
        )


_INVITE: Final = (
    "INSERT INTO app.invitations (id, space_id, invited_email, token_hash, invited_by,"
    " expires_at, client_request_id, client_request_hash) VALUES (gen_random_uuid(), :s,"
    " 'new@example.com', :h, :by, now() + interval '7 days', gen_random_uuid(), :h)"
)


def test_only_the_owner_can_invite_and_only_to_a_family_space(
    runtime_engine: Engine, world: World
) -> None:
    family, token_hash = world.spaces["alice_family"], uuid.uuid4().bytes * 2
    alice_id = world.people["alice"]
    for name in ("bob", "carol", "dave", "erin"):
        with acting(runtime_engine, world.people[name]) as user:
            user.refused(DENIED, _INVITE, s=family, h=token_hash, by=world.people[name])
            user.refused(DENIED, _INVITE, s=family, h=token_hash, by=alice_id)
    with acting(runtime_engine, alice_id) as alice:
        alice.refused(CHECK, _INVITE, s=world.spaces["alice_personal"], h=token_hash, by=alice_id)
        assert alice.count(_INVITE, s=family, h=token_hash, by=alice_id) == 1


_ANSWER: Final = (
    "UPDATE app.invitations SET status = :status, responded_at = now(), accepted_profile_id = :p"
    " WHERE id = :i"
)


def test_only_the_invitee_can_answer_and_joining_needs_that_answer(
    runtime_engine: Engine, world: World
) -> None:
    family, invitation = world.spaces["alice_family"], world.invitations["erin"]
    erin_id = world.people["erin"]
    # The Owner may revoke, never accept for someone.
    with acting(runtime_engine, world.people["alice"]) as alice:
        alice.refused(DENIED, _ANSWER, status="accepted", p=erin_id, i=invitation)
        alice.refused(DENIED, _ANSWER, status="declined", p=None, i=invitation)
    with acting(runtime_engine, world.people["frank"]) as frank:
        for target in (invitation, world.invitations["frank"]):
            assert frank.count(_ANSWER, status="accepted", p=world.people["frank"], i=target) == 0
    with acting(runtime_engine, erin_id) as erin:
        erin.refused(DENIED, _ANSWER, status="accepted", p=world.people["dave"], i=invitation)
        erin.refused(DENIED, "UPDATE app.invitations SET status = 'revoked' WHERE id = :i",
                     i=invitation)  # fmt: skip
        join = "INSERT INTO app.space_members (space_id, profile_id, role) VALUES (:s, :p, :r)"
        assert erin.count(_ANSWER, status="accepted", p=erin_id, i=invitation) == 1
        erin.refused(DENIED, join, s=family, p=erin_id, r="owner")
        assert erin.count(join, s=family, p=erin_id, r="member") == 1
        assert erin.ids("SELECT id FROM app.spaces") == {family}


def test_an_expired_invitation_cannot_be_accepted(
    runtime_engine: Engine, owner_engine: Engine, world: World
) -> None:
    move = (
        "UPDATE app.invitations SET created_at = now() - interval '9 days',"
        " expires_at = now() + make_interval(days => :days) WHERE id = :i"
    )
    invitation = world.invitations["erin"]
    with owner_engine.begin() as connection:
        connection.execute(text(move), {"i": invitation, "days": -1})
    try:
        with acting(runtime_engine, world.people["erin"]) as erin:
            erin.refused(DENIED, _ANSWER, status="accepted", p=world.people["erin"], i=invitation)
    finally:
        with owner_engine.begin() as connection:
            connection.execute(text(move), {"i": invitation, "days": 6})


def test_audit_rows_cannot_be_forged(runtime_engine: Engine, world: World) -> None:
    insert = (
        "INSERT INTO app.audit_log (id, space_id, entity_type, entity_id, action, actor_type,"
        " actor_profile_id) VALUES (gen_random_uuid(), :s, 'space', :s, 'create', 'user', :by)"
    )
    family = world.spaces["alice_family"]
    for name in ("carol_other", "dave"):
        person = world.people[name.split("_")[0]]
        space_id = world.spaces["alice_personal"] if name == "carol_other" else family
        with acting(runtime_engine, person) as user:
            user.refused(DENIED, insert, s=space_id, by=person)
    with acting(runtime_engine, world.people["bob"]) as bob:
        bob.refused(DENIED, insert, s=family, by=world.people["alice"])  # someone else's name
        assert bob.count(insert, s=family, by=world.people["bob"]) == 1
        bob.refused(DENIED, "UPDATE app.audit_log SET action = 'x'")


# ------------------------------------------------------------------- invariants


def test_a_space_needs_its_owner_and_a_personal_space_only_one(
    runtime_engine: Engine, world: World
) -> None:
    insert = (
        "INSERT INTO app.spaces (id, type, name, primary_currency, created_by)"
        " VALUES (:id, 'personal', 'Personal', 'EUR', :by)"
    )
    bob_id, space_id = world.people["bob"], uuid.uuid4()
    with acting(runtime_engine, bob_id) as bob:
        bob.count(insert, id=space_id, by=bob_id)
        bob.refused(CHECK, "SET CONSTRAINTS ALL IMMEDIATE")  # the check a commit would run
        bob.refused(UNIQUE, insert, id=uuid.uuid4(), by=bob_id)
        bob.count(
            "INSERT INTO app.space_members (space_id, profile_id, role) VALUES (:s, :p, 'owner')",
            s=space_id,
            p=bob_id,
        )
        bob.count("SET CONSTRAINTS ALL IMMEDIATE")


@pytest.mark.parametrize(
    ("statement", "space", "sqlstate"),
    [
        (
            "INSERT INTO app.space_members (space_id, profile_id, role) VALUES (:s, :p, 'member')",
            "alice_personal",
            CHECK,
        ),
        (
            "INSERT INTO app.space_members (space_id, profile_id, role) VALUES (:s, :p, 'owner')",
            "alice_family",
            UNIQUE,
        ),
        (
            "UPDATE app.space_members SET role = 'member' WHERE space_id = :s"
            " AND role = 'owner' AND CAST(:p AS uuid) IS NOT NULL",
            "alice_family",
            CHECK,
        ),
    ],
)
def test_membership_invariants_hold_even_for_the_schema_owner(
    owner_engine: Engine, world: World, statement: str, space: str, sqlstate: str
) -> None:
    with acting(owner_engine, None) as owner:
        owner.connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        owner.refused(sqlstate, statement, s=world.spaces[space], p=world.people["dave"])


def test_these_tests_cover_every_app_table(owner_engine: Engine) -> None:
    """A new table must be added to the isolation tests (and to this list). A financial table
    must also set ``app.spaces.currency_locked_at`` with the space's first financial record.
    ``wallets`` is covered by ``test_wallet_isolation.py``, which needs spaces whose currency
    is locked; ``categories``, ``transactions`` and ``transaction_receipts`` by
    ``test_finance_isolation.py``."""
    with owner_engine.connect() as connection:
        tables = connection.execute(
            text(
                "SELECT c.relname FROM pg_catalog.pg_class AS c"
                " WHERE c.relnamespace = 'app'::regnamespace AND c.relkind IN ('r', 'p')"
            )
        ).scalars()
        assert set(tables) == {
            "profiles",
            "spaces",
            "space_members",
            "invitations",
            "audit_log",
            "wallets",
            "categories",
            "transactions",
            "transaction_receipts",
        }
