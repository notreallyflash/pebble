"""Email verification and password reset tokens (N2, O6) and outbox intents.

Issuance (caller holds ``lock_account`` for the account in this transaction, so concurrent
issuance for one account is serialised):

1. supersede the account's live token of the purpose (``superseded_at = now()``);
2. insert a new row with a fresh random seed and SHA-256 of the derived token, expiring at
   ``now() + lifetime`` (database time): 24 hours for verification, 30 minutes for reset.

The partial unique index ``account_tokens_live_key`` (one live token per account and
purpose) stays as the final invariant behind the lock.

The derived token exists only in memory, to compute its digest here and to build the link
in the dispatcher. It is never stored, logged or returned.

Consumption is one conditional update (``consumed_at IS NULL AND superseded_at IS NULL AND
expires_at > now()``) under the account lock; of two concurrent consumers exactly one gets a
row back.

Outbox intents are inserted in the same transaction as the state they describe. Templates
and token purposes are paired here and checked again by the dispatcher:
``verify_email`` needs an ``email_verification`` token, ``reset_password`` a
``password_reset`` token, and ``account_exists`` and ``password_changed`` carry no token.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Final

from sqlalchemy import Connection, text

from app.auth.crypto import EmailTokenPurpose, derive_email_token, new_seed, token_digest
from app.auth.events import Template

TOKEN_LIFETIMES: Final[Mapping[EmailTokenPurpose, timedelta]] = {
    "email_verification": timedelta(hours=24),
    "password_reset": timedelta(minutes=30),
}
TEMPLATE_PURPOSE: Final[Mapping[Template, EmailTokenPurpose | None]] = {
    "verify_email": "email_verification",
    "reset_password": "password_reset",
    "account_exists": None,
    "password_changed": None,
}
# At most one account_exists notification per account in this period (registration abuse).
ACCOUNT_EXISTS_INTERVAL: Final = timedelta(hours=24)


@dataclass(frozen=True, slots=True)
class IssuedToken:
    id: uuid.UUID
    purpose: EmailTokenPurpose


class TemplateMismatchError(ValueError):
    """A template was paired with the wrong token purpose (never sent)."""


_SUPERSEDE: Final = text(
    """
    UPDATE app_auth.account_tokens SET superseded_at = pg_catalog.now()
    WHERE account_id = :account_id AND purpose = :purpose
      AND consumed_at IS NULL AND superseded_at IS NULL
    """
)

_INSERT_TOKEN: Final = text(
    """
    INSERT INTO app_auth.account_tokens
        (id, account_id, purpose, seed, token_hash, created_at, expires_at)
    VALUES (:id, :account_id, :purpose, :seed, :token_hash, pg_catalog.now(),
            pg_catalog.now() + pg_catalog.make_interval(secs => :lifetime))
    """
)


def supersede_tokens(
    connection: Connection, account_id: uuid.UUID, purpose: EmailTokenPurpose
) -> int:
    """Supersede the live token of ``purpose``. The caller holds the account lock."""
    return connection.execute(_SUPERSEDE, {"account_id": account_id, "purpose": purpose}).rowcount


def issue_token(
    connection: Connection, key: bytes, account_id: uuid.UUID, purpose: EmailTokenPurpose
) -> IssuedToken:
    """Supersede the live token and insert a new one. The caller holds the account lock."""
    supersede_tokens(connection, account_id, purpose)
    seed = new_seed()
    token_id = uuid.uuid4()
    connection.execute(
        _INSERT_TOKEN,
        {
            "id": token_id,
            "account_id": account_id,
            "purpose": purpose,
            "seed": seed,
            "token_hash": token_digest(derive_email_token(key, purpose, seed)),
            "lifetime": TOKEN_LIFETIMES[purpose].total_seconds(),
        },
    )
    return IssuedToken(token_id, purpose)


_CONSUME: Final = text(
    """
    UPDATE app_auth.account_tokens SET consumed_at = pg_catalog.now()
    WHERE token_hash = :token_hash AND purpose = :purpose AND account_id = :account_id
      AND consumed_at IS NULL AND superseded_at IS NULL AND expires_at > pg_catalog.now()
    RETURNING id
    """
)


def consume_token(
    connection: Connection, token_hash: bytes, purpose: EmailTokenPurpose, account_id: uuid.UUID
) -> bool:
    """Consume a live, unexpired token of the account. The caller holds the account lock."""
    row = connection.execute(
        _CONSUME, {"token_hash": token_hash, "purpose": purpose, "account_id": account_id}
    ).one_or_none()
    return row is not None


@dataclass(frozen=True, slots=True)
class OutboxIntent:
    id: uuid.UUID
    template: Template
    token_id: uuid.UUID | None = field(default=None)


_ENQUEUE: Final = text(
    """
    INSERT INTO app_auth.email_outbox (id, account_id, template, token_id)
    VALUES (:id, :account_id, :template, :token_id)
    """
)


def enqueue(
    connection: Connection,
    account_id: uuid.UUID,
    template: Template,
    token: IssuedToken | None = None,
) -> OutboxIntent:
    """Queue an email in the caller's transaction; it commits or rolls back with it."""
    expected = TEMPLATE_PURPOSE[template]
    if (token.purpose if token is not None else None) != expected:
        raise TemplateMismatchError(f"template {template!r} needs token purpose {expected!r}")
    intent = OutboxIntent(uuid.uuid4(), template, token.id if token is not None else None)
    connection.execute(
        _ENQUEUE,
        {
            "id": intent.id,
            "account_id": account_id,
            "template": template,
            "token_id": intent.token_id,
        },
    )
    return intent


_RECENT_ACCOUNT_EXISTS: Final = text(
    """
    SELECT EXISTS (
        SELECT 1 FROM app_auth.email_outbox
        WHERE account_id = :account_id AND template = 'account_exists'
          AND created_at > pg_catalog.now() - pg_catalog.make_interval(secs => :interval)
    )
    """
)


def account_exists_recently_queued(connection: Connection, account_id: uuid.UUID) -> bool:
    return bool(
        connection.execute(
            _RECENT_ACCOUNT_EXISTS,
            {"account_id": account_id, "interval": ACCOUNT_EXISTS_INTERVAL.total_seconds()},
        ).scalar_one()
    )
