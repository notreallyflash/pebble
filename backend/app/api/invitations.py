"""The invitee's side of an invitation, under ``/v1/invitations/{token}``.

The only routes not authorised by space membership: they need the token from the link, a
session, and a verified address equal to the invited one.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Path, Response
from pydantic import BaseModel, ConfigDict

from app.api.auth import MAX_TOKEN_INPUT, NO_STORE, READ_SECURITY, UNSAFE_SECURITY
from app.api.spaces import InvitationStatus
from app.auth.dependencies import CurrentSession
from app.db.session import DbSession
from app.spaces import invitations

router = APIRouter(prefix="/v1/invitations", tags=["invitations"])

InvitationToken = Annotated[str, Path(max_length=MAX_TOKEN_INPUT)]


class InvitationPreviewView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    space_name: str
    invited_by_name: str | None
    status: InvitationStatus
    expires_at: datetime


class MembershipView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    space_id: UUID
    role: Literal["owner", "member"]
    joined_at: datetime


@router.get("/{token}", response_model=InvitationPreviewView, openapi_extra=READ_SECURITY)
def read_invitation(
    session: DbSession, _current: CurrentSession, token: InvitationToken, response: Response
) -> InvitationPreviewView:
    """Who invited the caller, and to which space."""
    response.headers.update(NO_STORE)
    return InvitationPreviewView.model_validate(invitations.preview(session, token))


@router.post("/{token}/accept", response_model=MembershipView, openapi_extra=UNSAFE_SECURITY)
def accept_invitation(
    session: DbSession, current: CurrentSession, token: InvitationToken, response: Response
) -> MembershipView:
    """Join the space as a Member."""
    response.headers.update(NO_STORE)
    return MembershipView.model_validate(invitations.accept(session, current.account_id, token))


@router.post(
    "/{token}/decline", response_model=InvitationPreviewView, openapi_extra=UNSAFE_SECURITY
)
def decline_invitation(
    session: DbSession, current: CurrentSession, token: InvitationToken, response: Response
) -> InvitationPreviewView:
    """Decline the invitation."""
    response.headers.update(NO_STORE)
    return InvitationPreviewView.model_validate(
        invitations.decline(session, current.account_id, token)
    )
