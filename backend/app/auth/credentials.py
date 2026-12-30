"""Password credential changes shared by reset and change (always under the account lock)."""

from __future__ import annotations

import uuid
from typing import Final

from sqlalchemy import Connection, text

_UPDATE: Final = text(
    "UPDATE app_auth.password_credentials SET password_hash = :password_hash,"
    " version = version + 1, changed_at = pg_catalog.now()"
    " WHERE account_id = :account_id AND (CAST(:version AS integer) IS NULL"
    " OR version = CAST(:version AS integer))"
    " RETURNING version"
)

_INSERT: Final = text(
    "INSERT INTO app_auth.password_credentials (account_id, password_hash, version, changed_at)"
    " VALUES (:account_id, :password_hash, 1, pg_catalog.now()) RETURNING version"
)


def replace_password(
    connection: Connection,
    account_id: uuid.UUID,
    password_hash: str,
    *,
    expected_version: int | None = None,
) -> int | None:
    """Store a new hash and increment the credential version (which invalidates every
    sign-in verified against the old one). With ``expected_version``, only from that
    version; returns the new version, or None when the version no longer matches. Without
    it, a missing credential is created. The caller holds ``lock_account``."""
    row = connection.execute(
        _UPDATE,
        {"account_id": account_id, "password_hash": password_hash, "version": expected_version},
    ).one_or_none()
    if row is not None:
        return int(row.version)
    if expected_version is not None:
        return None
    created = connection.execute(
        _INSERT, {"account_id": account_id, "password_hash": password_hash}
    ).one()
    return int(created.version)
