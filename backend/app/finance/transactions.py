"""Income and expense transactions (docs/architecture/m5-slice-2-decisions.md).

* **Creation only** (C30): nothing edits or deletes a transaction in this slice.
* **Order of a creation** (C38, C53): the route authorises; then the key is looked up; if it
  is new the space lock is taken through the currency gate; the key is looked up again in a
  new statement; the wallet lock follows (C39, C54); only then come the checks of a first
  creation and the insert. A repeat therefore answers from what was stored, whatever changed
  since: an archived category or space, a moved opening date, a later calendar date.
* **The key lock.** The key is the creator's across all of their spaces, and two spaces'
  locks do not wait for each other. A request whose key is in use by a request that is still
  open cannot see that request's row, and would be judged by the checks of its own space
  (an unknown wallet, another currency, an archived space) before its insert could meet the
  unique constraint. So a new key is locked first, for the creator and until the request
  ends, and looked up again. Two requests with one key then run one after the other
  wherever they are sent, and the second gets the answer the key has: the stored response,
  or ``409 idempotency-key-reuse``. The lock is a transaction-level advisory lock, taken
  before the space lock and outside any savepoint (C39, C56 keep their order: key, space,
  wallet). It stores nothing and decides nothing: the unique constraint on
  ``(created_by, client_request_id)`` stays the last safeguard (C53).
* **One savepoint** holds the transaction, its audit entry and its receipt (C48). Both locks
  are taken before it (C56), so a lost idempotency race keeps them until the request ends.
* **The receipt** keeps the wallet balance and the warnings of the first response. A repeat
  returns them as they were (C37). No balance is ever computed from a receipt:
  ``app.wallet_balances`` is the only source (D5).
* **Amounts** are ``Decimal`` end to end and pass ``require_currency_precision`` (C34).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any, Final, Literal

from sqlalchemy import Row, text
from sqlalchemy.orm import Session

from app.errors import Problem, validation_problem
from app.finance.categories import category_archived
from app.finance.currency import require_expected_currency
from app.finance.dates import require_not_future
from app.idempotency import CreateResult, insert_or_replay, replay, request_hash
from app.money import MoneyError, format_decimal, require_currency_precision
from app.spaces import audit
from app.spaces.access import SpaceAccess

TransactionType = Literal["income", "expense"]
MAX_NOTE_LENGTH: Final = 500
DEFAULT_PAGE_SIZE: Final = 30
MAX_PAGE_SIZE: Final = 100
NEGATIVE_BALANCE: Final = "negative_balance"

_COLUMNS: Final = """
    t.id, t.space_id, t.type, t.amount, t.occurred_on, t.wallet_id, t.category_id, t.note,
    t.created_by, t.created_at, s.primary_currency::text AS currency
"""
# The creation response: the transaction with its receipt. The key is the creator's across
# all of their spaces (C53); row-level security hides a space the caller has left.
_CREATED: Final = f"""
    SELECT {_COLUMNS}, t.client_request_hash, r.wallet_balance, r.warnings,
           r.transaction_id IS NOT NULL AS has_receipt
    FROM app.transactions AS t
    JOIN app.spaces AS s ON s.id = t.space_id
    LEFT JOIN app.transaction_receipts AS r
           ON r.transaction_id = t.id AND r.space_id = t.space_id
"""  # noqa: S608
_GET_CREATED: Final = text(_CREATED + " WHERE t.id = :transaction_id AND t.space_id = :space_id")
_GET_BY_KEY: Final = text(_CREATED + " WHERE t.created_by = :caller AND t.client_request_id = :key")
# C41 and C50. The names are today's: an archived category still labels its transactions.
_RECENT: Final = text(
    f"""
    SELECT {_COLUMNS}, c.name AS category_name, c.icon_key AS category_icon_key,
           c.archived_at IS NOT NULL AS category_archived, w.name AS wallet_name
    FROM app.transactions AS t
    JOIN app.spaces AS s ON s.id = t.space_id
    JOIN app.categories AS c ON c.id = t.category_id
    JOIN app.wallets AS w ON w.id = t.wallet_id
    WHERE t.space_id = :space_id
    ORDER BY t.occurred_on DESC, t.created_at DESC, t.id DESC
    LIMIT :limit
    """  # noqa: S608
)
# The advisory lock on (creator, key). Two different keys that hash alike only wait for each
# other; nothing is decided by the hash.
_LOCK_KEY: Final = text(
    "SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(:name, 0))"
)
_SPACE_CURRENCY: Final = text(
    "SELECT s.primary_currency::text FROM app.spaces AS s WHERE s.id = :space_id"
)
_LOCK_WALLET: Final = text("SELECT app.lock_wallet_for_record(:space_id, :wallet_id)")
_CATEGORY: Final = text(
    "SELECT c.kind, c.archived_at IS NOT NULL AS archived FROM app.categories AS c"
    " WHERE c.id = :category_id AND c.space_id = :space_id"
)
_INSERT: Final = text(
    """
    INSERT INTO app.transactions
        (id, space_id, type, amount, occurred_on, wallet_id, category_id, note, created_by,
         client_request_id, client_request_hash)
    VALUES (:id, :space_id, :type, :amount, :occurred_on, :wallet_id, :category_id, :note,
            :caller, :key, :hash)
    """
)
_BALANCE: Final = text(
    "SELECT b.balance FROM app.wallet_balances(:space_id) AS b WHERE b.wallet_id = :wallet_id"
)
_INSERT_RECEIPT: Final = text(
    """
    INSERT INTO app.transaction_receipts (transaction_id, space_id, wallet_balance, warnings)
    VALUES (:transaction_id, :space_id, :wallet_balance, CAST(:warnings AS text[]))
    """
)


class ReceiptMissing(RuntimeError):
    """A stored transaction has no receipt. The response of its creation cannot be rebuilt
    from today's balance (C48), so this is a server error."""


def unknown_wallet() -> Problem:
    return Problem(422, "unknown-wallet", "This space has no such wallet")


def unknown_category() -> Problem:
    return Problem(422, "unknown-category", "This space has no such category")


def category_type_mismatch(kind: str, transaction_type: str) -> Problem:
    return Problem(
        422,
        "category-type-mismatch",
        "This category is of the other type",
        f"An {kind} category cannot be used for an {transaction_type}.",
    )


def before_opening_date(opening_date: date) -> Problem:
    return Problem(
        409,
        "before-opening-date",
        "This date is before the wallet's opening date",
        f"This wallet starts on {opening_date.isoformat()}.",
        extensions={"opening_date": opening_date.isoformat()},
    )


def request_key_lock_name(caller: uuid.UUID, key: uuid.UUID) -> str:
    """What the key lock is taken on. The creator is the verified caller, so one user's
    keys never delay another user's requests."""
    return f"pebble:transaction-key:{caller}:{key}"


def list_recent(
    session: Session, space: SpaceAccess, *, limit: int = DEFAULT_PAGE_SIZE
) -> tuple[str, Sequence[Row[Any]]]:
    """The space's currency and its most recent transactions. The caller passed
    ``require_member``."""
    values = {"space_id": space.space_id}
    currency: str = session.execute(_SPACE_CURRENCY, values).scalar_one()
    return currency, session.execute(_RECENT, {**values, "limit": limit}).all()


def create_transaction(
    session: Session,
    caller: uuid.UUID,
    space: SpaceAccess,
    *,
    key: uuid.UUID,
    transaction_type: TransactionType,
    amount: Decimal,
    category_id: uuid.UUID,
    wallet_id: uuid.UUID,
    occurred_on: date,
    note: str | None,
    expected_currency: str,
    latest_date: date,
) -> CreateResult[Row[Any]]:
    """Create one income or expense. The caller passed ``require_member`` in this request,
    which is the authorisation a repeat needs too (C38)."""
    payload_hash = request_hash(
        {
            "type": transaction_type,
            "amount": amount,
            "category_id": category_id,
            "wallet_id": wallet_id,
            "occurred_on": occurred_on,
            "note": note,
            "expected_primary_currency": expected_currency,
        },
        path_params={"space_id": space.space_id},
    )

    def find_existing() -> tuple[Row[Any], bytes] | None:
        row = session.execute(_GET_BY_KEY, {"caller": caller, "key": key}).one_or_none()
        if row is None:
            return None
        if not row.has_receipt:
            raise ReceiptMissing(f"transaction {row.id} has no receipt")
        return row, bytes(row.client_request_hash)

    # A repeat of a finished request: no lock, and none of the checks of a first creation.
    existing = find_existing()
    if existing is not None:
        return replay(existing, payload_hash)

    # The key is new, or in use by a request that has not finished. Wait for that one, in
    # whichever space it is, before anything of this space is checked or locked.
    session.execute(_LOCK_KEY, {"name": request_key_lock_name(caller, key)})
    existing = find_existing()
    if existing is not None:
        return replay(existing, payload_hash)

    # The space lock (C24, C51). It also refuses an archived space and another currency.
    require_expected_currency(session, space, expected_currency)
    # C53, step 4: the same request may have committed while this one waited for the space
    # lock. With the key lock held it cannot have, but the step costs one read and does not
    # depend on every writer taking the key lock.
    existing = find_existing()
    if existing is not None:
        return replay(existing, payload_hash)

    # The wallet lock (C54): the opening date cannot move until this request ends.
    opening_date: date | None = session.execute(
        _LOCK_WALLET, {"space_id": space.space_id, "wallet_id": wallet_id}
    ).scalar_one()
    if opening_date is None:
        raise unknown_wallet()

    try:
        require_currency_precision(amount, expected_currency)
    except MoneyError as error:
        raise validation_problem(("body", "amount"), str(error)) from None
    require_not_future(occurred_on, latest_date)
    if occurred_on < opening_date:
        raise before_opening_date(opening_date)
    category = session.execute(
        _CATEGORY, {"space_id": space.space_id, "category_id": category_id}
    ).one_or_none()
    if category is None:
        raise unknown_category()
    if category.archived:
        raise category_archived()
    if category.kind != transaction_type:
        raise category_type_mismatch(category.kind, transaction_type)

    def insert() -> Row[Any]:
        transaction_id = uuid.uuid4()
        ids = {"transaction_id": transaction_id, "space_id": space.space_id}
        session.execute(
            _INSERT,
            {
                "id": transaction_id,
                "space_id": space.space_id,
                "type": transaction_type,
                "amount": amount,
                "occurred_on": occurred_on,
                "wallet_id": wallet_id,
                "category_id": category_id,
                "note": note,
                "caller": caller,
                "key": key,
                "hash": payload_hash,
            },
        )
        audit.record(
            session,
            space_id=space.space_id,
            entity_type="transaction",
            entity_id=transaction_id,
            action="create",
            actor=caller,
            # IDs, the amount and the date. The note is free text and is not recorded.
            after={
                "type": transaction_type,
                "amount": format_decimal(amount),
                "occurred_on": occurred_on.isoformat(),
                "wallet_id": str(wallet_id),
                "category_id": str(category_id),
            },
        )
        # Computed by the database after the insert, so it includes this transaction and
        # every one committed before it (C28, C51).
        balance: Decimal = session.execute(
            _BALANCE, {"space_id": space.space_id, "wallet_id": wallet_id}
        ).scalar_one()
        session.execute(
            _INSERT_RECEIPT,
            {
                **ids,
                "wallet_balance": balance,
                "warnings": [NEGATIVE_BALANCE] if balance < 0 else [],
            },
        )
        return session.execute(_GET_CREATED, ids).one()

    return insert_or_replay(
        session,
        key_constraint="transactions_client_request_key",
        payload_hash=payload_hash,
        insert=insert,
        find_existing=find_existing,
    )
