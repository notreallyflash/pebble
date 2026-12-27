"""Structured authentication security events (O17).

Each event is one log record on the ``pebble.auth.events`` logger. Its message is a compact
JSON object, and the same object is attached as ``record.auth_event`` for structured log
handlers. Every field comes from a closed vocabulary:

* ``event``: one of ``EVENT_NAMES``;
* ``account_id``: the account's UUID, when one is known;
* ``ip_id``: ``app.auth.crypto.event_ip_identifier`` of the rate-limit subject IP (an HMAC
  prefix, never the address);
* ``reason``: one of ``REASONS``;
* ``template`` and ``outbox_id``: for email events only;
* ``request_id``: the ``app_auth.auth_requests`` row an accepted registration, resend or
  reset request was stored as. It correlates the acceptance (request path) with the
  outcome (worker). The request events (``REQUEST_EVENTS``) never carry ``ip_id`` (D4): the
  worker has no IP, and the acceptance event is deliberately not linked to one.

Events never contain an email address, password or hash, session, CSRF, verification or
reset token, link, header, SMTP response or request body: the function signature admits
none of them, and every string is checked against its vocabulary before it is logged.

Events are emitted after the transaction that made the fact true has committed.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Final, Literal, get_args

from app.auth.crypto import event_ip_identifier

logger = logging.getLogger("pebble.auth.events")

EventName = Literal[
    "auth.sign_in.succeeded",
    "auth.sign_in.failed",
    "auth.sign_in.rate_limited",
    "auth.session.revoked",
    "auth.reset.requested",
    "auth.reset.completed",
    "auth.verification.completed",
    "auth.email.sent",
    "auth.email.failed",
    "auth.password.changed",
    "auth.registration.accepted",
    "auth.rate_limited",
    # durable request intake (D4): accepted on the request path, then one outcome
    "auth.request.accepted",
    "auth.request.failed",
    "auth.verification.requested",
]
Reason = Literal[
    # sign-in
    "invalid_credentials",
    "email_not_verified",
    "credential_changed",
    "hashing_busy",
    # session revocation (app_auth.sessions.revoked_reason)
    "sign_out",
    "other_sessions_revoked",
    "password_reset",
    "password_change",
    "session_cap",
    # registration and reset requests
    "new_account",
    "existing_account",
    "unknown_account",
    "ineligible_account",
    "token_issued",
    # rate-limited actions
    "sign_in",
    "registration",
    "verification_resend",
    "password_reset_request",
    "password_reset_completion",
    "email_verification",
    # email delivery
    "transient_failure",
    "permanent_failure",
    "attempts_exhausted",
    "token_not_live",
    "template_mismatch",
    "account_inactive",
    "already_verified",
    # request intake
    "request_expired",
]
Template = Literal["verify_email", "reset_password", "account_exists", "password_changed"]

EVENT_NAMES: Final[frozenset[str]] = frozenset(get_args(EventName))
REASONS: Final[frozenset[str]] = frozenset(get_args(Reason))
TEMPLATES: Final[frozenset[str]] = frozenset(get_args(Template))
EVENT_FIELDS: Final = frozenset(
    {"event", "account_id", "ip_id", "reason", "template", "outbox_id", "request_id"}
)
# Events about stored requests: never with an IP identifier (D4).
REQUEST_EVENTS: Final = frozenset(
    {
        "auth.request.accepted",
        "auth.request.failed",
        "auth.registration.accepted",
        "auth.reset.requested",
        "auth.verification.requested",
    }
)


def event_payload(
    event: EventName,
    *,
    account_id: uuid.UUID | None = None,
    ip: str | None = None,
    ip_key: bytes | None = None,
    reason: Reason | None = None,
    template: Template | None = None,
    outbox_id: uuid.UUID | None = None,
    request_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    if event not in EVENT_NAMES:
        raise ValueError("unknown security event")
    if event in REQUEST_EVENTS and ip is not None:
        raise ValueError("request events never carry an IP identifier")
    if reason is not None and reason not in REASONS:
        raise ValueError("unknown security event reason")
    if template is not None and template not in TEMPLATES:
        raise ValueError("unknown email template")
    payload: dict[str, Any] = {"event": event}
    if account_id is not None:
        payload["account_id"] = str(uuid.UUID(str(account_id)))
    if ip is not None:
        if ip_key is None:
            raise ValueError("an IP identifier needs the rate-limit key")
        payload["ip_id"] = event_ip_identifier(ip_key, ip)
    if reason is not None:
        payload["reason"] = reason
    if template is not None:
        payload["template"] = template
    if outbox_id is not None:
        payload["outbox_id"] = str(uuid.UUID(str(outbox_id)))
    if request_id is not None:
        payload["request_id"] = str(uuid.UUID(str(request_id)))
    return payload


def emit(
    event: EventName,
    *,
    account_id: uuid.UUID | None = None,
    ip: str | None = None,
    ip_key: bytes | None = None,
    reason: Reason | None = None,
    template: Template | None = None,
    outbox_id: uuid.UUID | None = None,
    request_id: uuid.UUID | None = None,
) -> None:
    payload = event_payload(
        event,
        account_id=account_id,
        ip=ip,
        ip_key=ip_key,
        reason=reason,
        template=template,
        outbox_id=outbox_id,
        request_id=request_id,
    )
    logger.info(json.dumps(payload, separators=(",", ":")), extra={"auth_event": payload})
