"""The live database is at the single Alembic head, tracked in pebble_migrations."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, text

BACKEND_DIR = Path(__file__).resolve().parents[2]


def test_database_is_at_the_single_head(owner_engine: Engine) -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    heads = ScriptDirectory.from_config(config).get_heads()
    with owner_engine.connect() as conn:
        current = (
            conn.execute(text("SELECT version_num FROM pebble_migrations.alembic_version"))
            .scalars()
            .all()
        )
    assert len(heads) == 1
    assert current == heads


def test_version_table_is_owned_by_pebble_owner_and_private(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT pg_catalog.pg_get_userbyid(c.relowner),"
                " pg_catalog.has_table_privilege('pebble_backend', c.oid, 'SELECT'),"
                " EXISTS (SELECT FROM pg_catalog.aclexplode(c.relacl) AS a WHERE a.grantee = 0)"
                " FROM pg_catalog.pg_class AS c"
                " WHERE c.oid = CAST('pebble_migrations.alembic_version' AS pg_catalog.regclass)"
            )
        ).one()
    assert tuple(row) == ("pebble_owner", False, False)
