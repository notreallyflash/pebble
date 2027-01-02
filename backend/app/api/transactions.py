"""Transactions of a space, under ``/v1/spaces/{space_id}/transactions``.

Income and expense only, created through quick entry and read as the space's recent
transactions. Every amount is a decimal string in the space's currency, which each response
names. Nothing here edits or deletes a transaction (C30).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field
from sqlalchemy import Row

from app.api.auth import NO_STORE, READ_SECURITY, UNSAFE_SECURITY
from app.api.problems import declared
from app.auth.dependencies import CurrentSession
from app.db.session import DbSession
from app.finance import transactions
from app.finance.dates import LatestAcceptedDate
from app.money import Amount
from app.spaces.access import require_member
from app.spaces.fields import Currency, clean_text

router = APIRouter(prefix="/v1/spaces/{space_id}/transactions", tags=["transactions"])

TransactionType = Literal["income", "expense"]
TransactionWarning = Literal["negative_balance"]


def _positive(amount: Decimal) -> Decimal:
    if amount <= 0:
        raise ValueError("must be greater than zero")
    return amount


def _blank_is_absent(value: Any) -> Any:
    return None if isinstance(value, str) and not value.strip() else value


def _clean_note(value: str) -> str:
    return clean_text(value, transactions.MAX_NOTE_LENGTH)


PositiveAmount = Annotated[
    Amount,
    AfterValidator(_positive),
    Field(
        description="Greater than zero; the type says whether it is income or an expense. No"
        " more decimal places than the space's currency has; more are refused, never rounded."
    ),
]
Note = Annotated[
    str,
    Field(min_length=1, max_length=4 * transactions.MAX_NOTE_LENGTH),
    AfterValidator(_clean_note),
]


class TransactionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_request_id: UUID
    type: TransactionType
    amount: PositiveAmount
    category_id: UUID = Field(description="An active category of this space and of `type`.")
    wallet_id: UUID = Field(
        description="A wallet of this space. Always named by the client: the server never"
        " picks one."
    )
    occurred_on: date = Field(
        description="The day it happened, as the user entered it. Not before the wallet's"
        " opening date and not after the current date in the earliest time zone (UTC+14)."
    )
    note: Annotated[Note | None, BeforeValidator(_blank_is_absent)] = Field(
        default=None,
        description=f"Optional, at most {transactions.MAX_NOTE_LENGTH} characters on one"
        " line. A blank note is no note.",
    )
    expected_primary_currency: Currency = Field(
        description="The space's currency as the client last displayed it. If the space now"
        " uses another one, nothing is created (`409 currency-changed`)."
    )


class TransactionView(BaseModel):
    id: UUID
    space_id: UUID
    type: TransactionType
    amount: Amount
    occurred_on: date
    wallet_id: UUID
    category_id: UUID
    note: str | None
    created_by: UUID
    created_at: datetime


class TransactionCreated(BaseModel):
    """What quick entry shows after saving. A repeated request returns this exactly as it
    was first sent, so `wallet_balance` is the balance of that moment; read the wallet for
    the latest one."""

    transaction: TransactionView
    wallet_balance: Amount = Field(
        description="The wallet's balance once this transaction was recorded."
    )
    currency: str = Field(description="The space's currency; every amount here is in it.")
    warnings: list[TransactionWarning] = Field(
        description="`negative_balance`: the wallet now holds less than zero. Allowed, but"
        " worth showing."
    )


class RecentTransaction(TransactionView):
    category_name: str = Field(description="The category's current name, also if archived.")
    category_icon_key: str
    category_archived: bool
    wallet_name: str


class RecentTransactions(BaseModel):
    """The latest first: by `occurred_on`, then by when it was recorded, then by `id`."""

    currency: str = Field(description="The space's currency; every amount here is in it.")
    transactions: list[RecentTransaction]


def _fields(row: Row[Any]) -> dict[str, Any]:
    return {
        "id": row.id,
        "space_id": row.space_id,
        "type": row.type,
        "amount": row.amount,
        "occurred_on": row.occurred_on,
        "wallet_id": row.wallet_id,
        "category_id": row.category_id,
        "note": row.note,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _created(row: Row[Any]) -> TransactionCreated:
    return TransactionCreated(
        transaction=TransactionView(**_fields(row)),
        wallet_balance=row.wallet_balance,
        currency=row.currency,
        warnings=list(row.warnings),
    )


def _recent(row: Row[Any]) -> RecentTransaction:
    return RecentTransaction(
        **_fields(row),
        category_name=row.category_name,
        category_icon_key=row.category_icon_key,
        category_archived=row.category_archived,
        wallet_name=row.wallet_name,
    )


@router.get(
    "",
    response_model=RecentTransactions,
    responses=declared("not-found"),
    openapi_extra=READ_SECURITY,
)
def read_recent_transactions(
    session: DbSession,
    current: CurrentSession,
    space_id: UUID,
    response: Response,
    limit: Annotated[
        int,
        Query(
            ge=1,
            le=transactions.MAX_PAGE_SIZE,
            description="How many of the most recent transactions to return.",
        ),
    ] = transactions.DEFAULT_PAGE_SIZE,
) -> RecentTransactions:
    """The space's most recent transactions (any member)."""
    space = require_member(session, current.account_id, space_id)
    currency, rows = transactions.list_recent(session, space, limit=limit)
    response.headers.update(NO_STORE)
    return RecentTransactions(currency=currency, transactions=[_recent(row) for row in rows])


@router.post(
    "",
    response_model=TransactionCreated,
    status_code=201,
    responses={
        200: {
            "model": TransactionCreated,
            "description": "Repeated request: the first response as it was; nothing written",
        },
        **declared(
            "not-found",
            "space-archived",
            "currency-changed",
            "idempotency-key-reuse",
            "before-opening-date",
            "category-archived",
            "future-date",
            "unknown-wallet",
            "unknown-category",
            "category-type-mismatch",
        ),
    },
    openapi_extra=UNSAFE_SECURITY,
)
def create_transaction(
    session: DbSession,
    current: CurrentSession,
    space_id: UUID,
    body: TransactionRequest,
    response: Response,
    latest_date: LatestAcceptedDate,
) -> TransactionCreated:
    """Record one income or expense (any member).

    The space's first financial record fixes its currency for good. A refused request writes
    nothing. Sending the same request again returns the first response with `200` and
    `Idempotent-Replayed: true`, whatever has changed since."""
    space = require_member(session, current.account_id, space_id)
    result = transactions.create_transaction(
        session,
        current.account_id,
        space,
        key=body.client_request_id,
        transaction_type=body.type,
        amount=body.amount,
        category_id=body.category_id,
        wallet_id=body.wallet_id,
        occurred_on=body.occurred_on,
        note=body.note,
        expected_currency=body.expected_primary_currency,
        latest_date=latest_date,
    )
    response.status_code = result.status_code
    response.headers.update({**NO_STORE, **result.headers})
    return _created(result.record)
