"""The caller's own profile and spaces, under ``/v1/me``.

``POST /v1/me/personal-space`` finishes onboarding: after the first sign-in the user chooses a
currency and the personal space is created. It takes no idempotency key, because a profile has
exactly one personal space: ``201`` when created, ``200`` with the existing one afterwards.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.auth import NO_STORE, READ_SECURITY, UNSAFE_SECURITY
from app.auth.dependencies import CurrentSession
from app.db.session import DbSession
from app.spaces import profiles, spaces
from app.spaces.fields import Currency, Name

router = APIRouter(prefix="/v1/me", tags=["me"])


class ProfileView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str | None
    preferred_display_currency: str | None
    version: int


class ProfileUpdate(BaseModel):
    """Only the fields sent are changed. ``version`` is the one last read."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1, le=2_147_483_647)
    display_name: Name | None = None
    preferred_display_currency: Currency | None = None

    @model_validator(mode="after")
    def _changes_something(self) -> Self:
        if not self.model_fields_set - {"version"}:
            raise ValueError("send at least one field to change")
        return self


class PersonalSpaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_currency: Currency


class SpaceView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    type: Literal["personal", "family"]
    name: str
    primary_currency: str
    currency_locked: bool = Field(
        description="True once the space has had its first financial record (a wallet"
        " included). The currency can then never change; until then the Owner may change it."
    )
    role: Literal["owner", "member"]
    archived: bool
    version: int
    created_at: datetime


class SpaceList(BaseModel):
    spaces: list[SpaceView]


@router.get("/profile", response_model=ProfileView, openapi_extra=READ_SECURITY)
def read_profile(session: DbSession, current: CurrentSession, response: Response) -> ProfileView:
    """The caller's profile."""
    response.headers.update(NO_STORE)
    return ProfileView.model_validate(profiles.get_profile(session, current.account_id))


@router.patch("/profile", response_model=ProfileView, openapi_extra=UNSAFE_SECURITY)
def update_profile(
    session: DbSession, current: CurrentSession, body: ProfileUpdate, response: Response
) -> ProfileView:
    """Change the caller's display name or preferred display currency."""
    changes = body.model_dump(exclude_unset=True, exclude={"version"})
    row = profiles.update_profile(
        session, current.account_id, version=body.version, changes=changes
    )
    response.headers.update(NO_STORE)
    return ProfileView.model_validate(row)


@router.get("/spaces", response_model=SpaceList, openapi_extra=READ_SECURITY)
def read_spaces(session: DbSession, current: CurrentSession, response: Response) -> SpaceList:
    """The spaces the caller is an active member of, the personal one first."""
    rows = spaces.list_spaces(session, current.account_id)
    response.headers.update(NO_STORE)
    return SpaceList(spaces=[SpaceView.model_validate(row) for row in rows])


@router.post(
    "/personal-space",
    response_model=SpaceView,
    status_code=201,
    responses={200: {"model": SpaceView, "description": "It already existed; unchanged"}},
    openapi_extra=UNSAFE_SECURITY,
)
def open_personal_space(
    session: DbSession, current: CurrentSession, body: PersonalSpaceRequest, response: Response
) -> SpaceView:
    """Create the caller's personal space with the chosen currency."""
    result = spaces.open_personal_space(session, current.account_id, body.primary_currency)
    response.status_code = result.status_code
    response.headers.update(NO_STORE)
    return SpaceView.model_validate(result.record)
