"""Wallets: where a space's money is held, each starting from an opening balance.

* **Creation** passes the currency gate (``app.finance.currency``) before the insert, with an
  idempotency key. The space's first wallet locks its currency for good, also with a zero
  opening balance; a database trigger refuses a wallet in a space that is not locked.
* **Balances are derived** (D5): ``app.wallet_balances`` computes them and nothing stores
  one. Until transactions exist a balance is the opening balance. Negative balances are
  allowed; the API reports them as a warning.
* **Permissions** (D2): every active member reads and creates. The Owner edits any wallet; a
  Member edits the details of the wallets they created. Only the Owner changes the opening
  balance or its date. The database enforces the same rules again.
* **Amounts** are ``Decimal`` (``NUMERIC(19,4)``) end to end; no float is ever involved.
* **Opening date** (C9, C10, C32, C49, C55): never later than the server's date limit. The
  Owner moves it earlier only together with an opening balance, and later only up to the
  wallet's first transaction. The change locks the wallet row first, so a transaction
  created at the same moment is either seen by the check or waits for the change.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import Row, text
from sqlalchemy.orm import Session

from app.errors import Problem, validation_problem
from app.finance.currency import require_expected_currency, space_archived
from app.finance.dates import require_not_future
from app.idempotency import CreateResult, insert_or_replay, request_hash
from app.money import MoneyError, format_decimal, require_currency_precision
from app.spaces import audit
from app.spaces.access import SpaceAccess, not_found, stale_version

OPENING_FIELDS: Final = frozenset({"opening_balance", "opening_date"})

# The space's currency comes with every wallet, so a client never shows a bare number.
_WALLETS: Final = """
    SELECT w.id, w.space_id, w.name, w.opening_balance, w.opening_date, w.created_by,
           w.archived_at IS NOT NULL AS archived, w.version, w.created_at,
           w.client_request_hash, b.balance, s.primary_currency::text AS currency
    FROM app.wallets AS w
    JOIN app.wallet_balances(w.space_id) AS b ON b.wallet_id = w.id
    JOIN app.spaces AS s ON s.id = w.space_id
"""
# Oldest first: a stable order. The client never gets a wallet picked for it.
_LIST: Final = text(_WALLETS + " WHERE w.space_id = :space_id ORDER BY w.created_at, w.id")
_GET: Final = text(_WALLETS + " WHERE w.space_id = :space_id AND w.id = :wallet_id")
_GET_BY_KEY: Final = text(_WALLETS + " WHERE w.created_by = :caller AND w.client_request_id = :key")
_SPACE: Final = text(
    "SELECT s.primary_currency::text AS primary_currency,"
    " s.currency_locked_at IS NOT NULL AS currency_locked"
    " FROM app.spaces AS s WHERE s.id = :space_id"
)

# C55: the lock the update takes anyway, taken before the checks, with the caller's rights.
_LOCK_FOR_CHANGE: Final = text(
    "SELECT w.id FROM app.wallets AS w WHERE w.id = :wallet_id AND w.space_id = :space_id"
    " FOR NO KEY UPDATE"
)
_FIRST_TRANSACTION: Final = text(
    "SELECT pg_catalog.min(t.occurred_on) FROM app.transactions AS t"
    " WHERE t.wallet_id = :wallet_id AND t.space_id = :space_id"
)

_INSERT: Final = text(
    """
    INSERT INTO app.wallets
        (id, space_id, name, opening_balance, opening_date, created_by,
         client_request_id, client_request_hash)
    VALUES (:id, :space_id, :name, :opening_balance, :opening_date, :caller, :key, :hash)
    """
)
_UPDATE: Final = text(
    """
    UPDATE app.wallets SET name = :name, opening_balance = :opening_balance,
        opening_date = :opening_date, updated_by = :caller, version = version + 1,
        updated_at = pg_catalog.now()
    WHERE id = :wallet_id AND space_id = :space_id AND version = :version
    """
)


def _audit_value(value: Decimal | date) -> str:
    return format_decimal(value) if isinstance(value, Decimal) else value.isoformat()


def _require_precision(amount: Decimal, currency: str) -> None:
    """``422`` when the amount has more decimal places than the currency. Never rounded."""
    try:
        require_currency_precision(amount, currency)
    except MoneyError as error:
        raise validation_problem(("body", "opening_balance"), str(error)) from None


def opening_balance_required() -> Problem:
    return Problem(
        422,
        "opening-balance-required",
        "An earlier opening date needs its opening balance",
        "Send the opening balance that was true on the new date, even if it is the same.",
    )


def opening_date_after_transaction(first: date) -> Problem:
    return Problem(
        409,
        "opening-date-after-transaction",
        "This wallet has a transaction before that date",
        f"The opening date can be {first.isoformat()} at the latest.",
        extensions={"earliest_transaction_date": first.isoformat()},
    )


def list_wallets(session: Session, space: SpaceAccess) -> tuple[Row[Any], Sequence[Row[Any]]]:
    """The space's currency state and its wallets. The caller passed ``require_member``."""
    values = {"space_id": space.space_id}
    summary = session.execute(_SPACE, values).one_or_none()
    if summary is None:
        raise not_found()
    return summary, session.execute(_LIST, values).all()


def get_wallet(session: Session, space: SpaceAccess, wallet_id: uuid.UUID) -> Row[Any]:
    row = session.execute(_GET, {"space_id": space.space_id, "wallet_id": wallet_id}).one_or_none()
    if row is None:
        raise not_found()
    return row


def create_wallet(
    session: Session,
    caller: uuid.UUID,
    space: SpaceAccess,
    *,
    key: uuid.UUID,
    name: str,
    opening_balance: Decimal,
    opening_date: date,
    expected_currency: str,
    latest_date: date,
) -> CreateResult[Row[Any]]:
    """The caller passed ``require_member``. Nothing is inserted before the currency gate.
    ``latest_date`` is the server's date limit (``app.finance.dates``)."""
    payload_hash = request_hash(
        {
            "name": name,
            "opening_balance": opening_balance,
            "opening_date": opening_date,
            "expected_primary_currency": expected_currency,
        },
        path_params={"space_id": space.space_id},
    )
    # Checked against the expected currency before the lock is taken; once the gate has
    # passed, that is the space's currency.
    _require_precision(opening_balance, expected_currency)
    require_not_future(opening_date, latest_date)
    require_expected_currency(session, space, expected_currency)

    def find_existing() -> tuple[Row[Any], bytes] | None:
        row = session.execute(_GET_BY_KEY, {"caller": caller, "key": key}).one_or_none()
        return None if row is None else (row, bytes(row.client_request_hash))

    def insert() -> Row[Any]:
        wallet_id = uuid.uuid4()
        session.execute(
            _INSERT,
            {
                "id": wallet_id,
                "space_id": space.space_id,
                "name": name,
                "opening_balance": opening_balance,
                "opening_date": opening_date,
                "caller": caller,
                "key": key,
                "hash": payload_hash,
            },
        )
        audit.record(
            session,
            space_id=space.space_id,
            entity_type="wallet",
            entity_id=wallet_id,
            action="create",
            actor=caller,
            after={
                "opening_balance": _audit_value(opening_balance),
                "opening_date": _audit_value(opening_date),
            },
        )
        return get_wallet(session, space, wallet_id)

    return insert_or_replay(
        session,
        key_constraint="wallets_client_request_key",
        payload_hash=payload_hash,
        insert=insert,
        find_existing=find_existing,
    )


def update_wallet(
    session: Session,
    caller: uuid.UUID,
    space: SpaceAccess,
    wallet_id: uuid.UUID,
    *,
    version: int,
    changes: dict[str, Any],
    latest_date: date,
) -> Row[Any]:
    """Apply the submitted fields. The caller passed ``require_member``. Values equal to the
    stored ones are not changes: nothing is written. Whether an earlier opening date came
    with its balance is judged by the fields sent (C10)."""
    if space.archived:
        raise space_archived()
    row = get_wallet(session, space, wallet_id)
    is_owner = space.role == "owner"
    if not is_owner and row.created_by != caller:
        raise Problem(
            403,
            "owner-or-creator-required",
            "Only the Owner or the member who created this wallet can change it",
        )
    changed = {key: value for key, value in changes.items() if getattr(row, key) != value}
    if not is_owner and OPENING_FIELDS.intersection(changed):
        raise Problem(403, "owner-required", "Only the Owner can change an opening balance")
    if "opening_date" in changes:
        require_not_future(changes["opening_date"], latest_date)
    if OPENING_FIELDS.intersection(changed):
        # Read again in a new statement once the lock is held: the stored values and the
        # wallet's transactions are then those every later creation will be checked against.
        session.execute(_LOCK_FOR_CHANGE, {"wallet_id": wallet_id, "space_id": space.space_id})
        row = get_wallet(session, space, wallet_id)
        changed = {key: value for key, value in changes.items() if getattr(row, key) != value}
    if "opening_balance" in changed:
        _require_precision(changed["opening_balance"], row.currency)
    if row.version != version:
        raise stale_version()
    if not changed:
        return row
    if "opening_date" in changed:
        if changed["opening_date"] < row.opening_date:
            if "opening_balance" not in changes:
                raise opening_balance_required()
        else:
            first: date | None = session.execute(
                _FIRST_TRANSACTION, {"wallet_id": wallet_id, "space_id": space.space_id}
            ).scalar_one()
            if first is not None and first < changed["opening_date"]:
                raise opening_date_after_transaction(first)
    updated = session.execute(
        _UPDATE,
        {
            "wallet_id": wallet_id,
            "space_id": space.space_id,
            "version": version,
            "caller": caller,
            "name": changed.get("name", row.name),
            "opening_balance": changed.get("opening_balance", row.opening_balance),
            "opening_date": changed.get("opening_date", row.opening_date),
        },
    ).rowcount  # type: ignore[attr-defined]
    if updated != 1:  # changed meanwhile, or row-level security no longer allows it
        raise stale_version()
    # An opening change records the date and the balance as sent, also an equal balance
    # that confirms an earlier date (C10).
    recorded = (
        sorted(OPENING_FIELDS.intersection(changes)) if OPENING_FIELDS.intersection(changed) else []
    )
    audit.record(
        session,
        space_id=space.space_id,
        entity_type="wallet",
        entity_id=wallet_id,
        action="update",
        actor=caller,
        changed_fields=sorted(changed),
        # Amounts and dates are recorded; a wallet name is free text and is not.
        before={name: _audit_value(getattr(row, name)) for name in recorded} or None,
        after={name: _audit_value(changes[name]) for name in recorded} or None,
    )
    return get_wallet(session, space, wallet_id)
