"""Idempotency contract helpers (docs/architecture/system-architecture.md#idempotency-contract).

Re-applied from the reviewed A3 module and adapted for SQLAlchemy in T2. No table uses it yet;
the first creates arrive with the M4 foundation.

* ``request_hash``: SHA-256 of the canonical JSON of the normalised request. The canonical
  document is ``{"body": <validated fields>, "path": <path parameters>}``, so the target
  resource (for example ``space_id`` from the URL) is always part of the hash and a body field
  can never collide with a path parameter. ``client_request_id`` itself is excluded.
* ``insert_or_replay``: the create flow for a table with ``UNIQUE (<actor>, client_request_id)``:

  =====================================  ===============================================
  New key                                insert, ``201``
  Same key, same normalised request      ``200`` replay, ``Idempotent-Replayed: true``
  Same key, different request            ``409`` ``idempotency-key-reuse``
  Concurrent identical requests          one insert wins; the loser hits the unique
                                         constraint, re-reads and replays
  =====================================  ===============================================

  The insert runs in a SAVEPOINT (``Session.begin_nested()``). A unique violation is treated as
  a replay only when the violated constraint is the table's named idempotency constraint; any
  other unique violation (for example a natural key such as one pending invitation per email,
  which maps to ``invitation-pending`` or ``already-exists``) propagates unchanged.

* **Audit:** the audit record is written inside ``insert`` (the same savepoint as the row), so
  a replay, or a lost race whose savepoint is rolled back, leaves no audit record (§5.7).
* **Actor:** ``insert`` and ``find_existing`` close over the verified caller from the session
  layer, never a value from the request.
* **Caller contract: authorisation comes first.** The helper performs no authorisation of its
  own. A replay returns a stored record, so the caller must authenticate the user and check
  the target resource (for example active membership and role in ``space_id``) BEFORE
  calling it, exactly as for a new create. ``find_existing`` must look up by (verified actor,
  key) only, within the request transaction (so RLS applies). The helper touches the session
  only through ``begin_nested()``.
* **Open product decision (not decided in T2):** if the original row is no longer visible to
  the caller (for example under RLS after the caller lost membership), a conflicting insert
  can find nothing to replay. ``ReplayTargetUnavailable`` is raised and the request fails as
  an internal error until the product owner decides the response (M4 foundation).
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Final, Protocol
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from app.errors import Problem
from app.money import format_decimal

IDEMPOTENT_REPLAY_HEADER: Final = "Idempotent-Replayed"
IDEMPOTENCY_KEY_FIELD: Final = "client_request_id"
UNIQUE_VIOLATION: Final = "23505"


class CanonicalizationError(TypeError):
    """The payload contains a value with no canonical form (for example a float)."""


def _normalise(value: Any) -> Any:
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, float):
        raise CanonicalizationError("floats are not allowed; use Decimal")
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        return format_decimal(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise CanonicalizationError("naive datetimes are not allowed")
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Enum):
        return _normalise(value.value)
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise CanonicalizationError("object keys must be strings")
            out[key] = _normalise(item)
        return out
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        return [_normalise(item) for item in value]
    raise CanonicalizationError(f"no canonical form for {type(value).__name__}")


def canonical_json(document: Mapping[str, Any]) -> bytes:
    """Deterministic JSON: sorted keys, no whitespace, decimals as normalised strings."""
    return json.dumps(
        _normalise(document),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def canonical_request(body: Mapping[str, Any], *, path_params: Mapping[str, Any]) -> dict[str, Any]:
    """The normalised request: validated body fields plus the path parameters.

    ``path_params`` is required (pass ``{}`` explicitly when a route has none), so no create
    endpoint can forget the target resource.
    """
    if IDEMPOTENCY_KEY_FIELD in body:
        raise ValueError(f"{IDEMPOTENCY_KEY_FIELD} must be excluded from the hashed payload")
    return {"body": dict(body), "path": dict(path_params)}


def request_hash(body: Mapping[str, Any], *, path_params: Mapping[str, Any]) -> bytes:
    """SHA-256 of the canonical request (32 bytes, stored as ``client_request_hash BYTEA``)."""
    return hashlib.sha256(canonical_json(canonical_request(body, path_params=path_params))).digest()


@dataclass(frozen=True, slots=True)
class CreateResult[T]:
    record: T
    replayed: bool

    @property
    def status_code(self) -> int:
        return 200 if self.replayed else 201

    @property
    def headers(self) -> dict[str, str]:
        return {IDEMPOTENT_REPLAY_HEADER: "true"} if self.replayed else {}


def idempotency_key_reuse() -> Problem:
    return Problem(
        409,
        "idempotency-key-reuse",
        "Idempotency key reused",
        "This client_request_id was already used with a different request.",
    )


class ReplayTargetUnavailable(RuntimeError):
    """The key's original row exists but cannot be read back (open product decision)."""


def is_unique_violation_on(error: IntegrityError, constraint: str) -> bool:
    """True only for a unique violation on exactly ``constraint``."""
    original = error.orig
    if getattr(original, "sqlstate", None) != UNIQUE_VIOLATION:
        return False
    diagnostic = getattr(original, "diag", None)
    return getattr(diagnostic, "constraint_name", None) == constraint


def replay[T](existing: tuple[T, bytes], payload_hash: bytes) -> CreateResult[T]:
    """The answer to a key that was used before: the stored record for the same request,
    ``409 idempotency-key-reuse`` for another one."""
    record, stored_hash = existing
    if not hmac.compare_digest(stored_hash, payload_hash):
        raise idempotency_key_reuse()
    return CreateResult(record, replayed=True)


class SavepointSession(Protocol):
    """The part of ``sqlalchemy.orm.Session`` the helper needs."""

    def begin_nested(self) -> Any: ...


def insert_or_replay[T](
    session: SavepointSession,
    *,
    key_constraint: str,
    payload_hash: bytes,
    insert: Callable[[], T],
    find_existing: Callable[[], tuple[T, bytes] | None],
) -> CreateResult[T]:
    """Run one idempotent create inside the request transaction.

    ``insert`` adds and flushes the row (with the key, ``payload_hash`` and its audit record);
    it runs inside a savepoint, so a failed insert leaves the request transaction usable.
    ``find_existing`` returns the stored row and its stored hash for (actor, key), including a
    soft-deleted row.
    """
    if not key_constraint:
        raise ValueError("key_constraint must name the (actor, client_request_id) constraint")
    existing = find_existing()
    if existing is None:
        try:
            with session.begin_nested():
                record = insert()
        except IntegrityError as error:
            if not is_unique_violation_on(error, key_constraint):
                raise
            existing = find_existing()  # a concurrent request with the same key won
            if existing is None:
                raise ReplayTargetUnavailable(
                    "idempotency key already used, but the original record is not visible"
                ) from error
        else:
            return CreateResult(record, replayed=False)
    return replay(existing, payload_hash)
