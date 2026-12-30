"""T3 B1: the app_auth schema, its exact grants, and its atomicity guarantees.

Catalog checks run as pebble_owner. Behaviour checks log in as the REAL runtime role
through PgBouncer, exactly as the application will. Tests that need committed rows (the
concurrency tests) create accounts with random ``@example.com`` addresses and delete them
afterwards; ON DELETE CASCADE removes their credentials, sessions, tokens and outbox rows.
Rate-limit tests use a random HMAC key per test, so their rows never collide, and delete
them afterwards. No schema object is created or changed here.
"""

from __future__ import annotations

import secrets
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import Connection, Engine, String, bindparam, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

from app.auth import rate_limit
from app.auth.crypto import derive_email_token, new_seed, subject_digest, token_digest

RUNTIME = "pebble_backend"
OWNER = "pebble_owner"
DUMMY_HASH = "$argon2id$v=19$m=19456,t=2,p=1$c2FsdHNhbHRzYWx0c2FsdA$" + "A" * 43

# Independent of the migration module on purpose: this is the approved grant set.
EXPECTED_TABLE_GRANTS = {
    "accounts": {"SELECT", "INSERT", "DELETE"},
    "password_credentials": {"SELECT", "INSERT"},
    "sessions": {"SELECT", "INSERT", "DELETE"},
    "account_tokens": {"SELECT", "INSERT", "DELETE"},
    "rate_limits": {"SELECT", "INSERT", "DELETE"},
    "email_outbox": {"SELECT", "INSERT", "DELETE"},
    # Revision 3d86e34029a5 (durable request intake, D1 to D4).
    "auth_requests": {"SELECT", "INSERT", "DELETE"},
}
EXPECTED_UPDATE_COLUMNS = {
    "accounts": {"status", "email_verified_at", "updated_at"},
    "password_credentials": {"password_hash", "version", "changed_at"},
    "sessions": {"last_seen_at", "idle_expires_at", "revoked_at", "revoked_reason"},
    "account_tokens": {"consumed_at", "superseded_at"},
    "rate_limits": {"count"},
    "email_outbox": {
        "status",
        "attempts",
        "next_attempt_at",
        "lease_until",
        "last_error_class",
        "sent_at",
    },
    # Claims, leases and retries only: never the address.
    "auth_requests": {"attempts", "next_attempt_at", "last_error_class"},
}
EXPECTED_COLUMNS = {
    "accounts": {
        "id": "uuid",
        "email": "citext",
        "status": "text",
        "email_verified_at": "timestamptz",
        "created_at": "timestamptz",
        "updated_at": "timestamptz",
    },
    "password_credentials": {
        "account_id": "uuid",
        "password_hash": "text",
        "version": "int4",
        "changed_at": "timestamptz",
    },
    "sessions": {
        "id": "uuid",
        "token_hash": "bytea",
        "account_id": "uuid",
        "client_type": "text",
        "created_at": "timestamptz",
        "last_seen_at": "timestamptz",
        "idle_expires_at": "timestamptz",
        "absolute_expires_at": "timestamptz",
        "revoked_at": "timestamptz",
        "revoked_reason": "text",
    },
    "account_tokens": {
        "id": "uuid",
        "account_id": "uuid",
        "purpose": "text",
        "seed": "bytea",
        "token_hash": "bytea",
        "created_at": "timestamptz",
        "expires_at": "timestamptz",
        "consumed_at": "timestamptz",
        "superseded_at": "timestamptz",
    },
    "rate_limits": {
        "action": "text",
        "subject_kind": "text",
        "subject_hmac": "bytea",
        "window_seconds": "int4",
        "window_start": "timestamptz",
        "count": "int4",
        "expires_at": "timestamptz",
    },
    "email_outbox": {
        "id": "uuid",
        "account_id": "uuid",
        "template": "text",
        "token_id": "uuid",
        "status": "text",
        "attempts": "int4",
        "next_attempt_at": "timestamptz",
        "lease_until": "timestamptz",
        "last_error_class": "text",
        "created_at": "timestamptz",
        "sent_at": "timestamptz",
    },
    "auth_requests": {
        "id": "uuid",
        "kind": "text",
        "email": "citext",
        "attempts": "int4",
        "next_attempt_at": "timestamptz",
        "last_error_class": "text",
        "created_at": "timestamptz",
        "expires_at": "timestamptz",
    },
}

CONSUME = text(
    "UPDATE app_auth.account_tokens SET consumed_at = pg_catalog.now()"
    " WHERE token_hash = :token_hash AND purpose = :purpose"
    " AND consumed_at IS NULL AND superseded_at IS NULL AND expires_at > pg_catalog.now()"
    " RETURNING account_id"
)


# --------------------------------------------------------------------------- helpers


def _email() -> str:
    return f"t3-b1-{uuid.uuid4().hex}@example.com"


def _insert_account(conn: Connection, email: str | None = None) -> uuid.UUID:
    account_id = uuid.uuid4()
    conn.execute(
        text("INSERT INTO app_auth.accounts (id, email) VALUES (:id, :email)"),
        {"id": account_id, "email": email or _email()},
    )
    return account_id


def _insert_token(
    conn: Connection,
    account_id: uuid.UUID,
    purpose: str = "password_reset",
    *,
    key: bytes = b"k" * 32,
    expires: str = "30 minutes",
    supersede: bool = False,
) -> str:
    """Issue a token the way B3 will: supersede the live one, insert the new one."""
    if supersede:
        conn.execute(
            text(
                "UPDATE app_auth.account_tokens SET superseded_at = pg_catalog.now()"
                " WHERE account_id = :account_id AND purpose = :purpose"
                " AND consumed_at IS NULL AND superseded_at IS NULL"
            ),
            {"account_id": account_id, "purpose": purpose},
        )
    seed = new_seed()
    token = derive_email_token(key, purpose, seed)  # type: ignore[arg-type]
    conn.execute(
        text(
            "INSERT INTO app_auth.account_tokens"
            " (id, account_id, purpose, seed, token_hash, expires_at)"
            " VALUES (:id, :account_id, :purpose, :seed, :token_hash,"
            " pg_catalog.now() + CAST(:expires AS interval))"
        ),
        {
            "id": uuid.uuid4(),
            "account_id": account_id,
            "purpose": purpose,
            "seed": seed,
            "token_hash": token_digest(token),
            "expires": expires,
        },
    )
    return token


@pytest.fixture
def accounts(owner_engine: Engine) -> Iterator[list[uuid.UUID]]:
    """Accounts committed by a test; deleted (with everything that cascades) afterwards."""
    created: list[uuid.UUID] = []
    yield created
    if created:
        with owner_engine.begin() as conn:
            conn.execute(
                text("DELETE FROM app_auth.accounts WHERE id = ANY(:ids)"), {"ids": created}
            )


@pytest.fixture
def rate_key(owner_engine: Engine) -> Iterator[bytes]:
    key = secrets.token_bytes(32)
    yield key
    with owner_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM app_auth.rate_limits WHERE subject_hmac = ANY(:subjects)"),
            {"subjects": _subjects_seen.pop(key, [])},
        )


_subjects_seen: dict[bytes, list[bytes]] = {}


def _track(key: bytes, kind: str, value: str) -> None:
    _subjects_seen.setdefault(key, []).append(subject_digest(key, kind, value))  # type: ignore[arg-type]


def _wait_for_lock_wait(owner_engine: Engine, timeout: float = 2.5) -> None:
    """Block until some backend waits for a lock (pg_locks is readable by every role)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with owner_engine.connect() as conn:
            waiting = conn.execute(
                text("SELECT count(*) FROM pg_catalog.pg_locks WHERE NOT granted")
            ).scalar_one()
        if waiting:
            return
        time.sleep(0.02)
    raise AssertionError("the second transaction never waited for the first one's lock")


def _in_thread(work: Callable[[], object]) -> tuple[threading.Thread, list[object]]:
    outcome: list[object] = []

    def run() -> None:
        try:
            outcome.append(work())
        except Exception as error:  # reported to the test thread
            outcome.append(error)

    thread = threading.Thread(target=run)
    thread.start()
    return thread, outcome


# ------------------------------------------------------------------------- catalog


def test_exactly_the_approved_tables_owned_by_pebble_owner_without_rls(
    owner_engine: Engine,
) -> None:
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.relname, c.relkind, pg_catalog.pg_get_userbyid(c.relowner),"
                " c.relrowsecurity, c.relforcerowsecurity"
                " FROM pg_catalog.pg_class AS c"
                " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
                " WHERE n.nspname = 'app_auth' AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')"
            )
        ).all()
    assert {row[0]: tuple(row[1:]) for row in rows} == dict.fromkeys(
        EXPECTED_TABLE_GRANTS, ("r", OWNER, False, False)
    )


def test_every_app_auth_object_is_owned_by_pebble_owner(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        owners = (
            conn.execute(
                text(
                    "SELECT DISTINCT pg_catalog.pg_get_userbyid(c.relowner)"
                    " FROM pg_catalog.pg_class AS c"
                    " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
                    " WHERE n.nspname = 'app_auth'"
                )
            )
            .scalars()
            .all()
        )
        functions = conn.execute(
            text(
                "SELECT count(*) FROM pg_catalog.pg_proc AS p"
                " JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace"
                " WHERE n.nspname = 'app_auth'"
            )
        ).scalar_one()
    assert owners == [OWNER]
    assert functions == 0


def test_exact_columns_and_types(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.relname, a.attname, t.typname FROM pg_catalog.pg_attribute AS a"
                " JOIN pg_catalog.pg_class AS c ON c.oid = a.attrelid"
                " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
                " JOIN pg_catalog.pg_type AS t ON t.oid = a.atttypid"
                " WHERE n.nspname = 'app_auth' AND c.relkind = 'r'"
                " AND a.attnum > 0 AND NOT a.attisdropped"
            )
        ).all()
    found: dict[str, dict[str, str]] = {}
    for table, column, type_name in rows:
        found.setdefault(table, {})[column] = type_name
    assert found == EXPECTED_COLUMNS


def test_no_column_can_hold_a_raw_token_password_or_ip(owner_engine: Engine) -> None:
    forbidden = ("token", "password", "secret", "ip", "csrf", "user_agent", "body", "recipient")
    for table, columns in EXPECTED_COLUMNS.items():
        for column in columns:
            allowed = column in {"token_hash", "token_id", "password_hash"}
            assert allowed or not any(
                word == column or column.startswith(f"{word}_") for word in forbidden
            ), (table, column)
    # Every digest column is exactly 32 bytes, enforced by a CHECK constraint.
    with owner_engine.connect() as conn:
        checks = (
            conn.execute(
                text(
                    "SELECT pg_catalog.pg_get_constraintdef(oid) FROM pg_catalog.pg_constraint"
                    " WHERE contype = 'c' AND connamespace = 'app_auth'::regnamespace"
                )
            )
            .scalars()
            .all()
        )
    for column in ("token_hash", "subject_hmac", "seed"):
        assert any(f"octet_length({column}) = 32" in check for check in checks), column


def test_auth_requests_constraints_and_indexes_are_exactly_the_approved_set(
    owner_engine: Engine,
) -> None:
    """Revisions 3d86e34029a5 and 7c1f0b9a52de (which removed the password hash and its two
    checks), pinned independently of the migration modules."""
    with owner_engine.connect() as conn:
        constraints = {
            name: kind
            for name, kind in conn.execute(
                text(
                    "SELECT conname, contype::text FROM pg_catalog.pg_constraint"
                    " WHERE conrelid = 'app_auth.auth_requests'::regclass AND contype <> 'n'"
                )
            ).tuples()
        }
        indexes = {
            name: (method, unique, whole, tuple(index_columns))
            for name, method, unique, whole, index_columns in conn.execute(
                text(
                    "SELECT c.relname, am.amname, i.indisunique, i.indpred IS NULL,"
                    " array_agg(a.attname::text ORDER BY k.n)"
                    " FROM pg_catalog.pg_index AS i"
                    " JOIN pg_catalog.pg_class AS c ON c.oid = i.indexrelid"
                    " JOIN pg_catalog.pg_am AS am ON am.oid = c.relam"
                    " CROSS JOIN LATERAL pg_catalog.unnest(i.indkey::int2[])"
                    " WITH ORDINALITY AS k(attnum, n)"
                    " JOIN pg_catalog.pg_attribute AS a"
                    " ON a.attrelid = i.indrelid AND a.attnum = k.attnum"
                    " WHERE i.indrelid = 'app_auth.auth_requests'::regclass"
                    " GROUP BY c.relname, am.amname, i.indisunique, i.indpred IS NULL"
                )
            ).tuples()
        }
        defaults = {
            column: expression
            for column, expression in conn.execute(
                text(
                    "SELECT a.attname, pg_catalog.pg_get_expr(d.adbin, d.adrelid)"
                    " FROM pg_catalog.pg_attrdef AS d JOIN pg_catalog.pg_attribute AS a"
                    " ON a.attrelid = d.adrelid AND a.attnum = d.adnum"
                    " WHERE d.adrelid = 'app_auth.auth_requests'::regclass"
                )
            ).tuples()
        }
        not_null = set(
            conn.execute(
                text(
                    "SELECT attname FROM pg_catalog.pg_attribute"
                    " WHERE attrelid = 'app_auth.auth_requests'::regclass"
                    " AND attnum > 0 AND NOT attisdropped AND attnotnull"
                )
            ).scalars()
        )
    assert constraints == {
        "auth_requests_pkey": "p",
        "auth_requests_kind_check": "c",
        "auth_requests_email_check": "c",
        "auth_requests_attempts_check": "c",
        "auth_requests_expiry_check": "c",
        "auth_requests_error_class_check": "c",
    }
    assert indexes == {
        "auth_requests_pkey": ("btree", True, True, ("id",)),
        "auth_requests_due_idx": ("btree", False, True, ("next_attempt_at", "id")),
        "auth_requests_expires_idx": ("btree", False, True, ("expires_at",)),
    }
    assert defaults == {"attempts": "0", "next_attempt_at": "now()", "created_at": "now()"}
    # Only the last error class may be NULL.
    assert not_null == {
        "id",
        "kind",
        "email",
        "attempts",
        "next_attempt_at",
        "created_at",
        "expires_at",
    }


def test_runtime_table_privileges_are_exactly_the_approved_set(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.relname,"
                " CASE WHEN a.grantee = 0 THEN 'PUBLIC'"
                " ELSE pg_catalog.pg_get_userbyid(a.grantee) END, a.privilege_type"
                " FROM pg_catalog.pg_class AS c"
                " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
                " CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) AS a"
                " WHERE n.nspname = 'app_auth' AND a.grantee <> c.relowner"
            )
        ).all()
    found: dict[str, set[str]] = {}
    for table, grantee, privilege in rows:
        assert grantee == RUNTIME, (table, grantee, privilege)
        found.setdefault(table, set()).add(privilege)
    assert found == EXPECTED_TABLE_GRANTS


def test_runtime_column_privileges_are_exactly_the_approved_update_columns(
    owner_engine: Engine,
) -> None:
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.relname, att.attname,"
                " CASE WHEN a.grantee = 0 THEN 'PUBLIC'"
                " ELSE pg_catalog.pg_get_userbyid(a.grantee) END, a.privilege_type"
                " FROM pg_catalog.pg_attribute AS att"
                " JOIN pg_catalog.pg_class AS c ON c.oid = att.attrelid"
                " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
                " CROSS JOIN LATERAL pg_catalog.aclexplode(att.attacl) AS a"
                " WHERE n.nspname = 'app_auth' AND a.grantee <> c.relowner"
            )
        ).all()
    found: dict[str, set[str]] = {}
    for table, column, grantee, privilege in rows:
        assert (grantee, privilege) == (RUNTIME, "UPDATE"), (table, column, grantee, privilege)
        found.setdefault(table, set()).add(column)
    assert found == EXPECTED_UPDATE_COLUMNS


@pytest.mark.parametrize("table", sorted(EXPECTED_TABLE_GRANTS))
def test_public_and_runtime_have_nothing_else(owner_engine: Engine, table: str) -> None:
    qualified = f"app_auth.{table}"
    with owner_engine.connect() as conn:
        for privilege in ("TRUNCATE", "REFERENCES", "TRIGGER", "MAINTAIN"):
            assert not conn.execute(
                text("SELECT pg_catalog.has_table_privilege(:role, :t, :p)"),
                {"role": RUNTIME, "t": qualified, "p": privilege},
            ).scalar_one(), privilege
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            public = conn.execute(
                text(
                    "SELECT EXISTS (SELECT FROM pg_catalog.aclexplode("
                    " (SELECT relacl FROM pg_catalog.pg_class WHERE oid = CAST(:t AS regclass))"
                    ") AS a WHERE a.grantee = 0 AND a.privilege_type = :p)"
                ),
                {"t": qualified, "p": privilege},
            ).scalar_one()
            assert public is False, privilege


def test_nothing_outside_app_auth_references_app_auth(owner_engine: Engine) -> None:
    """Correction D: no cascade from app_auth can ever reach app (profiles, audit, finance)."""
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.conrelid::regclass::text, c.confrelid::regclass::text,"
                " c.confdeltype FROM pg_catalog.pg_constraint AS c"
                " WHERE c.contype = 'f' AND (c.confrelid::regclass::text LIKE 'app_auth.%'"
                " OR c.conrelid::regclass::text LIKE 'app_auth.%')"
            )
        ).all()
    for referencing, referenced, _action in rows:
        assert referencing.startswith("app_auth.") and referenced.startswith("app_auth."), (
            referencing,
            referenced,
        )
    assert {(r[0], r[1], r[2]) for r in rows} == {
        ("app_auth.password_credentials", "app_auth.accounts", "c"),
        ("app_auth.sessions", "app_auth.accounts", "c"),
        ("app_auth.account_tokens", "app_auth.accounts", "c"),
        ("app_auth.email_outbox", "app_auth.accounts", "c"),
        ("app_auth.email_outbox", "app_auth.account_tokens", "c"),
    }


# --------------------------------------------------------- privileges, as the runtime


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE app_auth.accounts SET email = 'x@example.com' WHERE false",
        "UPDATE app_auth.accounts SET id = gen_random_uuid() WHERE false",
        "UPDATE app_auth.sessions SET token_hash = '\\x00' WHERE false",
        "UPDATE app_auth.sessions SET account_id = gen_random_uuid() WHERE false",
        "UPDATE app_auth.account_tokens SET token_hash = '\\x00' WHERE false",
        "UPDATE app_auth.account_tokens SET expires_at = now() WHERE false",
        "UPDATE app_auth.password_credentials SET account_id = gen_random_uuid() WHERE false",
        "DELETE FROM app_auth.password_credentials WHERE false",
        "UPDATE app_auth.email_outbox SET template = 'verify_email' WHERE false",
        "UPDATE app_auth.auth_requests SET id = gen_random_uuid() WHERE false",
        "UPDATE app_auth.auth_requests SET kind = 'registration' WHERE false",
        "UPDATE app_auth.auth_requests SET created_at = now() WHERE false",
        "UPDATE app_auth.auth_requests SET expires_at = now() WHERE false",
        "UPDATE app_auth.auth_requests SET email = 'x@example.com' WHERE false",
        "TRUNCATE app_auth.rate_limits",
        "TRUNCATE app_auth.auth_requests",
        "ALTER TABLE app_auth.accounts ADD COLUMN x integer",
        "CREATE INDEX probe_idx ON app_auth.accounts (status)",
        "DROP TABLE app_auth.email_outbox",
    ],
)
def test_runtime_cannot_change_identity_columns_or_the_schema(
    runtime_engine: Engine, statement: str
) -> None:
    with runtime_engine.connect() as conn, pytest.raises((ProgrammingError, DBAPIError)) as err:
        conn.execute(text(statement))
    assert getattr(err.value.orig, "sqlstate", None) == "42501"


def test_runtime_can_lock_an_account_row_for_serialisation(
    runtime_engine: Engine,
) -> None:
    """Correction B/C: sign-in, reset and the session cap serialise on the account row."""
    with runtime_engine.connect() as conn, conn.begin() as tx:
        account_id = _insert_account(conn)
        locked = conn.execute(
            text("SELECT id FROM app_auth.accounts WHERE id = :id FOR UPDATE"),
            {"id": account_id},
        ).scalar_one()
        assert locked == account_id
        tx.rollback()


# ------------------------------------------------------------------- constraints


def test_email_uniqueness_is_case_insensitive(runtime_engine: Engine) -> None:
    email = _email()
    with runtime_engine.connect() as conn, conn.begin() as tx:
        _insert_account(conn, email)
        with pytest.raises(IntegrityError) as err:
            _insert_account(conn, email.upper())
        assert err.value.orig.diag.constraint_name == "accounts_email_key"  # type: ignore[union-attr]
        tx.rollback()


def test_email_is_stored_as_submitted_and_found_with_a_citext_cast(
    runtime_engine: Engine,
) -> None:
    """Mixed case is kept; lookups must cast to citext, because a text or varchar bind
    (SQLAlchemy's String compiles to ::VARCHAR) silently makes the comparison case-sensitive."""
    submitted = f"Mixed.Case+{uuid.uuid4().hex[:8]}@Example.COM"
    typed = bindparam("email", type_=String)
    with runtime_engine.connect() as conn, conn.begin() as tx:
        account_id = _insert_account(conn, submitted)
        stored = conn.execute(
            text("SELECT email::text FROM app_auth.accounts WHERE id = :id"), {"id": account_id}
        ).scalar_one()
        assert stored == submitted
        for variant in (submitted, submitted.lower(), submitted.upper()):
            found = conn.execute(
                text(
                    "SELECT id FROM app_auth.accounts WHERE email = CAST(:email AS public.citext)"
                ).bindparams(typed),
                {"email": variant},
            ).scalar_one_or_none()
            assert found == account_id, variant
        # The hazard the cast avoids: a varchar-typed bind compares case-sensitively.
        uncast = conn.execute(
            text("SELECT id FROM app_auth.accounts WHERE email = :email").bindparams(typed),
            {"email": submitted.lower()},
        ).scalar_one_or_none()
        assert uncast is None
        tx.rollback()


def test_unicode_domains_are_case_insensitive_too(runtime_engine: Engine) -> None:
    local = f"u{uuid.uuid4().hex[:8]}"
    with runtime_engine.connect() as conn, conn.begin() as tx:
        _insert_account(conn, f"{local}@münchen.de")
        with pytest.raises(IntegrityError) as err:
            _insert_account(conn, f"{local}@MÜNCHEN.de")
        assert err.value.orig.diag.constraint_name == "accounts_email_key"  # type: ignore[union-attr]
        tx.rollback()


@pytest.mark.parametrize(
    ("statement", "constraint"),
    [
        (
            "INSERT INTO app_auth.accounts (id, email) VALUES (gen_random_uuid(), ' a@b.c')",
            "accounts_email_check",
        ),
        (
            "INSERT INTO app_auth.accounts (id, email, status)"
            " VALUES (gen_random_uuid(), 'x-status@example.com', 'locked')",
            "accounts_status_check",
        ),
        (
            "INSERT INTO app_auth.password_credentials (account_id, password_hash)"
            " VALUES (:account_id, '$2b$12$bcrypt-is-not-accepted')",
            "password_credentials_hash_check",
        ),
        (
            "INSERT INTO app_auth.sessions (id, token_hash, account_id, client_type,"
            " idle_expires_at, absolute_expires_at) VALUES (gen_random_uuid(), '\\x00',"
            " :account_id, 'web', now() + interval '1 hour', now() + interval '1 day')",
            "sessions_token_hash_check",
        ),
        (
            "INSERT INTO app_auth.sessions (id, token_hash, account_id, client_type,"
            " idle_expires_at, absolute_expires_at) VALUES (gen_random_uuid(),"
            " pg_catalog.sha256('x'), :account_id, 'ios', now() + interval '1 hour',"
            " now() + interval '1 day')",
            "sessions_client_type_check",
        ),
        (
            "INSERT INTO app_auth.sessions (id, token_hash, account_id, client_type,"
            " idle_expires_at, absolute_expires_at) VALUES (gen_random_uuid(),"
            " pg_catalog.sha256('x'), :account_id, 'web', now() + interval '2 days',"
            " now() + interval '1 day')",
            "sessions_expiry_check",
        ),
        (
            "INSERT INTO app_auth.sessions (id, token_hash, account_id, client_type,"
            " idle_expires_at, absolute_expires_at, revoked_at) VALUES (gen_random_uuid(),"
            " pg_catalog.sha256('x'), :account_id, 'web', now() + interval '1 hour',"
            " now() + interval '1 day', now())",
            "sessions_revocation_check",
        ),
        (
            "INSERT INTO app_auth.account_tokens (id, account_id, purpose, seed, token_hash,"
            " expires_at) VALUES (gen_random_uuid(), :account_id, 'invitation',"
            " pg_catalog.sha256('s'), pg_catalog.sha256('t'), now() + interval '1 hour')",
            "account_tokens_purpose_check",
        ),
        (
            "INSERT INTO app_auth.account_tokens (id, account_id, purpose, seed, token_hash,"
            " expires_at) VALUES (gen_random_uuid(), :account_id, 'password_reset',"
            " '\\x00', pg_catalog.sha256('t'), now() + interval '1 hour')",
            "account_tokens_seed_check",
        ),
        (
            "INSERT INTO app_auth.email_outbox (id, account_id, template)"
            " VALUES (gen_random_uuid(), :account_id, 'verify_email')",
            "email_outbox_token_check",
        ),
        (
            "INSERT INTO app_auth.email_outbox (id, account_id, template, status)"
            " VALUES (gen_random_uuid(), :account_id, 'account_exists', 'sent')",
            "email_outbox_sent_check",
        ),
        (
            "INSERT INTO app_auth.email_outbox (id, account_id, template, last_error_class)"
            " VALUES (gen_random_uuid(), :account_id, 'account_exists',"
            " '550 mailbox someone@example.com unavailable')",
            "email_outbox_error_class_check",
        ),
        (
            "INSERT INTO app_auth.rate_limits (action, subject_kind, subject_hmac,"
            " window_seconds, window_start, count, expires_at) VALUES ('sign_in', 'email',"
            " 'raw@example.com'::bytea, 60, now(), 1, now() + interval '1 minute')",
            "rate_limits_subject_hmac_check",
        ),
        # Stored requests (3d86e34029a5).
        (
            "INSERT INTO app_auth.auth_requests (id, kind, email, expires_at) VALUES"
            " (gen_random_uuid(), 'invitation', 'x@example.com', now() + interval '1 day')",
            "auth_requests_kind_check",
        ),
        (
            "INSERT INTO app_auth.auth_requests (id, kind, email, expires_at) VALUES"
            " (gen_random_uuid(), 'password_reset', ' a@b.c', now() + interval '1 day')",
            "auth_requests_email_check",
        ),
        (
            "INSERT INTO app_auth.auth_requests (id, kind, email, expires_at) VALUES"
            " (gen_random_uuid(), 'password_reset', 'x@example.com', now() - interval '1 s')",
            "auth_requests_expiry_check",
        ),
        (
            "INSERT INTO app_auth.auth_requests (id, kind, email, attempts, expires_at)"
            " VALUES (gen_random_uuid(), 'password_reset', 'x@example.com', -1,"
            " now() + interval '1 day')",
            "auth_requests_attempts_check",
        ),
        (
            "INSERT INTO app_auth.auth_requests (id, kind, email, last_error_class,"
            " expires_at) VALUES (gen_random_uuid(), 'password_reset', 'x@example.com',"
            " 'boom for victim@example.com', now() + interval '1 day')",
            "auth_requests_error_class_check",
        ),
    ],
)
def test_constraints_reject_malformed_rows(
    runtime_engine: Engine, statement: str, constraint: str
) -> None:
    with runtime_engine.connect() as conn, conn.begin() as tx:
        account_id = _insert_account(conn)
        with pytest.raises(IntegrityError) as err:
            conn.execute(text(statement), {"account_id": account_id})
        assert err.value.orig.diag.constraint_name == constraint  # type: ignore[union-attr]
        tx.rollback()


def test_cascade_removes_every_dependent_auth_row(
    runtime_engine: Engine, owner_engine: Engine
) -> None:
    with runtime_engine.begin() as conn:
        account_id = _insert_account(conn)
        conn.execute(
            text(
                "INSERT INTO app_auth.password_credentials (account_id, password_hash)"
                " VALUES (:id, :hash)"
            ),
            {"id": account_id, "hash": DUMMY_HASH},
        )
        conn.execute(
            text(
                "INSERT INTO app_auth.sessions (id, token_hash, account_id, client_type,"
                " idle_expires_at, absolute_expires_at) VALUES (gen_random_uuid(),"
                " pg_catalog.sha256(:seed), :id, 'android', now() + interval '30 days',"
                " now() + interval '90 days')"
            ),
            {"id": account_id, "seed": uuid.uuid4().bytes},
        )
        _insert_token(conn, account_id, "email_verification", expires="24 hours")
        token_id = conn.execute(
            text("SELECT id FROM app_auth.account_tokens WHERE account_id = :id"),
            {"id": account_id},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO app_auth.email_outbox (id, account_id, template, token_id)"
                " VALUES (gen_random_uuid(), :id, 'verify_email', :token_id)"
            ),
            {"id": account_id, "token_id": token_id},
        )
    with runtime_engine.begin() as conn:
        conn.execute(text("DELETE FROM app_auth.accounts WHERE id = :id"), {"id": account_id})
    with owner_engine.connect() as conn:
        for table in ("password_credentials", "sessions", "account_tokens", "email_outbox"):
            remaining = conn.execute(
                text(f"SELECT count(*) FROM app_auth.{table} WHERE account_id = :id"),  # noqa: S608
                {"id": account_id},
            ).scalar_one()
            assert remaining == 0, table


# ------------------------------------------------------------- O6: single-use tokens


def test_token_consumption_is_single_use(runtime_engine: Engine, accounts: list[uuid.UUID]) -> None:
    with runtime_engine.begin() as conn:
        account_id = _insert_account(conn)
        token = _insert_token(conn, account_id)
    accounts.append(account_id)
    params = {"token_hash": token_digest(token), "purpose": "password_reset"}
    with runtime_engine.begin() as conn:
        assert conn.execute(CONSUME, params).scalars().all() == [account_id]
    with runtime_engine.begin() as conn:
        assert conn.execute(CONSUME, params).scalars().all() == []
    # The wrong purpose never consumes a token, even with the right hash.
    with runtime_engine.begin() as conn:
        assert (
            conn.execute(CONSUME, {**params, "purpose": "email_verification"}).scalars().all() == []
        )


def test_concurrent_consumption_has_exactly_one_winner(
    runtime_engine: Engine, owner_engine: Engine, accounts: list[uuid.UUID]
) -> None:
    with runtime_engine.begin() as conn:
        account_id = _insert_account(conn)
        token = _insert_token(conn, account_id)
    accounts.append(account_id)
    params = {"token_hash": token_digest(token), "purpose": "password_reset"}

    first = runtime_engine.connect()
    first_tx = first.begin()
    try:
        winner = first.execute(CONSUME, params).scalars().all()  # holds the row lock

        def second_attempt() -> list[uuid.UUID]:
            with runtime_engine.begin() as conn:
                return list(conn.execute(CONSUME, params).scalars().all())

        thread, outcome = _in_thread(second_attempt)
        _wait_for_lock_wait(owner_engine)  # the second UPDATE is blocked on the first
        first_tx.commit()
    finally:
        first.close()
    thread.join(5)
    assert winner == [account_id]
    assert outcome == [[]]  # re-evaluated after the commit: already consumed


def test_expiry_uses_database_time_at_the_boundary(
    runtime_engine: Engine, accounts: list[uuid.UUID]
) -> None:
    """Issue and consume in one transaction, so now() is the same instant for both: a token
    is consumable strictly before expires_at and not at it (``>``, never ``>=``)."""
    with runtime_engine.begin() as conn:
        account_id = _insert_account(conn)
    accounts.append(account_id)
    for offset, consumable in (
        ("-1 microsecond", False),
        ("0 seconds", False),
        ("1 microsecond", True),
    ):
        seed = new_seed()
        token = derive_email_token(b"k" * 32, "email_verification", seed)
        with runtime_engine.connect() as conn, conn.begin() as tx:
            conn.execute(
                text(
                    "INSERT INTO app_auth.account_tokens"
                    " (id, account_id, purpose, seed, token_hash, created_at, expires_at)"
                    " VALUES (gen_random_uuid(), :account_id, 'email_verification', :seed,"
                    " :token_hash, now() - interval '1 day', now() + CAST(:offset AS interval))"
                ),
                {
                    "account_id": account_id,
                    "seed": seed,
                    "token_hash": token_digest(token),
                    "offset": offset,
                },
            )
            won = (
                conn.execute(
                    CONSUME,
                    {"token_hash": token_digest(token), "purpose": "email_verification"},
                )
                .scalars()
                .all()
            )
            tx.rollback()
        assert bool(won) is consumable, offset


def test_superseded_tokens_cannot_be_consumed(
    runtime_engine: Engine, accounts: list[uuid.UUID]
) -> None:
    with runtime_engine.begin() as conn:
        account_id = _insert_account(conn)
        old = _insert_token(conn, account_id)
        new = _insert_token(conn, account_id, supersede=True)
    accounts.append(account_id)
    with runtime_engine.begin() as conn:
        old_won = conn.execute(
            CONSUME, {"token_hash": token_digest(old), "purpose": "password_reset"}
        ).all()
        new_won = conn.execute(
            CONSUME, {"token_hash": token_digest(new), "purpose": "password_reset"}
        ).all()
    assert (len(old_won), len(new_won)) == (0, 1)


def test_one_live_token_per_account_and_purpose(
    runtime_engine: Engine, accounts: list[uuid.UUID]
) -> None:
    with runtime_engine.begin() as conn:
        account_id = _insert_account(conn)
        _insert_token(conn, account_id, "password_reset")
        _insert_token(conn, account_id, "email_verification", expires="24 hours")
    accounts.append(account_id)
    with runtime_engine.connect() as conn, conn.begin() as tx:
        with pytest.raises(IntegrityError) as err:
            _insert_token(conn, account_id, "password_reset")  # without superseding
        assert err.value.orig.diag.constraint_name == "account_tokens_live_key"  # type: ignore[union-attr]
        tx.rollback()


def test_concurrent_issuance_leaves_exactly_one_live_token(
    runtime_engine: Engine, owner_engine: Engine, accounts: list[uuid.UUID]
) -> None:
    with runtime_engine.begin() as conn:
        account_id = _insert_account(conn)
        _insert_token(conn, account_id)
    accounts.append(account_id)

    first = runtime_engine.connect()
    first_tx = first.begin()
    try:
        _insert_token(first, account_id, supersede=True)  # locks the old live token

        def second_issue() -> str:
            with runtime_engine.begin() as conn:
                return _insert_token(conn, account_id, supersede=True)

        thread, outcome = _in_thread(second_issue)
        _wait_for_lock_wait(owner_engine)
        first_tx.commit()
    finally:
        first.close()
    thread.join(5)
    (result,) = outcome
    assert isinstance(result, IntegrityError)
    assert result.orig.diag.constraint_name == "account_tokens_live_key"  # type: ignore[union-attr]
    with owner_engine.connect() as conn:
        live = conn.execute(
            text(
                "SELECT count(*) FROM app_auth.account_tokens WHERE account_id = :id"
                " AND consumed_at IS NULL AND superseded_at IS NULL"
            ),
            {"id": account_id},
        ).scalar_one()
    assert live == 1


# --------------------------------------------------------------- O7: rate limits


def _consume(engine: Engine, key: bytes, action: rate_limit.Action, **subject: str) -> object:
    values = rate_limit.subjects(**subject)
    for kind, value in values.items():
        _track(key, kind, value)
    with engine.begin() as conn:
        return rate_limit.consume(conn, key, action, values)


def test_concurrent_increments_are_atomic(runtime_engine: Engine, rate_key: bytes) -> None:
    ip = f"198.51.100.{secrets.randbelow(250)}"
    with ThreadPoolExecutor(max_workers=8) as pool:
        decisions = list(
            pool.map(
                lambda _i: _consume(runtime_engine, rate_key, "email_verification", ip=ip),
                range(40),
            )
        )
    allowed = [d for d in decisions if d.allowed]  # type: ignore[attr-defined]
    blocked = [d for d in decisions if not d.allowed]  # type: ignore[attr-defined]
    assert (len(allowed), len(blocked)) == (30, 10)
    with runtime_engine.connect() as conn:
        count = conn.execute(
            text("SELECT count FROM app_auth.rate_limits WHERE subject_hmac = :s"),
            {"s": subject_digest(rate_key, "ip", ip)},
        ).scalar_one()
    assert count == 40


def test_fixed_window_alignment_and_retry_after(runtime_engine: Engine, rate_key: bytes) -> None:
    email = f"{uuid.uuid4().hex}@example.com"
    for _ in range(3):
        assert _consume(
            runtime_engine, rate_key, "verification_resend", email=email, ip="192.0.2.7"
        ).allowed  # type: ignore[attr-defined]
    blocked = _consume(runtime_engine, rate_key, "verification_resend", email=email, ip="192.0.2.7")
    assert not blocked.allowed  # type: ignore[attr-defined]
    with runtime_engine.connect() as conn:
        start, seconds, left = conn.execute(
            text(
                "SELECT EXTRACT(EPOCH FROM window_start), window_seconds,"
                " EXTRACT(EPOCH FROM expires_at - now())"
                " FROM app_auth.rate_limits WHERE subject_hmac = :s"
            ),
            {"s": subject_digest(rate_key, "email", email)},
        ).one()
    assert seconds == 3600
    assert int(start) % 3600 == 0
    retry_after = blocked.retry_after_seconds  # type: ignore[attr-defined]
    assert 1 <= retry_after <= 3600
    assert abs(retry_after - float(left)) <= 2


def test_known_and_unknown_emails_are_limited_identically(
    runtime_engine: Engine, rate_key: bytes, accounts: list[uuid.UUID]
) -> None:
    known = _email()
    with runtime_engine.begin() as conn:
        accounts.append(_insert_account(conn, known))
    unknown = _email()
    results = {}
    for email in (known, unknown):
        results[email] = [
            _consume(
                runtime_engine, rate_key, "password_reset_request", email=email, ip="192.0.2.9"
            ).allowed  # type: ignore[attr-defined]
            for _ in range(4)
        ]
    assert results[known] == results[unknown] == [True, True, True, False]


def test_successful_sign_in_reset_clears_only_the_email_and_ip_counters(
    runtime_engine: Engine, rate_key: bytes
) -> None:
    email, ip = f"{uuid.uuid4().hex}@example.com", "203.0.113.5"
    for _ in range(5):
        assert _consume(runtime_engine, rate_key, "sign_in", email=email, ip=ip).allowed  # type: ignore[attr-defined]
    assert not _consume(runtime_engine, rate_key, "sign_in", email=email, ip=ip).allowed  # type: ignore[attr-defined]
    with runtime_engine.begin() as conn:
        rate_limit.reset(conn, rate_key, "sign_in", "email_ip", f"{email}\n{ip}")
    assert _consume(runtime_engine, rate_key, "sign_in", email=email, ip=ip).allowed  # type: ignore[attr-defined]
    with runtime_engine.connect() as conn:
        email_count = conn.execute(
            text("SELECT count FROM app_auth.rate_limits WHERE subject_hmac = :s"),
            {"s": subject_digest(rate_key, "email", email)},
        ).scalar_one()
    assert email_count == 7  # the per-email daily counter is untouched by the reset


def test_purge_removes_only_ended_windows(runtime_engine: Engine, rate_key: bytes) -> None:
    ended = subject_digest(rate_key, "ip", "ended")
    _track(rate_key, "ip", "ended")
    _consume(runtime_engine, rate_key, "email_verification", ip="current")
    with runtime_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO app_auth.rate_limits (action, subject_kind, subject_hmac,"
                " window_seconds, window_start, count, expires_at) VALUES ('email_verification',"
                " 'ip', :s, 3600, now() - interval '2 hours', 3, now() - interval '1 hour')"
            ),
            {"s": ended},
        )
    with runtime_engine.begin() as conn:
        assert rate_limit.purge_expired(conn) >= 1
    with runtime_engine.connect() as conn:
        remaining = set(
            conn.execute(
                text("SELECT subject_hmac FROM app_auth.rate_limits WHERE subject_hmac = ANY(:s)"),
                {"s": [ended, subject_digest(rate_key, "ip", "current")]},
            ).scalars()
        )
    assert remaining == {subject_digest(rate_key, "ip", "current")}


def test_a_committed_counter_survives_a_later_rollback(
    runtime_engine: Engine, rate_key: bytes
) -> None:
    """N3: the attempt is committed in its own transaction before the password check."""
    _consume(runtime_engine, rate_key, "password_change", account_id="acct-rollback-probe")
    with runtime_engine.connect() as conn, conn.begin() as tx:
        conn.execute(text("SELECT 1"))
        tx.rollback()  # the sign-in transaction fails afterwards
    with runtime_engine.connect() as conn:
        counts = (
            conn.execute(
                text("SELECT count FROM app_auth.rate_limits WHERE subject_hmac = :s"),
                {"s": subject_digest(rate_key, "account", "acct-rollback-probe")},
            )
            .scalars()
            .all()
        )
    assert counts == [1, 1]  # both windows (15 minutes, 1 day)
