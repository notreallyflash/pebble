"""M5 slice 1: wallets with opening balances, the currency gate and derived balances.

Revision ID: a9d4c3f17b62
Revises: e2a96f4c81d7
Create Date: 2026-12-30

Design: docs/architecture/technical-decisions.md (D2, D5) and database-design.md (``spaces``,
``wallets``, "Wallet balances").

* **Currency gate:** ``app.lock_space_currency`` is what every creation of a monetary object
  calls before it inserts anything. It checks the caller's active membership, locks the space
  row with ``FOR NO KEY UPDATE`` (the lock a currency change takes), checks the membership
  again in a statement of its own (a lock wait must not hide an ended membership), and
  returns the stored currency. If that equals the expected one and the space is not locked
  yet, it sets ``currency_locked_at`` in the caller's transaction, so a rolled-back creation
  leaves the space unlocked. It never touches ``version``: a rename and a creation do not
  invalidate each other. ``SECURITY DEFINER`` because Members create wallets but may neither
  lock nor update the space row.
* **A wallet implies a locked currency:** ``app.check_wallet_write`` refuses, for every role,
  a wallet in a space whose currency is not locked or that is archived. A creation path that
  forgets the gate therefore fails instead of leaving the currency changeable.
* **Opening balance:** only the Owner changes ``opening_balance`` and ``opening_date`` (D2).
  The same trigger enforces it for requests (a known ``app.current_user_id()``).
* **Balances are derived (D5):** ``app.wallet_balances`` is the one place that computes them.
  Nothing stores a balance. Until transactions exist, a balance is the opening balance.
* **RLS:** active members read; an active member inserts in their own name; the Owner updates
  any wallet and a Member the ones they created.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from alembic import op
from sqlalchemy import Connection, text

revision: str = "a9d4c3f17b62"
down_revision: str | Sequence[str] | None = "e2a96f4c81d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER: Final = "pebble_owner"
RUNTIME: Final = "pebble_backend"
UPDATE_COLUMNS: Final = (
    "name",
    "opening_balance",
    "opening_date",
    "updated_by",
    "version",
    "updated_at",
)

_TABLE: Final = """
CREATE TABLE app.wallets (
    id uuid PRIMARY KEY,
    space_id uuid NOT NULL REFERENCES app.spaces (id),
    name text NOT NULL,
    opening_balance numeric(19, 4) NOT NULL,
    opening_date date NOT NULL,
    created_by uuid NOT NULL REFERENCES app.profiles (id),
    updated_by uuid REFERENCES app.profiles (id),
    archived_at timestamptz,
    archived_by uuid REFERENCES app.profiles (id),
    version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    client_request_id uuid NOT NULL,
    client_request_hash bytea NOT NULL,
    CONSTRAINT wallets_name_check CHECK (pg_catalog.char_length(name) BETWEEN 1 AND 100),
    CONSTRAINT wallets_archived_check CHECK ((archived_at IS NULL) = (archived_by IS NULL)),
    CONSTRAINT wallets_version_check CHECK (version >= 1),
    CONSTRAINT wallets_client_request_hash_check CHECK (
        pg_catalog.octet_length(client_request_hash) = 32
    ),
    CONSTRAINT wallets_id_space_key UNIQUE (id, space_id),
    CONSTRAINT wallets_client_request_key UNIQUE (created_by, client_request_id)
)
"""

_INDEX: Final = "CREATE INDEX wallets_space_idx ON app.wallets (space_id, created_at, id)"

_GATE: Final = """
CREATE FUNCTION app.lock_space_currency(p_space_id uuid, p_expected_currency text)
RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = '' AS $function$
DECLARE
    v_currency text;
    v_locked_at timestamptz;
BEGIN
    -- Before the lock: someone who is not a member neither takes nor waits for it.
    IF NOT app.is_active_member(p_space_id) THEN
        RETURN NULL;
    END IF;
    SELECT s.primary_currency::text, s.currency_locked_at
      INTO v_currency, v_locked_at
      FROM app.spaces AS s
     WHERE s.id = p_space_id AND s.archived_at IS NULL
       FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    -- A new statement, so it sees a membership that ended while this one waited.
    IF NOT app.is_active_member(p_space_id) THEN
        RETURN NULL;
    END IF;
    IF v_locked_at IS NULL AND v_currency = p_expected_currency THEN
        UPDATE app.spaces SET currency_locked_at = pg_catalog.now() WHERE id = p_space_id;
    END IF;
    RETURN v_currency;
END
$function$
"""

_CHECK_WRITE: Final = """
CREATE FUNCTION app.check_wallet_write() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $function$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM app.spaces AS s
        WHERE s.id = NEW.space_id AND s.archived_at IS NULL
          AND s.currency_locked_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'a wallet needs an active space with a locked currency'
            USING ERRCODE = '23514';
    END IF;
    -- Nested, so that OLD is only read where a row-level UPDATE provides it.
    IF TG_OP = 'UPDATE' THEN
        IF (NEW.opening_balance IS DISTINCT FROM OLD.opening_balance
            OR NEW.opening_date IS DISTINCT FROM OLD.opening_date)
           AND app.current_user_id() IS NOT NULL
           AND app.member_role(NEW.space_id) IS DISTINCT FROM 'owner' THEN
            RAISE EXCEPTION 'only the owner changes an opening balance'
                USING ERRCODE = '42501';
        END IF;
    END IF;
    RETURN NEW;
END
$function$
"""

# SECURITY INVOKER: row-level security on app.wallets decides what the caller sees.
_BALANCES: Final = """
CREATE FUNCTION app.wallet_balances(p_space_id uuid)
RETURNS TABLE (wallet_id uuid, balance numeric)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = '' AS $function$
    SELECT w.id, w.opening_balance
    FROM app.wallets AS w
    WHERE w.space_id = p_space_id
$function$
"""

_MAY_EDIT: Final = (
    "app.is_active_member(space_id) AND archived_at IS NULL"
    " AND (app.member_role(space_id) = 'owner' OR created_by = app.current_user_id())"
)

_POLICIES: Final = (
    "CREATE POLICY wallets_select ON app.wallets FOR SELECT TO pebble_backend"
    " USING (app.is_active_member(space_id))",
    "CREATE POLICY wallets_insert ON app.wallets FOR INSERT TO pebble_backend"
    " WITH CHECK (created_by = app.current_user_id() AND archived_at IS NULL"
    " AND app.is_active_member(space_id))",
    "CREATE POLICY wallets_update ON app.wallets FOR UPDATE TO pebble_backend"
    f" USING ({_MAY_EDIT})"
    f" WITH CHECK ({_MAY_EDIT} AND updated_by = app.current_user_id())",
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    identity = tuple(bind.execute(text("SELECT current_user, session_user")).one())
    if identity != (OWNER, OWNER):
        raise RuntimeError(f"this revision must run as {OWNER}, not {identity}")

    op.execute(_TABLE)
    op.execute(_INDEX)

    op.execute(_GATE)
    op.execute("REVOKE ALL ON FUNCTION app.lock_space_currency(uuid, text) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION app.lock_space_currency(uuid, text) TO {RUNTIME}")
    op.execute(_BALANCES)
    op.execute("REVOKE ALL ON FUNCTION app.wallet_balances(uuid) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION app.wallet_balances(uuid) TO {RUNTIME}")
    # A trigger function is never granted: PostgreSQL does not check EXECUTE when it fires.
    op.execute(_CHECK_WRITE)
    op.execute("REVOKE ALL ON FUNCTION app.check_wallet_write() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER wallets_write_check BEFORE INSERT OR UPDATE ON app.wallets"
        " FOR EACH ROW EXECUTE FUNCTION app.check_wallet_write()"
    )

    op.execute("ALTER TABLE app.wallets ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON TABLE app.wallets FROM PUBLIC")
    op.execute(f"REVOKE ALL ON TABLE app.wallets FROM {RUNTIME}")
    op.execute(f"GRANT SELECT, INSERT ON TABLE app.wallets TO {RUNTIME}")
    op.execute(f"GRANT UPDATE ({', '.join(UPDATE_COLUMNS)}) ON TABLE app.wallets TO {RUNTIME}")
    for statement in _POLICIES:
        op.execute(statement)

    _assert_postconditions(bind)


def downgrade() -> None:
    raise NotImplementedError("Pebble migrations are forward-only; write a new revision.")


def _assert_postconditions(bind: Connection) -> None:
    table = bind.execute(
        text(
            "SELECT pg_catalog.pg_get_userbyid(c.relowner), c.relrowsecurity,"
            " (SELECT count(*) FROM pg_catalog.pg_policy AS p WHERE p.polrelid = c.oid)"
            " FROM pg_catalog.pg_class AS c WHERE c.oid = 'app.wallets'::pg_catalog.regclass"
        )
    ).one()
    if tuple(table) != (OWNER, True, len(_POLICIES)):
        raise RuntimeError(f"app.wallets ownership or row-level security not as approved: {table}")
    updatable = set(
        bind.execute(
            text(
                "SELECT a.attname::text FROM pg_catalog.pg_attribute AS a"
                " WHERE a.attrelid = 'app.wallets'::pg_catalog.regclass"
                " AND a.attnum > 0 AND NOT a.attisdropped"
                " AND pg_catalog.has_column_privilege("
                "     'pebble_backend', a.attrelid, a.attnum, 'UPDATE')"
            )
        ).scalars()
    )
    if updatable != set(UPDATE_COLUMNS):
        raise RuntimeError(f"unexpected updatable columns on app.wallets: {sorted(updatable)}")
    if bind.execute(
        text("SELECT pg_catalog.has_table_privilege('pebble_backend', 'app.wallets', 'DELETE')")
    ).scalar_one():
        raise RuntimeError("pebble_backend must not delete wallets")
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
