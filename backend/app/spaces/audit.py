"""Audit entries, written in the transaction of the change they record (§5.7).

Insert-only, with no ``RETURNING`` (the runtime role cannot read the table). Values are IDs
and states: never a name, an email address or a token.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping, Sequence
from typing import Final, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

EntityType = Literal["space", "invitation", "wallet", "category", "transaction"]
Action = Literal["create", "update", "archive", "accept", "decline", "revoke", "reissue", "expire"]

_INSERT: Final = text(
    """
    INSERT INTO app.audit_log
        (id, space_id, entity_type, entity_id, action, actor_type, actor_profile_id,
         changed_fields, before, after)
    VALUES (:id, :space_id, :entity_type, :entity_id, :action, :actor_type, :actor,
            CAST(:changed_fields AS text[]), CAST(:before AS jsonb), CAST(:after AS jsonb))
    """
)


def record(
    session: Session,
    *,
    space_id: uuid.UUID,
    entity_type: EntityType,
    entity_id: uuid.UUID,
    action: Action,
    actor: uuid.UUID | None,
    changed_fields: Sequence[str] | None = None,
    before: Mapping[str, str] | None = None,
    after: Mapping[str, str] | None = None,
) -> None:
    """``actor=None`` records a system change (invitation expiry)."""
    session.execute(
        _INSERT,
        {
            "id": uuid.uuid4(),
            "space_id": space_id,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "action": action,
            "actor_type": "system" if actor is None else "user",
            "actor": actor,
            "changed_fields": None if changed_fields is None else list(changed_fields),
            "before": None if before is None else json.dumps(dict(before)),
            "after": None if after is None else json.dumps(dict(after)),
        },
    )
