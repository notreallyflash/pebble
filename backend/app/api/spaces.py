"""Family spaces, their members and the Owner's invitations, under ``/v1/spaces``."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from app.api.auth import MAX_EMAIL_INPUT, NO_STORE, READ_SECURITY, UNSAFE_SECURITY
from app.api.me import SpaceView
from app.auth.common import invalid_email
from app.auth.dependencies import CurrentSession
from app.auth.intake import canonical_or_none
from app.db.session import DbSession
from app.spaces import invitations, spaces
from app.spaces.access import require_member, require_owner
from app.spaces.fields import Currency, Name

router = APIRouter(prefix="/v1/spaces", tags=["spaces"])

InvitationStatus = Literal["pending", "accepted", "declined", "revoked", "expired"]


class FamilySpaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_request_id: UUID
    name: Name
    primary_currency: Currency


class SpaceUpdate(BaseModel):
    """Only the fields sent are changed. ``version`` is the one last read."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1, le=2_147_483_647)
    name: Name | SkipJsonSchema[None] = None
    primary_currency: Currency | SkipJsonSchema[None] = Field(
        default=None,
        description="Can change only before the space has its first financial record.",
    )

    @model_validator(mode="after")
    def _changes_something(self) -> Self:
        sent = self.model_fields_set - {"version"}
        if not sent:
            raise ValueError("send at least one field to change")
        if any(getattr(self, field) is None for field in sent):
            raise ValueError("a field to change cannot be null")
        return self


class MemberView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    profile_id: UUID
    display_name: str | None
    role: Literal["owner", "member"]
    joined_at: datetime


class MemberList(BaseModel):
    members: list[MemberView]


class InvitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_request_id: UUID
    email: str = Field(min_length=1, max_length=MAX_EMAIL_INPUT)


class InvitationView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    invited_email: str
    status: InvitationStatus
    created_at: datetime
    expires_at: datetime


class InvitationList(BaseModel):
    invitations: list[InvitationView]


class IssuedInvitationView(BaseModel):
    invitation: InvitationView
    token: str | None = Field(
        description="The secret part of the link to share. Shown once: null when a create"
        " request is repeated. Use reissue to get a new link."
    )


def _issued(issued: invitations.IssuedInvitation) -> IssuedInvitationView:
    return IssuedInvitationView(
        invitation=InvitationView.model_validate(issued.row), token=issued.token
    )


@router.post(
    "",
    response_model=SpaceView,
    status_code=201,
    responses={200: {"model": SpaceView, "description": "Repeated request; nothing written"}},
    openapi_extra=UNSAFE_SECURITY,
)
def create_family_space(
    session: DbSession, current: CurrentSession, body: FamilySpaceRequest, response: Response
) -> SpaceView:
    """Create a family space; the caller becomes its Owner."""
    result = spaces.create_family_space(
        session,
        current.account_id,
        key=body.client_request_id,
        name=body.name,
        currency=body.primary_currency,
    )
    response.status_code = result.status_code
    response.headers.update({**NO_STORE, **result.headers})
    return SpaceView.model_validate(result.record)


@router.get("/{space_id}", response_model=SpaceView, openapi_extra=READ_SECURITY)
def read_space(
    session: DbSession, current: CurrentSession, space_id: UUID, response: Response
) -> SpaceView:
    """One of the caller's spaces."""
    response.headers.update(NO_STORE)
    return SpaceView.model_validate(spaces.get_space(session, current.account_id, space_id))


@router.patch("/{space_id}", response_model=SpaceView, openapi_extra=UNSAFE_SECURITY)
def update_space(
    session: DbSession,
    current: CurrentSession,
    space_id: UUID,
    body: SpaceUpdate,
    response: Response,
) -> SpaceView:
    """Rename a space or change its currency (Owner only).

    The currency is refused with `409 currency-locked` once the space has had a financial
    record; a stale `version` with `409 stale-version`."""
    space = require_owner(session, current.account_id, space_id)
    changes = body.model_dump(exclude_unset=True, exclude={"version"})
    row = spaces.update_space(
        session, current.account_id, space, version=body.version, changes=changes
    )
    response.headers.update(NO_STORE)
    return SpaceView.model_validate(row)


@router.get("/{space_id}/members", response_model=MemberList, openapi_extra=READ_SECURITY)
def read_members(
    session: DbSession, current: CurrentSession, space_id: UUID, response: Response
) -> MemberList:
    """The active members, with names and roles only."""
    require_member(session, current.account_id, space_id)
    rows = spaces.list_members(session, space_id)
    response.headers.update(NO_STORE)
    return MemberList(members=[MemberView.model_validate(row) for row in rows])


@router.get("/{space_id}/invitations", response_model=InvitationList, openapi_extra=READ_SECURITY)
def read_invitations(
    session: DbSession, current: CurrentSession, space_id: UUID, response: Response
) -> InvitationList:
    """Unanswered invitations, expired ones included (Owner only)."""
    space = require_owner(session, current.account_id, space_id)
    rows = invitations.list_pending(session, space)
    response.headers.update(NO_STORE)
    return InvitationList(invitations=[InvitationView.model_validate(row) for row in rows])


@router.post(
    "/{space_id}/invitations",
    response_model=IssuedInvitationView,
    status_code=201,
    responses={
        200: {
            "model": IssuedInvitationView,
            "description": "Repeated request; nothing written, no token",
        }
    },
    openapi_extra=UNSAFE_SECURITY,
)
def create_invitation(
    session: DbSession,
    current: CurrentSession,
    space_id: UUID,
    body: InvitationRequest,
    response: Response,
) -> IssuedInvitationView:
    """Invite an email address (Owner only). Pebble sends nothing: share the link."""
    space = require_owner(session, current.account_id, space_id)
    email = canonical_or_none(body.email)
    if email is None:
        raise invalid_email()
    result = invitations.create_invitation(
        session, current.account_id, space, key=body.client_request_id, email=email
    )
    response.status_code = result.status_code
    response.headers.update({**NO_STORE, **result.headers})
    return _issued(result.record)


@router.delete(
    "/{space_id}/invitations/{invitation_id}",
    status_code=204,
    response_class=Response,
    openapi_extra=UNSAFE_SECURITY,
)
def revoke_invitation(
    session: DbSession, current: CurrentSession, space_id: UUID, invitation_id: UUID
) -> Response:
    """Revoke a pending invitation (Owner only)."""
    space = require_owner(session, current.account_id, space_id)
    invitations.revoke_invitation(session, current.account_id, space, invitation_id)
    return Response(status_code=204, headers=NO_STORE)


@router.post(
    "/{space_id}/invitations/{invitation_id}/reissue",
    response_model=IssuedInvitationView,
    openapi_extra=UNSAFE_SECURITY,
)
def reissue_invitation(
    session: DbSession,
    current: CurrentSession,
    space_id: UUID,
    invitation_id: UUID,
    response: Response,
) -> IssuedInvitationView:
    """Replace the link of a pending invitation (Owner only). The old link stops working."""
    space = require_owner(session, current.account_id, space_id)
    issued = invitations.reissue_link(session, current.account_id, space, invitation_id)
    response.headers.update(NO_STORE)
    return _issued(issued)
