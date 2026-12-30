"""Email-only registration, verification links and password creation (T3 B3; §6.1, §6.5, §6.6).

No password is accepted before control of the address is proven: registration takes only an
email address, and the account's first password is chosen by whoever holds the emailed link.
(When registration took a password, someone could register another person's address with a
password of their own, and the owner's click on the genuine link then activated it: account
pre-hijacking.)

**Registration** (``202`` with the same body whatever happened): ``accept_registration``
counts the attempt against the limits per email (3 per hour) and IP (10 per hour) and stores
the address in ``app_auth.auth_requests``, in one transaction, without reading any account
(``app.auth.intake.accept_email_request``). An invalid address gets ``422 invalid-email``,
which does not depend on existing accounts. The background worker then runs
``complete_registration``, in the transaction that also deletes the stored request:

* no account: ``INSERT ... ON CONFLICT ON CONSTRAINT accounts_email_key DO NOTHING`` (a
  uniqueness conflict never aborts the transaction, and a concurrent registration of the
  same address waits for the first one's commit, then takes an existing-account path). The
  new account is **pending**: ``email_verified_at`` is NULL and it has no credential. Its
  profile (``app.profiles``, same ID), a verification token and a ``verify_email`` intent are
  committed with it;
* a pending account: under the account lock, a new verification token (superseding the live
  one) and a ``verify_email`` intent, exactly as a resend;
* a verified account: under the account lock, an ``account_exists`` intent, unless one was
  queued in the last 24 hours (the per-account abuse limit; the per-email rate limit also
  applies);
* a disabled account: nothing.

**Link check** (``204`` or ``400 invalid-token``): ``check_verification_link`` tells the
page whether password creation can proceed, and nothing else: never the address. It is
read-only (apart from the rate-limit counter), so opening or scanning a link never uses it
up. It is advisory: everything is checked again when the password is created.

**Password creation** (``204``), the same shape as a reset completion:

1. the token's shape is checked (no database work for a malformed token);
2. the IP limit (30 per hour, shared with the link check) in its own committed transaction;
3. a short read transaction resolves the live token to its active, unverified account, then
   releases the connection; an unusable token gives ``400 invalid-token``;
4. on no connection: the O2 policy (``matches_email`` against that address), the HIBP check
   and the Argon2id hash; a refusal here leaves the token usable;
5. one final transaction: lock the account row first; it must still be active and
   unverified; consume the token conditionally (still live and unexpired now, after the
   lock); store the credential; set ``email_verified_at``; supersede an outstanding reset
   token. Any failure rolls all of it back.

An account therefore becomes verified only together with a credential chosen through the
link. An unverified account that already has a credential (created before registration
became email-only) gets it replaced, with the credential version incremented. The
"unverified" re-check means a verification link can never change a verified account's
password. Unknown, expired, consumed, superseded, wrong-purpose and malformed tokens, and
tokens of disabled, verified or deleted accounts, all give the same ``400``. Nothing here
signs in.

**Resend** (``202`` always): ``app.auth.intake.accept_email_request`` counts the attempt
against the limits per email (3 per hour) and IP (20 per hour) and stores the request, in
one transaction, without reading any account. The worker then runs
``issue_verification_resend``: only for an existing, active, unverified account, under the
account lock, it supersedes the live verification token, issues a new one and queues a
``verify_email`` intent. Unknown, verified and disabled accounts get nothing.
"""

from __future__ import annotations

import uuid
from typing import Final

from sqlalchemy import Connection, Engine, text

from app.auth import events, rate_limit
from app.auth.common import (
    accept_new_password,
    consume_limit,
    hash_new_password,
    invalid_email,
    invalid_token,
)
from app.auth.credentials import replace_password
from app.auth.crypto import is_well_formed_token, token_digest
from app.auth.email_tokens import (
    account_exists_recently_queued,
    consume_token,
    enqueue,
    issue_token,
    supersede_tokens,
)
from app.auth.intake import RequestOutcome, accept_email_request
from app.auth.runtime import AuthRuntime
from app.auth.sessions import lock_account

_INSERT_ACCOUNT: Final = text(
    """
    INSERT INTO app_auth.accounts (id, email, status, created_at, updated_at)
    VALUES (:id, CAST(:email AS public.citext), 'active', pg_catalog.now(), pg_catalog.now())
    ON CONFLICT ON CONSTRAINT accounts_email_key DO NOTHING
    RETURNING id
    """
)

# M4: the profile is created with the account. The worker has no request identity, so this
# narrow function does it (the RLS policies let nobody insert a profile).
_REGISTER_PROFILE: Final = text("SELECT app.register_profile(:id)")

_ACCOUNT_BY_EMAIL: Final = text(
    "SELECT a.id FROM app_auth.accounts AS a WHERE a.email = CAST(:email AS public.citext)"
)

_LIVE_VERIFICATION_TOKEN: Final = text(
    """
    SELECT t.account_id, a.email::text AS email
    FROM app_auth.account_tokens AS t
    JOIN app_auth.accounts AS a ON a.id = t.account_id
    WHERE t.token_hash = :token_hash AND t.purpose = 'email_verification'
      AND t.consumed_at IS NULL AND t.superseded_at IS NULL
      AND t.expires_at > pg_catalog.now()
      AND a.status = 'active' AND a.email_verified_at IS NULL
    """
)

_VERIFY_ACCOUNT: Final = text(
    "UPDATE app_auth.accounts"
    " SET email_verified_at = pg_catalog.now(), updated_at = pg_catalog.now()"
    " WHERE id = :account_id"
)


def accept_registration(engine: Engine, runtime: AuthRuntime, *, email: str, ip: str) -> uuid.UUID:
    """Count the attempt and store the request. Returns the stored request's ID.

    No account is read: the work is the same for every address.
    """
    request_id = accept_email_request(engine, runtime, "registration", email=email, ip=ip)
    if request_id is None:
        raise invalid_email()
    return request_id


def complete_registration(
    connection: Connection, email_token_key: bytes, canonical: str
) -> RequestOutcome:
    """In the worker's transaction: create a pending account, or act on the existing one."""
    created = connection.execute(
        _INSERT_ACCOUNT, {"id": uuid.uuid4(), "email": canonical}
    ).one_or_none()
    if created is not None:
        connection.execute(_REGISTER_PROFILE, {"id": created.id})
        _send_link(connection, email_token_key, created.id)
        return RequestOutcome("auth.registration.accepted", "new_account", created.id)
    # A new statement, so it sees the row a concurrent registration just committed.
    row = connection.execute(_ACCOUNT_BY_EMAIL, {"email": canonical}).one_or_none()
    if row is None:
        # Deleted (purged) in between: nothing to notify.
        return RequestOutcome("auth.registration.accepted", "existing_account", None)
    locked = lock_account(connection, row.id)
    if locked is not None and locked.status == "active":
        if not locked.email_verified:
            _send_link(connection, email_token_key, row.id)
            return RequestOutcome("auth.registration.accepted", "token_issued", row.id)
        if not account_exists_recently_queued(connection, row.id):
            enqueue(connection, row.id, "account_exists")
    return RequestOutcome("auth.registration.accepted", "existing_account", row.id)


def _send_link(connection: Connection, email_token_key: bytes, account_id: uuid.UUID) -> None:
    """Issue a verification token (superseding the live one) and queue its email. The caller
    holds the account lock, or created the account in this transaction."""
    token = issue_token(connection, email_token_key, account_id, "email_verification")
    enqueue(connection, account_id, "verify_email", token)


def _live_link(engine: Engine, runtime: AuthRuntime, token: str, ip: str) -> tuple[uuid.UUID, str]:
    """Steps 1 to 3: the account and address of a usable verification token."""
    if not is_well_formed_token(token):
        raise invalid_token()
    consume_limit(engine, runtime, "email_verification", rate_limit.subjects(ip=ip), ip=ip)
    with engine.begin() as connection:
        row = connection.execute(
            _LIVE_VERIFICATION_TOKEN, {"token_hash": token_digest(token)}
        ).one_or_none()
    if row is None:
        raise invalid_token()
    return row.account_id, row.email


def check_verification_link(engine: Engine, runtime: AuthRuntime, *, token: str, ip: str) -> None:
    """Whether password creation can proceed with this token. Consumes nothing and returns
    nothing: the address is never disclosed."""
    _live_link(engine, runtime, token, ip)


def create_password(
    engine: Engine, runtime: AuthRuntime, *, token: str, password: str, ip: str
) -> uuid.UUID:
    """Consume a verification token, store the account's password and mark the address
    verified, all together or not at all; the account ID."""
    account_id, email = _live_link(engine, runtime, token, ip)

    normalized = accept_new_password(runtime, password, email)
    password_hash = hash_new_password(runtime, normalized)

    with engine.begin() as connection:
        locked = lock_account(connection, account_id)
        if locked is None or locked.status != "active" or locked.email_verified:
            raise invalid_token()
        if not consume_token(connection, token_digest(token), "email_verification", account_id):
            raise invalid_token()
        replace_password(connection, account_id, password_hash)
        connection.execute(_VERIFY_ACCOUNT, {"account_id": account_id})
        # The consumed token was the only live verification token (account_tokens_live_key).
        supersede_tokens(connection, account_id, "password_reset")
    events.emit(
        "auth.verification.completed",
        account_id=account_id,
        ip=ip,
        ip_key=runtime.rate_limit_key,
    )
    return account_id


def issue_verification_resend(
    connection: Connection, email_token_key: bytes, canonical: str
) -> RequestOutcome:
    """In the worker's transaction: a new verification token when the account exists, is
    active and unverified."""
    row = connection.execute(_ACCOUNT_BY_EMAIL, {"email": canonical}).one_or_none()
    if row is None:
        return RequestOutcome("auth.verification.requested", "unknown_account", None)
    locked = lock_account(connection, row.id)
    if locked is None or locked.status != "active" or locked.email_verified:
        return RequestOutcome("auth.verification.requested", "ineligible_account", row.id)
    _send_link(connection, email_token_key, row.id)
    return RequestOutcome("auth.verification.requested", "token_issued", row.id)
