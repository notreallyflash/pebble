"""Categories: what an income or an expense was for (docs/architecture/m5-slice-2-decisions.md).

* **Seeded** (C11 to C14, C45): every space gets the same sixteen categories in the
  transaction that creates it. Seeding is not a financial record: it does not lock the
  space's currency.
* **Managed by the Owner** (C15, C42 to C46): add, rename, archive. Nothing is deleted and
  nothing is restored. Active names are unique per space and kind without regard to case,
  and each kind keeps one active category; the database decides both, so two simultaneous
  requests cannot both succeed.
* **Listed for every member** (C17, C47, C52): per kind, the caller's four most recently used
  categories first, then catalogue order.
* **Audit entries** carry IDs and states, never a name.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any, Final, Literal

from sqlalchemy import Row, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import Problem
from app.finance.currency import space_archived
from app.idempotency import CreateResult, insert_or_replay, is_unique_violation_on, request_hash
from app.spaces import audit
from app.spaces.access import SpaceAccess, not_found, stale_version

Kind = Literal["expense", "income"]
KINDS: Final[tuple[Kind, ...]] = ("expense", "income")
GENERIC_ICON: Final = "generic"
RECENT_PER_KIND: Final = 4

# (kind, position, name, domain_key, icon_key): section 5.1 of the decisions. The migration
# that backfilled existing spaces (c7e1a4d95b38) holds its own fixed copy; a unit test
# compares the two.
SEEDED: Final[tuple[tuple[Kind, int, str, str, str], ...]] = (
    ("expense", 1, "Groceries", "groceries", "basket"),
    ("expense", 2, "Eating out", "eating_out", "utensils"),
    ("expense", 3, "Transport", "transport", "bus"),
    ("expense", 4, "Housing", "housing", "home"),
    ("expense", 5, "Bills and subscriptions", "bills", "receipt"),
    ("expense", 6, "Health and personal care", "health", "heart"),
    ("expense", 7, "Shopping", "shopping", "bag"),
    ("expense", 8, "Entertainment", "entertainment", "ticket"),
    ("expense", 9, "Education", "education", "book"),
    ("expense", 10, "Travel", "travel", "plane"),
    ("expense", 11, "Gifts and donations", "gifts", "gift"),
    ("expense", 12, "Other expenses", "other_expenses", "dots"),
    ("income", 1, "Salary or wages", "salary", "briefcase"),
    ("income", 2, "Allowance", "allowance", "wallet"),
    ("income", 3, "Gifts received", "gifts_received", "gift"),
    ("income", 4, "Other income", "other_income", "dots"),
)

NAME_INDEX: Final = "categories_active_name_key"
LAST_ACTIVE_CONSTRAINT: Final = "categories_last_active"
CHECK_VIOLATION: Final = "23514"

_COLUMNS: Final = """
    c.id, c.space_id, c.kind, c.name, c.domain_key, c.icon_key, c.position,
    c.archived_at IS NOT NULL AS archived, c.version, c.created_at, c.client_request_hash
"""
_GET: Final = text(
    f"SELECT {_COLUMNS}, FALSE AS recently_used FROM app.categories AS c"  # noqa: S608
    " WHERE c.space_id = :space_id AND c.id = :category_id"
)
_GET_BY_KEY: Final = text(
    f"SELECT {_COLUMNS}, FALSE AS recently_used FROM app.categories AS c"  # noqa: S608
    " WHERE c.created_by = :caller AND c.client_request_id = :key"
)
# C47: the caller's latest use of each category, ranked within its kind among the active
# ones, so an archived category never takes one of the four places. C52: the rest in
# catalogue order (a seeded row has a position, an added one has none and follows).
_LIST: Final = text(
    f"""
    WITH used AS (
        SELECT DISTINCT ON (t.category_id) t.category_id, t.created_at, t.id
        FROM app.transactions AS t
        WHERE t.space_id = :space_id AND t.created_by = :caller
        ORDER BY t.category_id, t.created_at DESC, t.id DESC
    ), ranked AS (
        SELECT u.category_id,
               pg_catalog.row_number() OVER (
                   PARTITION BY c.kind ORDER BY u.created_at DESC, u.id DESC
               ) AS recent_rank
        FROM used AS u JOIN app.categories AS c ON c.id = u.category_id
        WHERE c.space_id = :space_id AND c.archived_at IS NULL
    )
    SELECT {_COLUMNS}, r.recent_rank IS NOT NULL AS recently_used
    FROM app.categories AS c
    LEFT JOIN ranked AS r ON r.category_id = c.id AND r.recent_rank <= :recent
    WHERE c.space_id = :space_id AND c.archived_at IS NULL
    ORDER BY c.kind, r.recent_rank NULLS LAST, c.position NULLS LAST, c.created_at, c.id
    """  # noqa: S608
)
_SEED: Final = text(
    """
    INSERT INTO app.categories
        (id, space_id, kind, name, domain_key, icon_key, position, created_by)
    VALUES (pg_catalog.gen_random_uuid(), :space_id, :kind, :name, :domain_key, :icon_key,
            :position, :caller)
    """
)
_INSERT: Final = text(
    """
    INSERT INTO app.categories
        (id, space_id, kind, name, icon_key, created_by, client_request_id,
         client_request_hash)
    VALUES (:id, :space_id, :kind, :name, :icon_key, :caller, :key, :hash)
    """
)
_RENAME: Final = text(
    """
    UPDATE app.categories SET name = :name, updated_by = :caller, version = version + 1,
        updated_at = pg_catalog.now()
    WHERE id = :category_id AND space_id = :space_id AND version = :version
      AND archived_at IS NULL
    """
)
_ARCHIVE: Final = text(
    """
    UPDATE app.categories SET archived_at = pg_catalog.now(), archived_by = :caller,
        updated_by = :caller, version = version + 1, updated_at = pg_catalog.now()
    WHERE id = :category_id AND space_id = :space_id AND archived_at IS NULL
    """
)


def name_taken() -> Problem:
    return Problem(
        409,
        "category-name-taken",
        "A category with this name already exists",
        "Active categories of one type have different names, whatever the letter case.",
    )


def category_archived() -> Problem:
    return Problem(409, "category-archived", "This category is archived")


def last_active_category() -> Problem:
    return Problem(
        409,
        "last-active-category",
        "The last category of its type cannot be archived",
        "A space keeps at least one active income and one active expense category.",
    )


def _is_last_active_refusal(error: IntegrityError) -> bool:
    original = error.orig
    diagnostic = getattr(original, "diag", None)
    return (
        getattr(original, "sqlstate", None) == CHECK_VIOLATION
        and getattr(diagnostic, "constraint_name", None) == LAST_ACTIVE_CONSTRAINT
    )


def seed(session: Session, caller: uuid.UUID, space_id: uuid.UUID) -> None:
    """Give a space that was just created its sixteen categories (C13), in the transaction
    that creates it. ``caller`` is already its Owner. No audit entry and no currency lock."""
    session.execute(
        _SEED,
        [
            {
                "space_id": space_id,
                "caller": caller,
                "kind": kind,
                "position": position,
                "name": name,
                "domain_key": domain_key,
                "icon_key": icon_key,
            }
            for kind, position, name, domain_key, icon_key in SEEDED
        ],
    )


def list_categories(
    session: Session, caller: uuid.UUID, space: SpaceAccess
) -> dict[Kind, list[Row[Any]]]:
    """The active categories per kind, in the order a picker shows them. The caller passed
    ``require_member``."""
    rows: Sequence[Row[Any]] = session.execute(
        _LIST, {"space_id": space.space_id, "caller": caller, "recent": RECENT_PER_KIND}
    ).all()
    return {kind: [row for row in rows if row.kind == kind] for kind in KINDS}


def get_category(session: Session, space: SpaceAccess, category_id: uuid.UUID) -> Row[Any]:
    """One category of the space, archived or not."""
    row = session.execute(
        _GET, {"space_id": space.space_id, "category_id": category_id}
    ).one_or_none()
    if row is None:
        raise not_found()
    return row


def create_category(
    session: Session,
    caller: uuid.UUID,
    space: SpaceAccess,
    *,
    key: uuid.UUID,
    kind: Kind,
    name: str,
) -> CreateResult[Row[Any]]:
    """Add a category. The caller passed ``require_owner``."""
    if space.archived:
        raise space_archived()
    payload_hash = request_hash(
        {"kind": kind, "name": name}, path_params={"space_id": space.space_id}
    )

    def find_existing() -> tuple[Row[Any], bytes] | None:
        row = session.execute(_GET_BY_KEY, {"caller": caller, "key": key}).one_or_none()
        return None if row is None else (row, bytes(row.client_request_hash))

    def insert() -> Row[Any]:
        category_id = uuid.uuid4()
        session.execute(
            _INSERT,
            {
                "id": category_id,
                "space_id": space.space_id,
                "kind": kind,
                "name": name,
                "icon_key": GENERIC_ICON,  # C46: no request sets a key
                "caller": caller,
                "key": key,
                "hash": payload_hash,
            },
        )
        audit.record(
            session,
            space_id=space.space_id,
            entity_type="category",
            entity_id=category_id,
            action="create",
            actor=caller,
            after={"kind": kind},
        )
        return get_category(session, space, category_id)

    try:
        return insert_or_replay(
            session,
            key_constraint="categories_client_request_key",
            payload_hash=payload_hash,
            insert=insert,
            find_existing=find_existing,
        )
    except IntegrityError as error:
        if is_unique_violation_on(error, NAME_INDEX):
            raise name_taken() from None
        raise


def rename_category(
    session: Session,
    caller: uuid.UUID,
    space: SpaceAccess,
    category_id: uuid.UUID,
    *,
    version: int,
    name: str,
) -> Row[Any]:
    """Rename a category; its keys stay. The caller passed ``require_owner``. A name equal
    to the stored one is not a change: nothing is written."""
    if space.archived:
        raise space_archived()
    row = get_category(session, space, category_id)
    if row.archived:
        raise category_archived()
    if row.version != version:
        raise stale_version()
    if row.name == name:
        return row
    try:
        with session.begin_nested():
            updated = session.execute(
                _RENAME,
                {
                    "category_id": category_id,
                    "space_id": space.space_id,
                    "version": version,
                    "caller": caller,
                    "name": name,
                },
            ).rowcount  # type: ignore[attr-defined]
    except IntegrityError as error:
        if is_unique_violation_on(error, NAME_INDEX):
            raise name_taken() from None
        raise
    if updated != 1:  # renamed or archived meanwhile
        raise stale_version()
    audit.record(
        session,
        space_id=space.space_id,
        entity_type="category",
        entity_id=category_id,
        action="update",
        actor=caller,
        changed_fields=["name"],
    )
    return get_category(session, space, category_id)


def archive_category(
    session: Session, caller: uuid.UUID, space: SpaceAccess, category_id: uuid.UUID
) -> Row[Any]:
    """Archive a category. The caller passed ``require_owner``. Archiving an archived
    category is the same success and writes nothing."""
    if space.archived:
        raise space_archived()
    row = get_category(session, space, category_id)
    if row.archived:
        return row
    try:
        with session.begin_nested():
            updated = session.execute(
                _ARCHIVE,
                {"category_id": category_id, "space_id": space.space_id, "caller": caller},
            ).rowcount  # type: ignore[attr-defined]
    except IntegrityError as error:
        if _is_last_active_refusal(error):
            raise last_active_category() from None
        raise
    if updated == 1:  # otherwise another request archived it meanwhile: same success
        audit.record(
            session,
            space_id=space.space_id,
            entity_type="category",
            entity_id=category_id,
            action="archive",
            actor=caller,
            changed_fields=["archived_at"],
        )
    return get_category(session, space, category_id)
