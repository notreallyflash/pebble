"""M5 slice 2: categories, income and expense transactions, receipts and the wallet lock.

Revision ID: c7e1a4d95b38
Revises: a9d4c3f17b62
Create Date: 2027-01-02

Design: docs/architecture/m5-slice-2-decisions.md (C1 to C56).

* **Categories** (C11 to C16, C42 to C46): sixteen seeded rows per space, backfilled here for
  every existing space and inserted by the application with each new space. A seeded row has
  a ``domain_key`` and a ``position`` and no idempotency columns; a row the Owner adds has the
  idempotency columns and neither of the two. Active names are unique per space and kind
  without regard to case (a partial unique index, so two simultaneous requests cannot both
  succeed). Nothing deletes a category; archiving is an update, and an archived row is not
  changed again. The last active category of a kind cannot be archived.
* **Transactions** (C4, C7, C30, C48): income and expense only. There is no balance column
  and the runtime role can neither update nor delete a row. ``app.check_transaction_write``
  is a second line of defence (T5): it refuses, for every role, a transaction in a space that
  is archived or whose currency is not locked, one dated before its wallet's opening date and
  one whose category is of the other kind. It takes no lock.
* **Receipts** (C48): ``app.transaction_receipts`` keeps the wallet balance and the warnings
  returned when the transaction was created, one row per transaction, insert and read only.
  No balance is ever computed from it.
* **Balances** (D5): ``app.wallet_balances`` stays the one place that computes a balance, now
  opening balance + income - expenses.
* **Wallet lock** (C40, C54): ``app.lock_wallet_for_record`` lets any active member take
  ``FOR SHARE`` on one wallet of the space and returns its opening date. The update policy on
  wallets applies to row locks too, so a Member could not lock another member's wallet alone.
* **Opening date** (C9): ``app.check_wallet_opening_date`` refuses, for every role, an
  opening date later than one of the wallet's transactions.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from alembic import op
from sqlalchemy import Connection, text

revision: str = "c7e1a4d95b38"
down_revision: str | Sequence[str] | None = "a9d4c3f17b62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER: Final = "pebble_owner"
RUNTIME: Final = "pebble_backend"

# The fixed copy of the seeded list (T3): (kind, position, name, domain_key, icon_key).
# ``app.finance.categories.SEEDED`` holds the same rows for new spaces; a unit test compares
# the two. This revision never changes once released; a later list needs a new revision.
SEEDED: Final[tuple[tuple[str, int, str, str, str], ...]] = (
    ("expense", 1, "Groceries", "groceries", "basket"),
    ("expense", 2, "Eating out", "eating_out", "utensils"),
    ("expense", 3, "Transport", "transport", "bus"),
    ("expense", 4, "Housing", "housing", "home"),
    ("expense", 5, "Bills and subscriptions", "bills", "receipt"),
    ("expense", 6, "Health and personal care", "health", "heart"),
    ("expense", 7, "Shopping", "shopping", "bag"),
    ("expense", 8, "Entertainment", "entertainment", "ticket"),
    ("expense", 9, "Education", "education", "book"),
    ("expense", 10, "Travel", "travel", "plane"),
    ("expense", 11, "Gifts and donations", "gifts", "gift"),
    ("expense", 12, "Other expenses", "other_expenses", "dots"),
    ("income", 1, "Salary or wages", "salary", "briefcase"),
    ("income", 2, "Allowance", "allowance", "wallet"),
    ("income", 3, "Gifts received", "gifts_received", "gift"),
    ("income", 4, "Other income", "other_income", "dots"),
)

CATEGORY_UPDATE_COLUMNS: Final = (
    "name",
    "archived_at",
    "archived_by",
    "updated_by",
    "version",
    "updated_at",
)
# table: (table privileges, columns the runtime may UPDATE, number of policies)
GRANTS: Final[dict[str, tuple[tuple[str, ...], tuple[str, ...], int]]] = {
    "categories": (("SELECT", "INSERT"), CATEGORY_UPDATE_COLUMNS, 3),
    "transactions": (("SELECT", "INSERT"), (), 2),
    "transaction_receipts": (("SELECT", "INSERT"), (), 2),
}

_CATEGORIES: Final = """
CREATE TABLE app.categories (
    id uuid PRIMARY KEY,
    space_id uuid NOT NULL REFERENCES app.spaces (id),
    kind text NOT NULL,
    name text NOT NULL,
    domain_key text,
    icon_key text NOT NULL DEFAULT 'generic',
    position smallint,
    created_by uuid NOT NULL REFERENCES app.profiles (id),
    updated_by uuid REFERENCES app.profiles (id),
    archived_at timestamptz,
    archived_by uuid REFERENCES app.profiles (id),
    version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    client_request_id uuid,
    client_request_hash bytea,
    CONSTRAINT categories_kind_check CHECK (kind IN ('income', 'expense')),
    CONSTRAINT categories_name_check CHECK (pg_catalog.char_length(name) BETWEEN 1 AND 100),
    CONSTRAINT categories_domain_key_check CHECK (domain_key ~ '^[a-z][a-z_]{0,39}$'),
    CONSTRAINT categories_icon_key_check CHECK (icon_key ~ '^[a-z][a-z_]{0,39}$'),
    CONSTRAINT categories_position_check CHECK (position >= 1),
    CONSTRAINT categories_seeded_check CHECK ((domain_key IS NULL) = (position IS NULL)),
    CONSTRAINT categories_archived_check CHECK ((archived_at IS NULL) = (archived_by IS NULL)),
    CONSTRAINT categories_version_check CHECK (version >= 1),
    CONSTRAINT categories_client_request_check CHECK (
        (client_request_id IS NULL) = (client_request_hash IS NULL)
        AND (client_request_hash IS NULL OR pg_catalog.octet_length(client_request_hash) = 32)
    ),
    -- Seeded by the system, or added by a request: never both and never neither.
    CONSTRAINT categories_origin_check CHECK (
        (domain_key IS NULL) = (client_request_id IS NOT NULL)
    ),
    CONSTRAINT categories_id_space_key UNIQUE (id, space_id),
    CONSTRAINT categories_client_request_key UNIQUE (created_by, client_request_id)
)
"""

_TRANSACTIONS: Final = """
CREATE TABLE app.transactions (
    id uuid PRIMARY KEY,
    space_id uuid NOT NULL REFERENCES app.spaces (id),
    type text NOT NULL,
    amount numeric(19, 4) NOT NULL,
    occurred_on date NOT NULL,
    wallet_id uuid NOT NULL,
    category_id uuid NOT NULL,
    note text,
    created_by uuid NOT NULL REFERENCES app.profiles (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    client_request_id uuid NOT NULL,
    client_request_hash bytea NOT NULL,
    CONSTRAINT transactions_type_check CHECK (type IN ('income', 'expense')),
    CONSTRAINT transactions_amount_check CHECK (amount > 0),
    CONSTRAINT transactions_note_check CHECK (pg_catalog.char_length(note) BETWEEN 1 AND 500),
    CONSTRAINT transactions_client_request_hash_check CHECK (
        pg_catalog.octet_length(client_request_hash) = 32
    ),
    CONSTRAINT transactions_wallet_fkey FOREIGN KEY (wallet_id, space_id)
        REFERENCES app.wallets (id, space_id),
    CONSTRAINT transactions_category_fkey FOREIGN KEY (category_id, space_id)
        REFERENCES app.categories (id, space_id),
    CONSTRAINT transactions_id_space_key UNIQUE (id, space_id),
    CONSTRAINT transactions_client_request_key UNIQUE (created_by, client_request_id)
)
"""

_RECEIPTS: Final = """
CREATE TABLE app.transaction_receipts (
    transaction_id uuid NOT NULL,
    space_id uuid NOT NULL REFERENCES app.spaces (id),
    wallet_balance numeric(19, 4) NOT NULL,
    warnings text[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT transaction_receipts_pkey PRIMARY KEY (transaction_id, space_id),
    CONSTRAINT transaction_receipts_transaction_fkey FOREIGN KEY (transaction_id, space_id)
        REFERENCES app.transactions (id, space_id),
    CONSTRAINT transaction_receipts_warnings_check CHECK (
        warnings <@ ARRAY['negative_balance']::text[]
    )
)
"""

_INDEXES: Final = (
    "CREATE UNIQUE INDEX categories_domain_key ON app.categories (space_id, domain_key)"
    " WHERE domain_key IS NOT NULL",
    # T8: case-insensitive, after the trimming and NFC the API applies to every name.
    "CREATE UNIQUE INDEX categories_active_name_key"
    " ON app.categories (space_id, kind, pg_catalog.lower(name)) WHERE archived_at IS NULL",
    # C41 and C50: the order of the recent-transactions read.
    "CREATE INDEX transactions_space_recent_idx"
    " ON app.transactions (space_id, occurred_on DESC, created_at DESC, id DESC)",
    # C9 and balances: a wallet's transactions by date.
    "CREATE INDEX transactions_wallet_idx ON app.transactions (wallet_id, occurred_on)",
    # C47: one member's latest use of each category.
    "CREATE INDEX transactions_member_recent_idx"
    " ON app.transactions (space_id, created_by, created_at DESC, id DESC)",
    "CREATE INDEX transactions_category_idx ON app.transactions (category_id)",
)

_CHECK_CATEGORY: Final = """
CREATE FUNCTION app.check_category_write() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $function$
BEGIN
    -- For requests only: the backfill also seeds archived spaces.
    IF app.current_user_id() IS NOT NULL THEN
        IF NOT EXISTS (
            SELECT 1 FROM app.spaces AS s WHERE s.id = NEW.space_id AND s.archived_at IS NULL
        ) THEN
            RAISE EXCEPTION 'an archived space accepts no category changes'
                USING ERRCODE = '23514';
        END IF;
        IF TG_OP = 'UPDATE' THEN
            IF OLD.archived_at IS NOT NULL THEN
                RAISE EXCEPTION 'an archived category is not changed' USING ERRCODE = '23514';
            END IF;
        END IF;
    END IF;
    -- Nested, so that OLD is only read where a row-level UPDATE provides it.
    IF TG_OP = 'UPDATE' THEN
        IF NEW.archived_at IS NOT NULL AND OLD.archived_at IS NULL THEN
            -- T9: archives of one space and kind run one after the other, so the count below
            -- (a new statement, after the wait) sees an archive that committed meanwhile.
            PERFORM pg_catalog.pg_advisory_xact_lock(
                pg_catalog.hashtextextended(
                    'app.categories:' || NEW.space_id::text || ':' || NEW.kind, 0
                )
            );
            IF NOT EXISTS (
                SELECT 1 FROM app.categories AS c
                WHERE c.space_id = NEW.space_id AND c.kind = NEW.kind
                  AND c.archived_at IS NULL AND c.id <> NEW.id
            ) THEN
                RAISE EXCEPTION 'a space keeps one active category of each kind'
                    USING ERRCODE = '23514', CONSTRAINT = 'categories_last_active';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END
$function$
"""

_CHECK_TRANSACTION: Final = """
CREATE FUNCTION app.check_transaction_write() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $function$
DECLARE
    v_opening_date date;
    v_kind text;
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM app.spaces AS s
        WHERE s.id = NEW.space_id AND s.archived_at IS NULL
          AND s.currency_locked_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'a transaction needs an active space with a locked currency'
            USING ERRCODE = '23514';
    END IF;
    SELECT w.opening_date INTO v_opening_date
      FROM app.wallets AS w WHERE w.id = NEW.wallet_id AND w.space_id = NEW.space_id;
    IF FOUND AND NEW.occurred_on < v_opening_date THEN
        RAISE EXCEPTION 'a transaction is not dated before its wallet''s opening date'
            USING ERRCODE = '23514';
    END IF;
    SELECT c.kind INTO v_kind
      FROM app.categories AS c WHERE c.id = NEW.category_id AND c.space_id = NEW.space_id;
    IF FOUND AND v_kind <> NEW.type THEN
        RAISE EXCEPTION 'the category is of the other kind' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$function$
"""

_CHECK_OPENING_DATE: Final = """
CREATE FUNCTION app.check_wallet_opening_date() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $function$
BEGIN
    IF NEW.opening_date > OLD.opening_date AND EXISTS (
        SELECT 1 FROM app.transactions AS t
        WHERE t.wallet_id = NEW.id AND t.space_id = NEW.space_id
          AND t.occurred_on < NEW.opening_date
    ) THEN
        RAISE EXCEPTION 'the opening date is later than one of the wallet''s transactions'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$function$
"""

# C40. A new statement after the lock sees a membership that ended during the wait.
_LOCK_WALLET: Final = """
CREATE FUNCTION app.lock_wallet_for_record(p_space_id uuid, p_wallet_id uuid)
RETURNS date
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = '' AS $function$
DECLARE
    v_opening_date date;
BEGIN
    IF NOT app.is_active_member(p_space_id) THEN
        RETURN NULL;
    END IF;
    SELECT w.opening_date INTO v_opening_date
      FROM app.wallets AS w
     WHERE w.id = p_wallet_id AND w.space_id = p_space_id
       FOR SHARE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    IF NOT app.is_active_member(p_space_id) THEN
        RETURN NULL;
    END IF;
    RETURN v_opening_date;
END
$function$
"""

# SECURITY INVOKER, as before: row-level security decides what the caller sees.
_BALANCES: Final = """
CREATE OR REPLACE FUNCTION app.wallet_balances(p_space_id uuid)
RETURNS TABLE (wallet_id uuid, balance numeric)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = '' AS $function$
    SELECT w.id,
           w.opening_balance + COALESCE((
               SELECT pg_catalog.sum(CASE t.type WHEN 'income' THEN t.amount ELSE -t.amount END)
               FROM app.transactions AS t
               WHERE t.wallet_id = w.id AND t.space_id = w.space_id
           ), 0)
    FROM app.wallets AS w
    WHERE w.space_id = p_space_id
$function$
"""

_POLICIES: Final = (
    "CREATE POLICY categories_select ON app.categories FOR SELECT TO pebble_backend"
    " USING (app.is_active_member(space_id))",
    "CREATE POLICY categories_insert ON app.categories FOR INSERT TO pebble_backend"
    " WITH CHECK (created_by = app.current_user_id() AND archived_at IS NULL"
    " AND app.member_role(space_id) = 'owner')",
    "CREATE POLICY categories_update ON app.categories FOR UPDATE TO pebble_backend"
    " USING (app.member_role(space_id) = 'owner' AND archived_at IS NULL)"
    " WITH CHECK (app.member_role(space_id) = 'owner'"
    " AND updated_by = app.current_user_id())",
    "CREATE POLICY transactions_select ON app.transactions FOR SELECT TO pebble_backend"
    " USING (app.is_active_member(space_id))",
    "CREATE POLICY transactions_insert ON app.transactions FOR INSERT TO pebble_backend"
    " WITH CHECK (created_by = app.current_user_id() AND app.is_active_member(space_id))",
    "CREATE POLICY transaction_receipts_select ON app.transaction_receipts FOR SELECT"
    " TO pebble_backend USING (app.is_active_member(space_id))",
    "CREATE POLICY transaction_receipts_insert ON app.transaction_receipts FOR INSERT"
    " TO pebble_backend WITH CHECK (app.is_active_member(space_id) AND EXISTS ("
    " SELECT 1 FROM app.transactions AS t"
    " WHERE t.id = transaction_receipts.transaction_id"
    " AND t.space_id = transaction_receipts.space_id"
    " AND t.created_by = app.current_user_id()))",
)

_TRIGGERS: Final = (
    "CREATE TRIGGER categories_write_check BEFORE INSERT OR UPDATE ON app.categories"
    " FOR EACH ROW EXECUTE FUNCTION app.check_category_write()",
    "CREATE TRIGGER transactions_write_check BEFORE INSERT ON app.transactions"
    " FOR EACH ROW EXECUTE FUNCTION app.check_transaction_write()",
    "CREATE TRIGGER wallets_opening_date_check BEFORE UPDATE OF opening_date ON app.wallets"
    " FOR EACH ROW EXECUTE FUNCTION app.check_wallet_opening_date()",
)


def _seed_values() -> str:
    """The sixteen rows as a ``VALUES`` list. The values are the constants above only."""
    rows = ", ".join(
        f"('{kind}', {position}, '{name}', '{domain_key}', '{icon_key}')"
        for kind, position, name, domain_key, icon_key in SEEDED
    )
    return f"(VALUES {rows}) AS v (kind, position, name, domain_key, icon_key)"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    identity = tuple(bind.execute(text("SELECT current_user, session_user")).one())
    if identity != (OWNER, OWNER):
        raise RuntimeError(f"this revision must run as {OWNER}, not {identity}")

    op.execute(_CATEGORIES)
    op.execute(_TRANSACTIONS)
    op.execute(_RECEIPTS)
    for statement in _INDEXES:
        op.execute(statement)

    # Trigger functions are never granted: PostgreSQL does not check EXECUTE when one fires.
    for definition, name in (
        (_CHECK_CATEGORY, "check_category_write()"),
        (_CHECK_TRANSACTION, "check_transaction_write()"),
        (_CHECK_OPENING_DATE, "check_wallet_opening_date()"),
    ):
        op.execute(definition)
        op.execute(f"REVOKE ALL ON FUNCTION app.{name} FROM PUBLIC")
    for statement in _TRIGGERS:
        op.execute(statement)

    op.execute(_LOCK_WALLET)
    op.execute("REVOKE ALL ON FUNCTION app.lock_wallet_for_record(uuid, uuid) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION app.lock_wallet_for_record(uuid, uuid) TO {RUNTIME}")
    # Replaced in place: the owner, the grants and the signature stay as slice 1 left them.
    op.execute(_BALANCES)

    for table, (privileges, update_columns, _policies) in GRANTS.items():
        op.execute(f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON TABLE app.{table} FROM PUBLIC")
        op.execute(f"REVOKE ALL ON TABLE app.{table} FROM {RUNTIME}")
        op.execute(f"GRANT {', '.join(privileges)} ON TABLE app.{table} TO {RUNTIME}")
        if update_columns:
            op.execute(
                f"GRANT UPDATE ({', '.join(update_columns)}) ON TABLE app.{table} TO {RUNTIME}"
            )
    for statement in _POLICIES:
        op.execute(statement)

    # C13: every existing space, archived ones included, gets the sixteen categories in the
    # name of its creator. Nothing here touches app.spaces (C14).
    op.execute(
        "INSERT INTO app.categories"  # noqa: S608 - constants only
        " (id, space_id, kind, name, domain_key, icon_key, position, created_by)"
        " SELECT pg_catalog.gen_random_uuid(), s.id, v.kind, v.name, v.domain_key, v.icon_key,"
        " v.position::smallint, s.created_by"
        f" FROM app.spaces AS s CROSS JOIN {_seed_values()}"
    )

    _assert_postconditions(bind)


def downgrade() -> None:
    raise NotImplementedError("Pebble migrations are forward-only; write a new revision.")


def _assert_postconditions(bind: Connection) -> None:
    for table, (_privileges, update_columns, policies) in GRANTS.items():
        found = bind.execute(
            text(
                "SELECT pg_catalog.pg_get_userbyid(c.relowner), c.relrowsecurity,"
                " (SELECT count(*) FROM pg_catalog.pg_policy AS p WHERE p.polrelid = c.oid),"
                " pg_catalog.has_table_privilege('pebble_backend', c.oid, 'DELETE'),"
                " pg_catalog.has_table_privilege('pebble_backend', c.oid, 'UPDATE'),"
                " pg_catalog.has_table_privilege('pebble_backend', c.oid, 'TRUNCATE')"
                " FROM pg_catalog.pg_class AS c"
                " WHERE c.oid = CAST(:name AS pg_catalog.regclass)"
            ),
            {"name": f"app.{table}"},
        ).one()
        if tuple(found) != (OWNER, True, policies, False, False, False):
            raise RuntimeError(
                f"app.{table} ownership, security or grants not as approved: {found}"
            )
        updatable = set(
            bind.execute(
                text(
                    "SELECT a.attname::text FROM pg_catalog.pg_attribute AS a"
                    " WHERE a.attrelid = CAST(:name AS pg_catalog.regclass)"
                    " AND a.attnum > 0 AND NOT a.attisdropped"
                    " AND pg_catalog.has_column_privilege("
                    "     'pebble_backend', a.attrelid, a.attnum, 'UPDATE')"
                ),
                {"name": f"app.{table}"},
            ).scalars()
        )
        if updatable != set(update_columns):
            raise RuntimeError(f"unexpected updatable columns on app.{table}: {sorted(updatable)}")
    balance_columns = bind.execute(
        text(
            "SELECT count(*) FROM pg_catalog.pg_attribute AS a"
            " WHERE a.attrelid = 'app.transactions'::pg_catalog.regclass"
            " AND a.attnum > 0 AND NOT a.attisdropped AND a.attname LIKE '%balance%'"
        )
    ).scalar_one()
    if balance_columns:
        raise RuntimeError("app.transactions must not store a balance")
    lock = bind.execute(
        text(
            "SELECT pg_catalog.pg_get_userbyid(p.proowner), p.prosecdef, p.proconfig,"
            " pg_catalog.has_function_privilege('pebble_backend', p.oid, 'EXECUTE')"
            " FROM pg_catalog.pg_proc AS p"
            " WHERE p.oid = 'app.lock_wallet_for_record(uuid, uuid)'::pg_catalog.regprocedure"
        )
    ).one()
    if tuple(lock) != (OWNER, True, ['search_path=""'], True):
        raise RuntimeError(f"app.lock_wallet_for_record is not secured as approved: {lock}")
    public = bind.execute(
        text(
            "SELECT count(*) FROM pg_catalog.pg_proc AS p"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace"
            " WHERE n.nspname = 'app' AND (p.proacl IS NULL OR EXISTS ("
            "   SELECT FROM pg_catalog.aclexplode(p.proacl) AS a WHERE a.grantee = 0))"
        )
    ).scalar_one()
    if public:
        raise RuntimeError(f"{public} app functions are executable by PUBLIC")
    # The backfill: sixteen categories for every space, and no space was touched.
    uneven = bind.execute(
        text(
            "SELECT count(*) FROM app.spaces AS s WHERE ("  # noqa: S608 - a constant
            " SELECT count(*) FROM app.categories AS c WHERE c.space_id = s.id"
            f") <> {len(SEEDED)}"
        )
    ).scalar_one()
    if uneven:
        raise RuntimeError(f"{uneven} spaces do not have exactly {len(SEEDED)} categories")
