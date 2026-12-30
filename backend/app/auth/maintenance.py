"""Maintenance pass (O20; T3 B3): bounded batches on the background worker's own engine.

* **Unverified accounts** created more than seven days ago (database time) are deleted,
  unless a verification link of theirs is still live and unexpired: a link requested late
  in the window keeps its promised 24 hours. (A link issued in the instant between this
  statement's snapshot and its row lock can still be lost; its holder gets the ordinary
  ``400`` and registers again.)
  Each batch locks its accounts with ``FOR UPDATE SKIP LOCKED`` (the account row first, as
  every account-changing transaction does), so an account that a request is working on
  (verification, reset) is skipped and retried by a later pass, and the condition is
  re-checked on the locked row: an account verified meanwhile is kept. The foreign keys
  inside ``app_auth`` cascade to its credential, tokens, outbox rows and (never present
  for an unverified account) sessions. Verified accounts are never deleted here; account
  deletion is M4.
* **Expired rate-limit windows** (``expires_at <= now()``).
* **Finished outbox rows** (``sent`` or ``dead``) older than seven days.
* **Spent email tokens** (consumed, superseded or expired) older than seven days; any
  outbox row still referring to one cascades with it (it could never be sent).
* **Ended sessions** (revoked, or past their absolute expiry) for more than 30 days.
* **Expired stored requests** (``app.auth.intake``) past their 24-hour expiry, address
  included; each one is recorded by an ``auth.request.failed`` event
  (``request_expired``) with its request ID: an accepted request never disappears silently.

Every batch is its own short transaction of at most ``BATCH_SIZE`` rows, and every target
row is claimed with ``SKIP LOCKED``: a pass never waits for request transactions, and
concurrent passes (several processes) work on disjoint rows.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Final

from sqlalchemy import Engine, TextClause, text

from app.auth import events

logger = logging.getLogger("pebble.auth.maintenance")

BATCH_SIZE: Final = 500
MAX_BATCHES_PER_TASK: Final = 20
UNVERIFIED_ACCOUNT_RETENTION: Final = timedelta(days=7)
FINISHED_OUTBOX_RETENTION: Final = timedelta(days=7)
SPENT_TOKEN_RETENTION: Final = timedelta(days=7)
ENDED_SESSION_RETENTION: Final = timedelta(days=30)

# Each batch is chosen and locked once, in a MATERIALIZED CTE. (Written as
# ``id IN (SELECT ... LIMIT n FOR UPDATE SKIP LOCKED)``, PostgreSQL may plan a nested-loop
# semi-join that re-runs the subquery for every outer row; rows already deleted by the
# statement are then skipped and LIMIT picks further rows, so a batch could exceed its
# bound. The maintenance tests caught exactly that.)
_PURGE_UNVERIFIED: Final = text(
    """
    WITH batch AS MATERIALIZED (
        SELECT u.id FROM app_auth.accounts AS u
        WHERE u.email_verified_at IS NULL
          AND u.created_at < pg_catalog.now() - pg_catalog.make_interval(secs => :retention)
          AND NOT EXISTS (
              SELECT 1 FROM app_auth.account_tokens AS t
              WHERE t.account_id = u.id AND t.purpose = 'email_verification'
                AND t.consumed_at IS NULL AND t.superseded_at IS NULL
                AND t.expires_at > pg_catalog.now()
          )
        ORDER BY u.created_at, u.id
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    )
    DELETE FROM app_auth.accounts AS a USING batch
    WHERE a.id = batch.id
      AND a.email_verified_at IS NULL
      AND a.created_at < pg_catalog.now() - pg_catalog.make_interval(secs => :retention)
    RETURNING a.id
    """
)

# A purged account was never verified, so its profile was never used: it goes too.
_PURGE_PROFILES: Final = text("SELECT app.purge_unused_profiles(CAST(:ids AS uuid[]))")

_PURGE_RATE_LIMITS: Final = text(
    """
    WITH batch AS MATERIALIZED (
        SELECT e.ctid AS row_ctid FROM app_auth.rate_limits AS e
        WHERE e.expires_at <= pg_catalog.now()
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    )
    DELETE FROM app_auth.rate_limits AS r USING batch
    WHERE r.ctid = batch.row_ctid AND r.expires_at <= pg_catalog.now()
    """
)

_PURGE_OUTBOX: Final = text(
    """
    WITH batch AS MATERIALIZED (
        SELECT f.id FROM app_auth.email_outbox AS f
        WHERE f.status IN ('sent', 'dead')
          AND f.created_at < pg_catalog.now() - pg_catalog.make_interval(secs => :retention)
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    )
    DELETE FROM app_auth.email_outbox AS o USING batch
    WHERE o.id = batch.id AND o.status IN ('sent', 'dead')
    """
)

_PURGE_TOKENS: Final = text(
    """
    WITH batch AS MATERIALIZED (
        SELECT s.id FROM app_auth.account_tokens AS s
        WHERE (s.consumed_at IS NOT NULL OR s.superseded_at IS NOT NULL
               OR s.expires_at <= pg_catalog.now())
          AND s.created_at < pg_catalog.now() - pg_catalog.make_interval(secs => :retention)
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    )
    DELETE FROM app_auth.account_tokens AS t USING batch WHERE t.id = batch.id
    """
)

_PURGE_SESSIONS: Final = text(
    """
    WITH batch AS MATERIALIZED (
        SELECT e.id FROM app_auth.sessions AS e
        WHERE e.revoked_at < pg_catalog.now() - pg_catalog.make_interval(secs => :retention)
           OR e.absolute_expires_at
              < pg_catalog.now() - pg_catalog.make_interval(secs => :retention)
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    )
    DELETE FROM app_auth.sessions AS s USING batch WHERE s.id = batch.id
    """
)

# Deletes stored requests past their 24-hour expiry and returns their IDs (one event each).
# A request a worker is processing is locked and skipped; its own transaction re-checks the
# expiry and does nothing.
_EXPIRE_REQUESTS: Final = text(
    """
    WITH batch AS MATERIALIZED (
        SELECT q.id FROM app_auth.auth_requests AS q
        WHERE q.expires_at <= pg_catalog.now()
        ORDER BY q.expires_at, q.id
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    )
    DELETE FROM app_auth.auth_requests AS r USING batch
    WHERE r.id = batch.id AND r.expires_at <= pg_catalog.now()
    RETURNING r.id
    """
)

# Tasks whose statement returns the IDs of expired requests, one event each.
_EXPIRY_TASKS: Final = frozenset({"expired_requests"})

TASKS: Final[dict[str, tuple[TextClause, timedelta | None]]] = {
    "unverified_accounts": (_PURGE_UNVERIFIED, UNVERIFIED_ACCOUNT_RETENTION),
    "rate_limits": (_PURGE_RATE_LIMITS, None),
    "outbox": (_PURGE_OUTBOX, FINISHED_OUTBOX_RETENTION),
    "tokens": (_PURGE_TOKENS, SPENT_TOKEN_RETENTION),
    "sessions": (_PURGE_SESSIONS, ENDED_SESSION_RETENTION),
    "expired_requests": (_EXPIRE_REQUESTS, None),
}


@dataclass
class MaintenanceReport:
    deleted: dict[str, int] = field(default_factory=dict)


def purge_batch(engine: Engine, task: str, *, batch_size: int = BATCH_SIZE) -> int:
    """One bounded batch of one task, in its own transaction. Returns the rows deleted."""
    statement, retention = TASKS[task]
    values: dict[str, object] = {"batch": batch_size}
    if retention is not None:
        values["retention"] = retention.total_seconds()
    with engine.begin() as connection:
        result = connection.execute(statement, values)
        if task == "unverified_accounts":
            purged = list(result.scalars())
            connection.execute(_PURGE_PROFILES, {"ids": purged})
            return len(purged)
        if task not in _EXPIRY_TASKS:
            return int(result.rowcount)
        expired = list(result.scalars())
    for request_id in expired:
        events.emit("auth.request.failed", reason="request_expired", request_id=request_id)
    return len(expired)


def run_maintenance(
    engine: Engine,
    *,
    batch_size: int = BATCH_SIZE,
    max_batches: int = MAX_BATCHES_PER_TASK,
) -> MaintenanceReport:
    """Every task, batch by batch, until a batch is short or ``max_batches`` is reached."""
    report = MaintenanceReport()
    for task in TASKS:
        total = 0
        for _ in range(max_batches):
            deleted = purge_batch(engine, task, batch_size=batch_size)
            total += deleted
            if deleted < batch_size:
                break
        report.deleted[task] = total
    if any(report.deleted.values()):
        logger.info(
            "maintenance pass: %s",
            ", ".join(f"{task}={count}" for task, count in report.deleted.items()),
        )
    return report
