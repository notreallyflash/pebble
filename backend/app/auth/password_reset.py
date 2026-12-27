"""Password reset request and completion (T3 B3; §6.1, §6.5, O6).

**Request** (``202`` always): ``app.auth.intake.accept_email_request`` counts the attempt
against the limits per email (3 per hour) and IP (20 per hour) and stores the request, in
one transaction, without reading any account: the same work for every address. The
background worker then runs ``issue_password_reset``: only for an existing, active account,
under the account lock, the live reset token is superseded, a new one (30 minutes) issued
and a ``reset_password`` intent queued. Unknown and disabled accounts get nothing.
Unverified accounts do get a link: completing a reset proves control of the address
(squatting protection, §6.1).

Measured when the issuing transaction still ran in the request, a known address took 9 to
14 ms longer than an unknown one (lock, token and outbox writes against one read), which
was distinguishable (P(slower) 0.87 to 0.94).

**Completion** (``204``), N3 with a token instead of a session:

1. the token's shape is checked (no database work for a malformed token);
2. the IP limit (30 per hour) in its own committed transaction;
3. a short read transaction resolves the live token to its account and address, then
   releases the connection; an unusable token gives ``400 invalid-token``;
4. on no connection: the O2 policy (``matches_email`` against that address), the HIBP check
   and the Argon2id hash;
5. one final transaction: lock the account row first; consume the token conditionally (it
   must still be live and unexpired now, after the lock); replace the password and increment
   the credential version; mark the address verified; supersede the other outstanding reset
   and verification tokens; revoke every session (``password_reset``); queue a
   ``password_changed`` notice, unless this is the account's first password (a pending
   registration, ``app.auth.registration``: nothing was changed). Any failure rolls all of
   it back.

Of two concurrent completions with one token, the second waits for the account lock and
then finds the token consumed. A sign-in verified against the old password fails its own
final re-check (credential version). Completion never signs in.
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
    invalid_token,
)
from app.auth.credentials import replace_password
from app.auth.crypto import is_well_formed_token, token_digest
from app.auth.email_tokens import consume_token, enqueue, issue_token, supersede_tokens
from app.auth.intake import RequestOutcome
from app.auth.runtime import AuthRuntime
from app.auth.sessions import lock_account, revoke_account_sessions

_ACCOUNT_BY_EMAIL: Final = text(
    "SELECT a.id FROM app_auth.accounts AS a WHERE a.email = CAST(:email AS public.citext)"
)

_LIVE_RESET_TOKEN: Final = text(
    """
    SELECT t.account_id, a.email::text AS email
    FROM app_auth.account_tokens AS t
    JOIN app_auth.accounts AS a ON a.id = t.account_id
    WHERE t.token_hash = :token_hash AND t.purpose = 'password_reset'
      AND t.consumed_at IS NULL AND t.superseded_at IS NULL
      AND t.expires_at > pg_catalog.now()
      AND a.status = 'active'
    """
)

_MARK_VERIFIED: Final = text(
    "UPDATE app_auth.accounts"
    " SET email_verified_at = COALESCE(email_verified_at, pg_catalog.now()),"
    " updated_at = pg_catalog.now()"
    " WHERE id = :account_id"
)


def issue_password_reset(
    connection: Connection, email_token_key: bytes, canonical: str
) -> RequestOutcome:
    """In the worker's transaction: issue a reset token and queue the email when the
    address has an active account."""
    row = connection.execute(_ACCOUNT_BY_EMAIL, {"email": canonical}).one_or_none()
    if row is None:
        return RequestOutcome("auth.reset.requested", "unknown_account", None)
    locked = lock_account(connection, row.id)
    if locked is None or locked.status != "active":
        return RequestOutcome("auth.reset.requested", "ineligible_account", row.id)
    token = issue_token(connection, email_token_key, row.id, "password_reset")
    enqueue(connection, row.id, "reset_password", token)
    return RequestOutcome("auth.reset.requested", "token_issued", row.id)


def complete_password_reset(
    engine: Engine, runtime: AuthRuntime, *, token: str, password: str, ip: str
) -> uuid.UUID:
    if not is_well_formed_token(token):
        raise invalid_token()
    consume_limit(engine, runtime, "password_reset_completion", rate_limit.subjects(ip=ip), ip=ip)
    digest = token_digest(token)

    with engine.begin() as connection:
        row = connection.execute(_LIVE_RESET_TOKEN, {"token_hash": digest}).one_or_none()
    if row is None:
        raise invalid_token()
    account_id: uuid.UUID = row.account_id

    normalized = accept_new_password(runtime, password, row.email)
    password_hash = hash_new_password(runtime, normalized)

    with engine.begin() as connection:
        locked = lock_account(connection, account_id)
        if locked is None or locked.status != "active":
            raise invalid_token()
        if not consume_token(connection, digest, "password_reset", account_id):
            raise invalid_token()
        version = replace_password(connection, account_id, password_hash)
        connection.execute(_MARK_VERIFIED, {"account_id": account_id})
        supersede_tokens(connection, account_id, "password_reset")
        supersede_tokens(connection, account_id, "email_verification")
        revoked = revoke_account_sessions(connection, account_id, "password_reset")
        if version != 1:  # version 1: the account had no password before
            enqueue(connection, account_id, "password_changed")
    events.emit("auth.reset.completed", account_id=account_id, ip=ip, ip_key=runtime.rate_limit_key)
    if revoked:
        events.emit("auth.session.revoked", account_id=account_id, reason="password_reset")
    return account_id
