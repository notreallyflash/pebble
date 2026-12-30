"""M4 foundation: the Owner can rename a space and, until it is locked, change its currency.

Revision ID: e2a96f4c81d7
Revises: b41c7d2e90fa
Create Date: 2026-12-30

Design: docs/architecture/technical-decisions.md (D2) and database-design.md (``spaces``).

* **RLS:** only the active Owner updates a space, only while it is not archived, and only in
  their own name (``updated_by``). The runtime role may update the listed columns and no other.
* **Currency lock:** ``currency_locked_at`` records that the space has had its first financial
  record. A policy cannot compare old and new values, so a trigger refuses a currency change
  once it is set, and refuses to clear or move it. This holds for every role, the owner of the
  schema included, so deleting records later never unlocks the currency.
* The runtime role cannot update the column. No financial table exists yet: each later revision
  that creates one must set it in the transaction of the first record (database-design.md,
  "Currency lock").
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from alembic import op
from sqlalchemy import Connection, text

revision: str = "e2a96f4c81d7"
down_revision: str | Sequence[str] | None = "b41c7d2e90fa"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER: Final = "pebble_owner"
UPDATE_COLUMNS: Final = ("name", "primary_currency", "updated_by", "version", "updated_at")

_GUARD: Final = """
CREATE FUNCTION app.guard_space_currency() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $function$
BEGIN
    IF OLD.currency_locked_at IS NOT NULL AND (
        NEW.primary_currency IS DISTINCT FROM OLD.primary_currency
        OR NEW.currency_locked_at IS DISTINCT FROM OLD.currency_locked_at
    ) THEN
        RAISE EXCEPTION 'the currency of this space is locked' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$function$
"""


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    identity = tuple(bind.execute(text("SELECT current_user, session_user")).one())
    if identity != (OWNER, OWNER):
        raise RuntimeError(f"this revision must run as {OWNER}, not {identity}")

    op.execute("ALTER TABLE app.spaces ADD COLUMN currency_locked_at timestamptz")
    op.execute(_GUARD)
    op.execute("REVOKE ALL ON FUNCTION app.guard_space_currency() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER spaces_currency_guard BEFORE UPDATE ON app.spaces"
        " FOR EACH ROW EXECUTE FUNCTION app.guard_space_currency()"
    )
    op.execute(
        "CREATE POLICY spaces_update ON app.spaces FOR UPDATE TO pebble_backend"
        " USING (app.member_role(id) = 'owner' AND archived_at IS NULL)"
        " WITH CHECK (app.member_role(id) = 'owner' AND archived_at IS NULL"
        " AND updated_by = app.current_user_id())"
    )
    op.execute(f"GRANT UPDATE ({', '.join(UPDATE_COLUMNS)}) ON TABLE app.spaces TO pebble_backend")

    _assert_postconditions(bind)


def downgrade() -> None:
    raise NotImplementedError("Pebble migrations are forward-only; write a new revision.")


def _assert_postconditions(bind: Connection) -> None:
    updatable = set(
        bind.execute(
            text(
                "SELECT a.attname::text FROM pg_catalog.pg_attribute AS a"
                " WHERE a.attrelid = 'app.spaces'::pg_catalog.regclass"
                " AND a.attnum > 0 AND NOT a.attisdropped"
                " AND pg_catalog.has_column_privilege("
                "     'pebble_backend', a.attrelid, a.attnum, 'UPDATE')"
            )
        ).scalars()
    )
    if updatable != set(UPDATE_COLUMNS):
        raise RuntimeError(f"unexpected updatable columns on app.spaces: {sorted(updatable)}")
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
