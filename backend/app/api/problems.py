"""Declare in the OpenAPI document which problem types an operation can answer with (C36).

Every error is problem details (``app.errors``), and every operation already declares the
``default`` response. ``declared`` adds one response per status that names its problem types
and the extra members they carry, so a client can handle each refusal by its ``type``.
"""

from __future__ import annotations

from typing import Any, Final

from app.errors import PROBLEM_MEDIA_TYPE, problem_type

_SCHEMA: Final = {"$ref": "#/components/schemas/ProblemDetails"}

# slug: (status, what it means and the extra members it carries)
PROBLEMS: Final[dict[str, tuple[int, str]]] = {
    "owner-required": (403, "only the Owner can do this"),
    "not-found": (404, "no such space, or the caller is not an active member of it"),
    "space-archived": (409, "the space is archived and accepts no changes"),
    "stale-version": (409, "`version` is not the current one; read again"),
    "idempotency-key-reuse": (
        409,
        "`client_request_id` was already used with a different request",
    ),
    "currency-changed": (
        409,
        "the space does not use `expected_primary_currency`; carries `primary_currency`"
        " and `expected_primary_currency`",
    ),
    "before-opening-date": (
        409,
        "`occurred_on` is before the wallet's opening date; carries `opening_date`",
    ),
    "opening-date-after-transaction": (
        409,
        "the wallet has a transaction before the new opening date; carries"
        " `earliest_transaction_date`",
    ),
    "category-archived": (409, "the category is archived"),
    "category-name-taken": (
        409,
        "an active category of this type already has this name, whatever the letter case",
    ),
    "last-active-category": (409, "the last active category of a type cannot be archived"),
    "future-date": (
        422,
        "the date is after the current date in the earliest time zone (UTC+14); carries"
        " `latest_accepted_date`",
    ),
    "opening-balance-required": (
        422,
        "an earlier `opening_date` needs `opening_balance` in the same request",
    ),
    "unknown-wallet": (422, "`wallet_id` is not a wallet of this space"),
    "unknown-category": (422, "`category_id` is not a category of this space"),
    "category-type-mismatch": (422, "the category is of the other type"),
}


def declared(*slugs: str) -> dict[int | str, dict[str, Any]]:
    """The ``responses`` of an operation that can answer with these problem types."""
    by_status: dict[int, list[str]] = {}
    for slug in slugs:
        status, meaning = PROBLEMS[slug]
        by_status.setdefault(status, []).append(f"`{problem_type(slug)}`: {meaning}")
    return {
        status: {
            "description": "Problem types: " + "; ".join(lines) + ".",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": dict(_SCHEMA)}},
        }
        for status, lines in sorted(by_status.items())
    }
