"""Categories of a space, under ``/v1/spaces/{space_id}/categories``.

Every active member reads the list; the Owner adds, renames and archives. Nothing deletes or
restores a category, and no request sets `domain_key` or `icon_key` (C42, C46).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Row

from app.api.auth import NO_STORE, READ_SECURITY, UNSAFE_SECURITY
from app.api.problems import declared
from app.auth.dependencies import CurrentSession
from app.db.session import DbSession
from app.finance import categories
from app.spaces.access import require_member, require_owner
from app.spaces.fields import Name

router = APIRouter(prefix="/v1/spaces/{space_id}/categories", tags=["categories"])

CategoryKind = Literal["expense", "income"]


class CategoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_request_id: UUID
    kind: CategoryKind
    name: Name


class CategoryRename(BaseModel):
    """``version`` is the one last read."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1, le=2_147_483_647)
    name: Name


class CategoryView(BaseModel):
    id: UUID
    space_id: UUID
    kind: CategoryKind
    name: str
    domain_key: str | None = Field(
        description="Identifies a predefined category whatever it is renamed to. Null for a"
        " category the Owner added."
    )
    icon_key: str = Field(
        description="A semantic key, not a file name. A client that does not know a key"
        " shows its generic icon."
    )
    recently_used: bool = Field(
        description="True for the caller's four most recently used categories of this type"
        " in this space, which come first in the list. Always false outside the list."
    )
    archived: bool
    version: int
    created_at: datetime


class CategoryList(BaseModel):
    """Active categories only, each type in the order a picker shows it: the caller's four
    most recently used first (latest first), then the predefined ones in their fixed order, then
    the added ones, oldest first."""

    expense: list[CategoryView]
    income: list[CategoryView]


def _view(row: Row[Any]) -> CategoryView:
    return CategoryView(
        id=row.id,
        space_id=row.space_id,
        kind=row.kind,
        name=row.name,
        domain_key=row.domain_key,
        icon_key=row.icon_key,
        recently_used=row.recently_used,
        archived=row.archived,
        version=row.version,
        created_at=row.created_at,
    )


@router.get(
    "",
    response_model=CategoryList,
    responses=declared("not-found"),
    openapi_extra=READ_SECURITY,
)
def read_categories(
    session: DbSession, current: CurrentSession, space_id: UUID, response: Response
) -> CategoryList:
    """The space's active categories for the caller (any member)."""
    space = require_member(session, current.account_id, space_id)
    listed = categories.list_categories(session, current.account_id, space)
    response.headers.update(NO_STORE)
    return CategoryList(
        expense=[_view(row) for row in listed["expense"]],
        income=[_view(row) for row in listed["income"]],
    )


@router.post(
    "",
    response_model=CategoryView,
    status_code=201,
    responses={
        200: {"model": CategoryView, "description": "Repeated request; nothing written"},
        **declared(
            "owner-required",
            "not-found",
            "space-archived",
            "idempotency-key-reuse",
            "category-name-taken",
        ),
    },
    openapi_extra=UNSAFE_SECURITY,
)
def create_category(
    session: DbSession,
    current: CurrentSession,
    space_id: UUID,
    body: CategoryRequest,
    response: Response,
) -> CategoryView:
    """Add a category (Owner only). It gets the generic icon."""
    space = require_owner(session, current.account_id, space_id)
    result = categories.create_category(
        session,
        current.account_id,
        space,
        key=body.client_request_id,
        kind=body.kind,
        name=body.name,
    )
    response.status_code = result.status_code
    response.headers.update({**NO_STORE, **result.headers})
    return _view(result.record)


@router.patch(
    "/{category_id}",
    response_model=CategoryView,
    responses=declared(
        "owner-required",
        "not-found",
        "space-archived",
        "stale-version",
        "category-archived",
        "category-name-taken",
    ),
    openapi_extra=UNSAFE_SECURITY,
)
def rename_category(
    session: DbSession,
    current: CurrentSession,
    space_id: UUID,
    category_id: UUID,
    body: CategoryRename,
    response: Response,
) -> CategoryView:
    """Rename a category (Owner only). A predefined category keeps its keys."""
    space = require_owner(session, current.account_id, space_id)
    row = categories.rename_category(
        session, current.account_id, space, category_id, version=body.version, name=body.name
    )
    response.headers.update(NO_STORE)
    return _view(row)


@router.post(
    "/{category_id}/archive",
    response_model=CategoryView,
    responses=declared("owner-required", "not-found", "space-archived", "last-active-category"),
    openapi_extra=UNSAFE_SECURITY,
)
def archive_category(
    session: DbSession,
    current: CurrentSession,
    space_id: UUID,
    category_id: UUID,
    response: Response,
) -> CategoryView:
    """Archive a category (Owner only). It can no longer be chosen; its transactions keep
    their label. Repeating the request returns the same answer and writes nothing."""
    space = require_owner(session, current.account_id, space_id)
    row = categories.archive_category(session, current.account_id, space, category_id)
    response.headers.update(NO_STORE)
    return _view(row)
