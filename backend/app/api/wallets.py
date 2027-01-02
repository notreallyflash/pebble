"""Wallets of a space, under ``/v1/spaces/{space_id}/wallets``.

Every amount is a decimal string in the space's currency, which each response names, so a
client never has to guess which currency a number is in. The list is in a fixed order and
marks no default: which wallet to use is the user's choice (D13 keeps it on the device).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema
from sqlalchemy import Row

from app.api.auth import NO_STORE, READ_SECURITY, UNSAFE_SECURITY
from app.api.problems import declared
from app.auth.dependencies import CurrentSession
from app.db.session import DbSession
from app.finance import wallets
from app.finance.dates import LatestAcceptedDate
from app.money import Amount
from app.spaces.access import require_member
from app.spaces.fields import Currency, Name

router = APIRouter(prefix="/v1/spaces/{space_id}/wallets", tags=["wallets"])

WalletWarning = Literal["negative_balance"]


OpeningBalance = Annotated[
    Amount,
    Field(
        description="What the wallet held at the start of `opening_date`. May be zero or"
        " negative. No more decimal places than the space's currency has (JPY none, EUR"
        " two, KWD three); more are refused, never rounded."
    ),
]
OpeningDate = Annotated[
    date,
    # Stored as entered. The server does not know the user's time zone: app.finance.dates.
    Field(
        description="The day the opening balance was true, as the user entered it. Not later"
        " than the current date in the earliest time zone (UTC+14): `422 future-date`."
    ),
]


class WalletRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_request_id: UUID
    name: Name
    opening_balance: OpeningBalance
    opening_date: OpeningDate
    expected_primary_currency: Currency = Field(
        description="The space's currency as the client last displayed it. If the space now"
        " uses another one, nothing is created (`409 currency-changed`)."
    )


class WalletUpdate(BaseModel):
    """Only the fields sent are changed. ``version`` is the one last read."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1, le=2_147_483_647)
    name: Name | SkipJsonSchema[None] = None
    opening_balance: OpeningBalance | SkipJsonSchema[None] = None
    opening_date: OpeningDate | SkipJsonSchema[None] = None

    @model_validator(mode="after")
    def _changes_something(self) -> Self:
        sent = self.model_fields_set - {"version"}
        if not sent:
            raise ValueError("send at least one field to change")
        if any(getattr(self, field) is None for field in sent):
            raise ValueError("a field to change cannot be null")
        return self


class WalletView(BaseModel):
    id: UUID
    space_id: UUID
    name: str
    currency: str = Field(description="The space's currency; every amount here is in it.")
    opening_balance: Amount
    opening_date: date
    balance: Amount = Field(
        description="Derived from the opening balance and the wallet's records; never stored."
    )
    warnings: list[WalletWarning] = Field(
        description="`negative_balance`: the wallet holds less than zero. Allowed, but worth"
        " showing."
    )
    created_by: UUID
    archived: bool
    version: int
    created_at: datetime


class WalletList(BaseModel):
    primary_currency: str
    currency_locked: bool = Field(
        description="False while the space has no financial record: creating the first"
        " wallet then fixes the space's currency for good."
    )
    total_balance: Amount = Field(description="The sum of the wallets that are not archived.")
    wallets: list[WalletView]


def _view(row: Row[Any]) -> WalletView:
    balance: Decimal = row.balance
    return WalletView(
        id=row.id,
        space_id=row.space_id,
        name=row.name,
        currency=row.currency,
        opening_balance=row.opening_balance,
        opening_date=row.opening_date,
        balance=balance,
        warnings=["negative_balance"] if balance < 0 else [],
        created_by=row.created_by,
        archived=row.archived,
        version=row.version,
        created_at=row.created_at,
    )


def _total(rows: Sequence[Row[Any]]) -> Decimal:
    return sum((row.balance for row in rows if not row.archived), Decimal(0))


@router.get("", response_model=WalletList, openapi_extra=READ_SECURITY)
def read_wallets(
    session: DbSession, current: CurrentSession, space_id: UUID, response: Response
) -> WalletList:
    """The space's wallets with their balances, oldest first, and whether its currency is
    fixed yet."""
    space = require_member(session, current.account_id, space_id)
    summary, rows = wallets.list_wallets(session, space)
    response.headers.update(NO_STORE)
    return WalletList(
        primary_currency=summary.primary_currency,
        currency_locked=summary.currency_locked,
        total_balance=_total(rows),
        wallets=[_view(row) for row in rows],
    )


@router.post(
    "",
    response_model=WalletView,
    status_code=201,
    responses={
        200: {"model": WalletView, "description": "Repeated request; nothing written"},
        **declared(
            "not-found",
            "space-archived",
            "currency-changed",
            "idempotency-key-reuse",
            "future-date",
        ),
    },
    openapi_extra=UNSAFE_SECURITY,
)
def create_wallet(
    session: DbSession,
    current: CurrentSession,
    space_id: UUID,
    body: WalletRequest,
    response: Response,
    latest_date: LatestAcceptedDate,
) -> WalletView:
    """Create a wallet with its opening balance (any member).

    The space's first wallet fixes its currency for good. `409 currency-changed` when the
    space no longer uses `expected_primary_currency`: nothing is created, and the current
    currency is in `primary_currency`. `422 future-date` when `opening_date` is after the
    server's limit, which is in `latest_accepted_date`."""
    space = require_member(session, current.account_id, space_id)
    result = wallets.create_wallet(
        session,
        current.account_id,
        space,
        key=body.client_request_id,
        name=body.name,
        opening_balance=body.opening_balance,
        opening_date=body.opening_date,
        expected_currency=body.expected_primary_currency,
        latest_date=latest_date,
    )
    response.status_code = result.status_code
    response.headers.update({**NO_STORE, **result.headers})
    return _view(result.record)


@router.get("/{wallet_id}", response_model=WalletView, openapi_extra=READ_SECURITY)
def read_wallet(
    session: DbSession,
    current: CurrentSession,
    space_id: UUID,
    wallet_id: UUID,
    response: Response,
) -> WalletView:
    """One wallet of the space, with its balance."""
    space = require_member(session, current.account_id, space_id)
    response.headers.update(NO_STORE)
    return _view(wallets.get_wallet(session, space, wallet_id))


@router.patch(
    "/{wallet_id}",
    response_model=WalletView,
    responses=declared(
        "owner-required",
        "not-found",
        "space-archived",
        "stale-version",
        "opening-date-after-transaction",
        "future-date",
        "opening-balance-required",
    ),
    openapi_extra=UNSAFE_SECURITY,
)
def update_wallet(
    session: DbSession,
    current: CurrentSession,
    space_id: UUID,
    wallet_id: UUID,
    body: WalletUpdate,
    response: Response,
    latest_date: LatestAcceptedDate,
) -> WalletView:
    """Rename a wallet (the Owner, or the member who created it) or correct its opening
    balance and date (Owner only).

    A stale `version` is refused with `409 stale-version`. An opening date moves earlier only
    together with `opening_balance`, which may equal the current one
    (`422 opening-balance-required`), and later only up to the wallet's first transaction
    (`409 opening-date-after-transaction`, with `earliest_transaction_date`). A date after
    the server's limit is `422 future-date`, with `latest_accepted_date`."""
    space = require_member(session, current.account_id, space_id)
    # Read from the model, not model_dump: a dumped amount is a string, not a Decimal.
    changes = {name: getattr(body, name) for name in body.model_fields_set - {"version"}}
    row = wallets.update_wallet(
        session,
        current.account_id,
        space,
        wallet_id,
        version=body.version,
        changes=changes,
        latest_date=latest_date,
    )
    response.headers.update(NO_STORE)
    return _view(row)
